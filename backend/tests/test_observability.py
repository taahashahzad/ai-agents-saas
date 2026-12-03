from datetime import UTC, date, datetime
import json
from types import SimpleNamespace

from app.dependencies.rag import get_rag_service
from app.services.observability import context, pricing, store
from tests.conftest import bearer
from tests.test_rag_service import make_service
from tests.test_widget_stream import ModelStream, setup


def actual_usage(prompt, output=None, cached=None):
    return SimpleNamespace(prompt_tokens=prompt, completion_tokens=output, total_tokens=prompt + (output or 0),
                           prompt_tokens_details=SimpleNamespace(cached_tokens=cached))


def test_rag_request_captures_provider_usage_and_keeps_only_safe_metadata(
    client, fake_db, make_business, monkeypatch,
):
    business = make_business()
    rag, _ = make_service()
    embed = rag.openai.embeddings.create
    chat = rag.openai.chat.completions.create

    def with_usage(call, usage, **kwargs):
        response = call(**kwargs)
        response.usage = usage
        return response

    rag.openai.embeddings.create = lambda **kwargs: with_usage(embed, actual_usage(9), **kwargs)
    rag.openai.chat.completions.create = lambda **kwargs: with_usage(chat, actual_usage(40, 15, 12), **kwargs)
    rag.index_source(business_id=business["id"], source_id="doc-1", document_id="doc-1",
                     source_type="document", text="Private customer document", name="Private file")
    monkeypatch.setattr(context, "_encoder", SimpleNamespace(encode_ordinary=lambda _: [1, 2, 3]))
    client.app.dependency_overrides[get_rag_service] = lambda: rag
    response = client.post(f"/api/v1/businesses/{business['id']}/rag/query",
                           json={"question": "Sensitive prompt needle?"}, headers=bearer("alice"))
    assert response.status_code == 200, response.text
    request_id = response.headers["x-request-id"]
    trace = fake_db.docs[f"{store.TRACES}/{request_id}"]
    assert trace["success"] and trace["business_id"] == business["id"]
    assert trace["context_tokens"] == 3
    assert trace["retrievals"][0]["hits"][0]["document_id"] == "doc-1"
    assert trace["retrievals"][0]["filter_ok"] is True
    ops = [data for path, data in fake_db.docs.items() if path.startswith(store.USAGE + "/")]
    assert [(op["operation"], op["input_tokens"], op["output_tokens"]) for op in ops] == [
        ("query_embedding", 9, None), ("chat_completion", 40, 15),
    ]
    assert ops[1]["cached_input_tokens"] == 12
    report = client.get("/api/v1/admin/usage", params={"business_id": business["id"]},
                        headers=bearer("root")).json()
    assert (report["totals"]["input_tokens"], report["totals"]["output_tokens"],
            report["totals"]["embedding_tokens"], report["totals"]["total_tokens"]) == (40, 15, 9, 64)
    assert {stage["name"] for stage in trace["stages"]} >= {
        "request_received", "authentication", "business_configuration", "query_embedding",
        "qdrant_retrieval", "context_preparation", "chat_completion", "response_delivery",
    }
    stored = json.dumps([trace, ops], default=str)
    for private in ("Sensitive prompt needle", "Private customer document",
                    "The restaurant opens", "Private file", "token-alice"):
        assert private not in stored


def test_stream_records_final_usage_chunk_and_failed_stream(client, fake_db, make_business):
    business = make_business(business_type="clinic")
    rag, deployment, session = setup(client, business)
    streamed = []

    def complete(**kwargs):
        streamed.append(kwargs["stream_options"])
        delta = SimpleNamespace(content="Private output", tool_calls=None)
        return ModelStream([
            SimpleNamespace(choices=[SimpleNamespace(delta=delta)]),
            SimpleNamespace(choices=[], model="gpt-4o-mini", usage=actual_usage(22, 7, 4)),
        ])

    rag.openai.chat.completions.create = complete
    payload = {"session_token": session["session_token"], "site_origin": "https://www.example.com",
               "message": "Private input"}
    url = "/api/v1/public/widget/chat/stream"
    response = client.post(url, json=payload)
    request_id = response.headers["x-request-id"]
    trace = fake_db.docs[f"{store.TRACES}/{request_id}"]
    event = fake_db.docs[f"{store.USAGE}/{request_id}-000000"]
    assert trace["success"] and trace["deployment_id"] == deployment["deployment_id"]
    assert event["first_token_ms"] >= 0
    assert (event["input_tokens"], event["output_tokens"], event["cached_input_tokens"]) == (22, 7, 4)
    assert streamed == [{"include_usage": True}]

    def fail(**kwargs):
        raise TimeoutError("PRIVATE exception contents")

    rag.openai.chat.completions.create = fail
    response = client.post(url, json=payload)
    request_id = response.headers["x-request-id"]
    trace = fake_db.docs[f"{store.TRACES}/{request_id}"]
    event = fake_db.docs[f"{store.USAGE}/{request_id}-000000"]
    assert response.status_code == 200 and not trace["success"]
    assert event["error_category"] == "timeout" and event["usage_available"] is False
    assert event["input_tokens"] is None
    assert "PRIVATE exception contents" not in str(trace)


