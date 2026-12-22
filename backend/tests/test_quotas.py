from datetime import datetime, timezone

import pytest

from app.api.routes.public_widget import get_widget_rag_factory
from app.core.errors import ForbiddenError, ServiceUnavailableError
from app.services import billing, quotas
from tests.conftest import bearer
from tests.test_agents import FakeRag, create_agent
from tests.test_website_deployments import create_deployment, initialize, send

OWNER = "alice-uid"
BUSINESS = {"owner_id": OWNER}


@pytest.fixture(autouse=True)
def enforce(monkeypatch):
    monkeypatch.setenv("POLAR_MODE", "sandbox")
    monkeypatch.setenv("BILLING_ENFORCE_LIMITS", "true")
    monkeypatch.delenv("POLAR_SANDBOX_TOKEN", raising=False)


def test_final_slot_release_replay_and_month_boundary(client, fake_db, monkeypatch):
    monkeypatch.setattr(billing, "now", lambda: datetime(2026, 12, 31, tzinfo=timezone.utc))
    ref = quotas.monthly(fake_db, OWNER, billing.now())
    ref.set({"replies": 49})
    first = quotas.reserve(fake_db, BUSINESS)
    with pytest.raises(ForbiddenError):
        quotas.reserve(fake_db, BUSINESS)
    quotas.finish(first, False)
    second = quotas.reserve(fake_db, BUSINESS)
    quotas.finish(second, True)
    quotas.finish(second, True)
    assert ref.get().to_dict()["replies"] == 50
    monkeypatch.setattr(billing, "now", lambda: datetime(2027, 1, 1, tzinfo=timezone.utc))
    assert quotas.report(fake_db, OWNER)["usage"]["replies"] == 0
    quotas.finish(quotas.reserve(fake_db, BUSINESS), True)
    assert quotas.report(fake_db, OWNER)["usage"]["replies"] == 1
    assert ref.get().to_dict()["replies"] == 50


def test_voice_and_whatsapp_follow_plan(client, fake_db):
    with pytest.raises(ForbiddenError):
        quotas.reserve(fake_db, BUSINESS, seconds=1)
    with pytest.raises(ForbiddenError):
        quotas.reserve(fake_db, BUSINESS, whatsapp=True)
    billing.account(fake_db, OWNER).set({"plan": "starter"})
    quotas.finish(quotas.reserve(fake_db, BUSINESS, seconds=1800), True)
    assert quotas.report(fake_db, OWNER)["usage"]["voice_minutes"] == 30
    with pytest.raises(ForbiddenError):
        quotas.reserve(fake_db, BUSINESS, seconds=0.5)
    billing.account(fake_db, OWNER).set({"plan": "pro"})
    quotas.finish(quotas.reserve(fake_db, BUSINESS, seconds=60), True)
    assert quotas.report(fake_db, OWNER)["usage"]["voice_minutes"] == 31


def test_capacity_and_downgrade_preserve_existing_data(client, fake_db, make_business):
    business = make_business()
    assert client.post("/api/v1/businesses", headers=bearer("alice"),
                       json={"name": "Other", "business_type": "restaurant"}).status_code == 403
    make_business(user="bob")
    agent = create_agent(client, business["id"]).json()
    assert create_agent(client, business["id"]).status_code == 403
    assert create_deployment(client, business["id"], agent["agent_id"]).status_code == 201
    assert create_deployment(client, business["id"], agent["agent_id"]).status_code == 403
    billing.account(fake_db, OWNER).set({"plan": "pro"})
    assert create_agent(client, business["id"]).status_code == 201
    billing.account(fake_db, OWNER).set({"plan": "pro", "period_end": "2020-01-01T00:00:00Z"})
    assert create_agent(client, business["id"]).status_code == 403
    assert quotas.report(fake_db, OWNER)["usage"]["agents"] == 2


def test_widget_counts_once_and_blocks_at_limit(client, fake_db, make_business):
    business = make_business()
    client.app.dependency_overrides[get_widget_rag_factory] = lambda: lambda: FakeRag()
    agent = create_agent(client, business["id"]).json()
    deployment = create_deployment(client, business["id"], agent["agent_id"]).json()
    token = initialize(client, deployment["deployment_id"]).json()["session_token"]
    ref = quotas.monthly(fake_db, OWNER, billing.now())
    ref.set({"replies": 49})
    assert send(client, token).status_code == 200
    assert send(client, token).status_code == 403
    assert ref.get().to_dict()["replies"] == 50


