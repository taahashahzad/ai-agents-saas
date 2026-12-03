from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from google.api_core.exceptions import PermissionDenied, ServiceUnavailable
import pytest

from app.api.routes.public_widget import get_widget_rag_factory
from app.dependencies.rag import get_rag_service
from app.services.observability import context, store
from app.services.observability.retention import (
    EXPIRING_COLLECTIONS,
    CleanupLimits,
    cleanup_expired,
)
from scripts import cleanup_expired_telemetry
from tests.conftest import bearer
from tests.fake_firestore import FakeBatch, FakeQuery
from tests.test_agents import FakeRag as WidgetRag, create_agent
from tests.test_rag_api import FakeRag
from tests.test_website_deployments import create_deployment, initialize, send

NOW = datetime(2026, 12, 2, 12, tzinfo=timezone.utc)
PAST = NOW - timedelta(seconds=1)
FUTURE = NOW + timedelta(seconds=1)


def test_cleanup_removes_expired_records_in_all_managed_collections(fake_db):
    for collection in EXPIRING_COLLECTIONS:
        for suffix, expiry in (("expired", PAST), ("boundary", NOW), ("future", FUTURE),
                               ("bad", "2020-01-01"), ("naive", PAST.replace(tzinfo=None)), ("null", None)):
            fake_db.docs[f"{collection}/{suffix}"] = {"expires_at": expiry}
        fake_db.docs[f"{collection}/missing"] = {}
    fake_db.docs["businesses/related"] = {"expires_at": PAST}
    fake_db.docs["website_chat_sessions/expired/unrelated/nested"] = {"expires_at": PAST}
    first = cleanup_expired(fake_db, now=NOW)
    for collection in EXPIRING_COLLECTIONS:
        assert first[collection].examined == first[collection].deleted == 1
        assert f"{collection}/expired" not in fake_db.docs
        assert all(f"{collection}/{doc}" in fake_db.docs
                   for doc in ("boundary", "future", "bad", "naive", "null", "missing"))
    assert "businesses/related" in fake_db.docs
    assert "website_chat_sessions/expired/unrelated/nested" in fake_db.docs
    assert sum(row.examined for row in cleanup_expired(fake_db, now=NOW).values()) == 0


def test_audit_and_rollups_keep_the_writers_expiration_policy(client, fake_db):
    client.get("/api/v1/admin/access", headers=bearer("root"))
    audit_key = next(key for key in fake_db.docs if key.startswith("admin_audit_logs/"))
    audit_expiration = fake_db.docs[audit_key]["expires_at"]
    audit_timestamp = fake_db.docs[audit_key]["timestamp"]
    assert (audit_expiration - audit_timestamp).total_seconds() == pytest.approx(
        timedelta(days=180).total_seconds(), abs=5
    )

    trace = context.Trace("agent_chat")
    trace.occurred_at = audit_timestamp.replace(hour=12, minute=0, second=0, microsecond=0)
    store.persist(fake_db, trace, 100, retention_days=120)
    rollup_key = next(key for key in fake_db.docs if key.startswith(f"{store.DAILY}/"))
    rollup_expiration = trace.occurred_at.replace(hour=0) + timedelta(days=121)
    assert fake_db.docs[rollup_key]["expires_at"] == rollup_expiration
    assert cleanup_expired(fake_db, now=rollup_expiration)[store.DAILY].deleted == 0
    assert f"{store.TRACES}/{trace.id}" not in fake_db.docs
    assert cleanup_expired(fake_db, now=rollup_expiration + timedelta(microseconds=1))[store.DAILY].deleted == 1
    assert cleanup_expired(fake_db, now=audit_expiration)["admin_audit_logs"].deleted == 0
    assert cleanup_expired(fake_db, now=audit_expiration + timedelta(microseconds=1))["admin_audit_logs"].deleted == 1


def test_cleanup_pages_incrementally_with_caps_and_tied_expirations(fake_db, monkeypatch):
    for index in range(41):
        fake_db.docs[f"{store.TRACES}/{index:03}"] = {"expires_at": PAST}
    fake_db.docs[f"{store.USAGE}/other"] = {"expires_at": PAST}
    page_sizes, commit_sizes = [], []
    original_stream, original_commit = FakeQuery.stream, FakeBatch.commit

    def stream(query, *args, **kwargs):
        assert query._limit_count is not None
        page_sizes.append(query._limit_count)
        return original_stream(query, *args, **kwargs)

    def commit(batch, **kwargs):
        commit_sizes.append(len(batch._ops))
        return original_commit(batch, **kwargs)

    monkeypatch.setattr(FakeQuery, "stream", stream)
    monkeypatch.setattr(FakeBatch, "commit", commit)
    limits = CleanupLimits(batch_size=3, max_deletions=29)
    first = cleanup_expired(fake_db, limits, now=NOW)
    assert first[store.TRACES].deleted == 28 and first[store.USAGE].deleted == 1
    assert sum(row.examined for row in first.values()) == 29
    assert len(fake_db.docs) == 13
    assert max(page_sizes) == max(commit_sizes) == 3
    assert cleanup_expired(fake_db, limits, now=NOW)[store.TRACES].deleted == 13