def test_price_versions_cache_discount_and_embedding(fake_db):
    rates = pricing._rates('''[
        {"model":"chat","effective":"2026-01-01","input":"2","cached":"1","output":"4"},
        {"model":"chat","effective":"2026-06-01","input":"3","cached":"1","output":"4"},
        {"model":"embed","effective":"2026-01-01","embedding":"0.02"}
    ]''')
    usage = {"provider": "openai", "model": "chat", "operation": "chat_completion",
             "input_tokens": 10, "output_tokens": 4, "cached_input_tokens": 2}
    assert pricing.estimate(usage, date(2026, 2, 1), rates)[0] == 34_000
    cost, version = pricing.estimate(usage, date(2026, 6, 1), rates)
    assert (cost, version["effective"]) == (42_000, "2026-06-01")
    assert pricing.estimate({**usage, "model": "embed", "operation": "document_embedding"},
                            date(2026, 6, 1), rates)[0] == 200
    assert pricing.estimate(usage, date(2025, 1, 1), rates) == (None, None)


def test_store_is_idempotent_and_document_embeddings_are_separate(fake_db):
    trace = context.Trace("document_index")
    trace.occurred_at = datetime(2026, 12, 10, tzinfo=UTC)
    token = context.current.set(trace)
    try:
        context.bind(business_id="known-business")
        rag, _ = make_service()
        with context.provider_call("document_embedding", "text-embedding-3-small") as call:
            call.observe(SimpleNamespace(usage=actual_usage(140)))
        rag.index_source(business_id="known-business", source_id="document",
                         text="document indexing", name="document", source_type="document")
    finally:
        context.current.reset(token)
    store.persist(fake_db, trace, 7, 120)
    store.persist(fake_db, trace, 7, 120)
    totals = [doc["metrics"] for doc in fake_db.docs.values() if doc.get("scope") == "platform"][0]
    assert totals["traces"] == 1
    assert totals["embedding_tokens"] == 140
    assert totals["provider_calls"] == 2
    assert totals.get("input_tokens", 0) == 0
    assert totals["usage_missing"] == 1


def test_telemetry_write_failure_does_not_change_chat_response(client, make_business, monkeypatch):
    business = make_business()
    rag, _ = make_service()
    client.app.dependency_overrides[get_rag_service] = lambda: rag

    def broken(*args, **kwargs):
        raise RuntimeError("private infrastructure error")

    monkeypatch.setattr(store, "persist", broken)
    response = client.post(f"/api/v1/businesses/{business['id']}/rag/query", json={"question": "Open?"},
                           headers=bearer("alice"))
    assert response.status_code == 200
    assert response.headers["x-request-id"]

def test_production_writer_does_not_wait_for_firestore(monkeypatch):
    from threading import Event

    started, release, done = Event(), Event(), Event()

    def slow(*args, **kwargs):
        started.set()
        release.wait(3)
        done.set()

    monkeypatch.setattr(store, "persist", slow)
    trace = context.Trace("widget_stream")
    settings = SimpleNamespace(app_env="development", telemetry_retention_days=120)
    try:
        store.dispatch(trace, 1, settings, lambda: None)
        assert started.wait(2)
        assert not done.is_set()
        assert store.writer_health()["pending"] >= 1
    finally:
        release.set()
    assert done.wait(2)


def test_invalid_widget_sessions_are_logged_without_trusting_visitor_identity(client, fake_db):
    response = client.post("/api/v1/public/widget/chat/stream", json={
        "session_token": "not-a-valid-token-but-fits-the-schema", "site_origin": "https://www.example.com",
        "message": "Private details",
    })
    assert response.status_code == 404
    trace = fake_db.docs[store.TRACES + "/" + response.headers["x-request-id"]]
    assert not trace["success"] and trace["business_id"] is None
    assert {error["category"] for error in trace["errors"]} == {"widget_session"}
    assert "not-a-valid-token" not in str(trace)

def test_invalid_rate_catalog_keeps_the_trace_and_raw_usage(fake_db, monkeypatch):
    trace = context.Trace("agent_chat")
    token = context.current.set(trace)
    try:
        with context.provider_call("chat_completion", "gpt-4o-mini") as call:
            call.observe(SimpleNamespace(usage=actual_usage(40, 15, 12)))
    finally:
        context.current.reset(token)
    monkeypatch.setenv("TELEMETRY_PRICING_JSON", '[{"effective":null}]')
    pricing.catalog.cache_clear()
    try:
        store.persist(fake_db, trace, 5, 120)
    finally:
        pricing.catalog.cache_clear()
    op = fake_db.docs[store.USAGE + "/" + trace.id + "-000000"]
    assert op["input_tokens"] == 40 and op["total_tokens"] == 55
    assert op["estimated_cost_nanos"] is None
    assert fake_db.docs[store.TRACES + "/" + trace.id]["totals"]["unpriced_calls"] == 1


def test_firestore_sdk_can_serialize_atomic_trace_and_rollups(monkeypatch):
    from google.auth.credentials import AnonymousCredentials
    from google.cloud.firestore import Client, WriteBatch

    db = Client(project="local-telemetry-fixture", credentials=AnonymousCredentials())
    commits = []

    def capture(batch, timeout):
        commits.append(list(batch._write_pbs))

    monkeypatch.setattr(WriteBatch, "commit", capture)
    trace = context.Trace("agent_chat")
    trace.identity.update(business_id="test-business", agent_id="test-agent")
    store.persist(db, trace, 42, 120)
    assert len(commits) == 1 and len(commits[0]) == 4
    assert commits[0][0].current_document.exists is False
    assert any(any(transform.field_path == "metrics.ai_requests" for transform in write.update_transforms)
               for write in commits[0][1:])
    assert any(transform.field_path == "timestamp" for transform in commits[0][0].update_transforms)
