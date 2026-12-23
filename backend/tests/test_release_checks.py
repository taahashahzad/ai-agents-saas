from dataclasses import replace

import pytest

from app.core.config import get_settings
from app.dependencies.rag import get_rag_service
from app.main import create_app
from app.services import billing, quotas
from tests.conftest import bearer
from tests.test_rag_api import FakeRag


def test_production_security_defaults(monkeypatch):
    monkeypatch.setenv("APP_ENV", " PRODUCTION ")
    monkeypatch.setenv("CORS_ORIGINS", "https://app.example.com")
    monkeypatch.setenv("CHECK_TOKEN_REVOKED", "false")
    monkeypatch.setenv("REQUIRE_VERIFIED_EMAIL", "false")
    monkeypatch.setenv("WIDGET_RATE_LIMIT_SECRET", "x" * 32)
    settings = get_settings.__wrapped__()
    assert settings.check_token_revoked and settings.require_verified_email
    app = create_app(replace(settings, telemetry_enabled=False))
    assert app.docs_url is None and app.openapi_url is None
    monkeypatch.setenv("WIDGET_RATE_LIMIT_SECRET", "short")
    with pytest.raises(RuntimeError, match="WIDGET_RATE_LIMIT_SECRET"):
        get_settings.__wrapped__()


@pytest.mark.parametrize("origin", ["", "*", "http://app.example.com", "https://*.example.com", "https://example.com/path"])
def test_production_requires_specific_https_origins(monkeypatch, origin):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("CORS_ORIGINS", origin)
    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        get_settings.__wrapped__()


def test_api_headers_and_legacy_entry_point(client):
    from app.api.main import app
    from app.main import app as primary

    assert app is primary
    response = client.get("/api/v1/businesses")
    assert response.status_code == 401
    assert "no-store" in response.headers["cache-control"]
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"


def test_chunked_documents_are_bounded_before_parsing(client, make_business):
    business = make_business()
    response = client.post(
        f"/api/v1/businesses/{business['id']}/documents",
        headers={**bearer("alice"), "content-type": "multipart/form-data; boundary=test"},
        content=iter([b"x" * 700000, b"x" * 700000]),
    )
    assert response.status_code == 413


def test_knowledge_queries_share_agent_reply_quota(client, fake_db, make_business, monkeypatch):
    monkeypatch.setenv("BILLING_ENFORCE_LIMITS", "true")
    business = make_business()
    fake = FakeRag()
    client.app.dependency_overrides[get_rag_service] = lambda: fake
    ref = quotas.monthly(fake_db, "alice-uid", billing.now())
    ref.set({"replies": 49})
    path = f"/api/v1/businesses/{business['id']}/rag/query"
    for expected in (200, 403):
        response = client.post(path, headers=bearer("alice"), json={"question": "Hours?"})
        assert response.status_code == expected
    assert ref.get().to_dict()["replies"] == 50
    assert fake.business_ids == [business["id"]]