def test_admin_revenue_currency_isolation(client, fake_db):
    for uid, currency, interval, cancel in [
        ("a", "usd", "month", False), ("b", "pkr", "year", False), ("c", "usd", "year", True)
    ]:
        billing.account(fake_db, uid).set({"plan": "pro", "interval": interval, "currency": currency,
                                           "status": "active", "cancel_pending": cancel})
    path = "/api/v1/admin/revenue"
    assert client.get(path, headers=bearer("alice")).status_code == 403
    report = client.get(path, headers=bearer("root")).json()["currencies"]
    assert report["usd"]["annual_minor"] == 3900 * 12
    assert report["usd"]["canceling"] == 1
    assert report["pkr"]["annual_minor"] == 7999000


def test_live_mode_isolated_and_requires_explicit_checkout(client, fake_db, monkeypatch):
    billing.account(fake_db, OWNER).set({"plan": "business"})
    monkeypatch.setenv("POLAR_MODE", "live")
    monkeypatch.delenv("POLAR_LIVE_TOKEN", raising=False)
    assert not billing.account(fake_db, OWNER).get().exists
    assert not billing.configured()
    response = client.post("/api/v1/billing/checkout", headers=bearer("alice"),
                           json={"plan": "starter", "interval": "month", "currency": "usd"})
    assert response.status_code == 400
    monkeypatch.setenv("POLAR_MODE", "invalid")
    with pytest.raises(ServiceUnavailableError):
        billing.mode()


def test_live_checkout_uses_only_live_config(client, monkeypatch):
    monkeypatch.setenv("POLAR_MODE", "live")
    monkeypatch.setenv("POLAR_LIVE_ORIGIN", "https://app.example.com")
    monkeypatch.setenv("POLAR_LIVE_TOKEN", "live-test")
    monkeypatch.setenv("POLAR_LIVE_WEBHOOK_SECRET", "test")
    monkeypatch.setenv("POLAR_LIVE_PRODUCTS", '{"pro_month_usd":"live-product"}')

    def request(method, url, headers, json, timeout):
        assert headers["Authorization"] == "Bearer live-test"
        if method == "GET":
            assert url == "https://api.polar.sh/v1/customers/external/alice-uid/state"
            return billing.httpx.Response(404)
        assert url == "https://api.polar.sh/v1/checkouts/"
        assert json["products"] == ["live-product"]
        assert json["return_url"] == "https://app.example.com/billing"
        return billing.httpx.Response(201, request=billing.httpx.Request(method, url), json={
            "amount": 3900, "product_id": "live-product", "currency": "usd",
            "external_customer_id": OWNER, "id": "test", "url": "https://polar.sh/checkout/test",
            "expires_at": "2035-01-01T00:00:00Z",
        })

    from types import SimpleNamespace
    import httpx
    monkeypatch.setattr(billing, "httpx", SimpleNamespace(request=request, Response=httpx.Response,
                                                        Request=httpx.Request, HTTPError=httpx.HTTPError))
    response = client.post("/api/v1/billing/checkout", headers=bearer("alice"),
                           json={"mode": "live", "plan": "pro", "interval": "month", "currency": "usd"})
    assert response.json() == {"url": "https://polar.sh/checkout/test"}


def test_booking_entitlement_and_existing_members(client, make_business, fake_db):
    business = make_business()
    assert not quotas.bookings_allowed(fake_db, BUSINESS)
    quotas.guard(fake_db, fake_db.transaction(), OWNER, "members", member=OWNER)
    with pytest.raises(ForbiddenError):
        quotas.guard(fake_db, fake_db.transaction(), OWNER, "members", member="new")
    with pytest.raises(ForbiddenError):
        quotas.guard(fake_db, fake_db.transaction(), OWNER, "storage_mb", amount=6)
    billing.account(fake_db, OWNER).set({"plan": "starter"})
    assert quotas.bookings_allowed(fake_db, BUSINESS)
    assert business["id"]