def test_cleanup_protects_renewed_records_and_continues_after_partial_failure(fake_db, monkeypatch):
    renew = f"{store.TRACES}/renew"
    neighbor = f"{store.TRACES}/discard"
    failed = f"{store.USAGE}/retry-next-run"
    for path in (renew, neighbor, failed, "admin_audit_logs/expire"):
        fake_db.docs[path] = {"expires_at": PAST}
    original_commit = FakeBatch.commit

    def commit(batch, **kwargs):
        if len(batch._ops) == 2 and any(path == renew for _, path, _ in batch._ops):
            fake_db.collection(store.TRACES).document("renew").update({"expires_at": FUTURE})
        if any(path == failed for _, path, _ in batch._ops):
            raise ServiceUnavailable("temporarily unavailable")
        return original_commit(batch, **kwargs)

    monkeypatch.setattr(FakeBatch, "commit", commit)
    results = cleanup_expired(fake_db, now=NOW)
    assert results[store.TRACES].deleted == results[store.TRACES].skipped == 1
    assert results[store.USAGE].failed == results["admin_audit_logs"].deleted == 1
    assert fake_db.docs[renew]["expires_at"] == FUTURE
    assert neighbor not in fake_db.docs
    assert "admin_audit_logs/expire" not in fake_db.docs
    monkeypatch.setattr(FakeBatch, "commit", original_commit)
    assert cleanup_expired(fake_db, now=NOW)[store.USAGE].deleted == 1


def test_cleanup_handles_query_failure_without_affecting_chat_rag_or_analytics(client, fake_db, make_business, monkeypatch):
    business = make_business(business_type="clinic")
    business_id = business["id"]
    client.app.dependency_overrides[get_widget_rag_factory] = lambda: lambda: WidgetRag()
    client.app.dependency_overrides[get_rag_service] = lambda: FakeRag()
    agent = create_agent(client, business_id).json()
    deployment = create_deployment(client, business_id, agent["agent_id"]).json()
    token = initialize(client, deployment["deployment_id"]).json()["session_token"]
    old = context.Trace("agent_chat")
    old.occurred_at -= timedelta(days=140)
    old.identity["business_id"] = business_id
    store.persist(fake_db, old, 100, retention_days=120)
    original_stream = FakeQuery.stream

    def stream(query, *args, **kwargs):
        if any(f.field_path == "expires_at" for f in query._filters) and query._matcher("admin_audit_logs/test"):
            raise PermissionDenied("cleanup permission denied")
        return original_stream(query, *args, **kwargs)

    monkeypatch.setattr(FakeQuery, "stream", stream)
    # Relative to the same clock that wrote the real session, whose expiry is 30 minutes later.
    cutoff = datetime.now(timezone.utc)
    fake_db.docs["website_chat_sessions/expired-session"] = {"expires_at": cutoff - timedelta(seconds=1)}
    results = cleanup_expired(fake_db, now=cutoff)
    assert results["admin_audit_logs"].query_errors == 1
    assert results["website_chat_sessions"].deleted == 1
    assert results[store.TRACES].deleted == 1
    assert send(client, token).status_code == 200
    rag = client.post(f"/api/v1/businesses/{business_id}/rag/query",
                      json={"question": "Opening hours?"}, headers=bearer("alice"))
    assert rag.status_code == 200
    analytics = client.get("/api/v1/admin/usage", params={"business_id": business_id}, headers=bearer("root"))
    assert analytics.status_code == 200
    assert analytics.json()["totals"]["requests"] == 2


def test_cleanup_cli_validates_limits_reports_results_and_runs_when_telemetry_is_disabled(
    fake_db, monkeypatch, caplog,
):
    monkeypatch.setattr("sys.argv", ["cleanup_expired_telemetry"])
    monkeypatch.setattr(cleanup_expired_telemetry, "get_firestore", lambda: fake_db)
    monkeypatch.setenv("TELEMETRY_ENABLED", "false")
    monkeypatch.setenv("TELEMETRY_CLEANUP_BATCH_SIZE", "501")
    assert cleanup_expired_telemetry.main() == 2
    monkeypatch.setenv("TELEMETRY_CLEANUP_BATCH_SIZE", "200")
    monkeypatch.setenv("TELEMETRY_CLEANUP_MAX_DELETIONS", "0")
    assert cleanup_expired_telemetry.main() == 2
    monkeypatch.setenv("TELEMETRY_CLEANUP_MAX_DELETIONS", "2000")
    fake_db.docs[f"{store.TRACES}/old"] = {"expires_at": datetime(2000, 1, 1, tzinfo=timezone.utc)}
    with caplog.at_level("INFO"):
        assert cleanup_expired_telemetry.main() == 0
    assert not fake_db.docs
    assert "Cleanup total examined=1 deleted=1 skipped=0 failed=0 query_errors=0" in caplog.text


def test_firestore_config_indexes_cleanup_fields_without_ttl():
    config = json.loads((Path(__file__).resolve().parents[1] / "firestore.indexes.json").read_text())
    assert all("ttl" not in field for field in config["fieldOverrides"])
    expirations = {row["collectionGroup"]: row["indexes"] for row in config["fieldOverrides"]
                   if row["fieldPath"] == "expires_at"}
    assert expirations == {collection: [{"order": "ASCENDING", "queryScope": "COLLECTION"}]
                           for collection in EXPIRING_COLLECTIONS}
