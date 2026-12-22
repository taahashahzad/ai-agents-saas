import json
from datetime import timedelta
from pathlib import Path

import pytest
from standardwebhooks.webhooks import Webhook

from app.services import billing
from tests.conftest import bearer

ROOT = "/api/v1/billing"
SECRET = "whsec_dGVzdC1zZWNyZXQ="
SELECTION = {"plan": "pro", "interval": "month", "currency": "pkr"}


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv("POLAR_MODE", "sandbox")
    for key in ("TOKEN", "ORIGIN", "WEBHOOK_SECRET", "PRODUCTS"):
        monkeypatch.delenv("POLAR_SANDBOX_" + key, raising=False)


@pytest.fixture
def polar(monkeypatch):
    monkeypatch.setenv("POLAR_SANDBOX_TOKEN", "test")
    monkeypatch.setenv("POLAR_SANDBOX_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("POLAR_SANDBOX_ORIGIN", "http://localhost:5173")
    monkeypatch.setenv("POLAR_SANDBOX_PRODUCTS", '{"pro_month_pkr":"prod"}')
    state = {"external_id": "alice-uid", "active_subscriptions": []}
    checkout = {"amount": 799900, "product_id": "prod", "currency": "pkr", "status": "open",
                "id": "checkout", "external_customer_id": "alice-uid", "allow_discount_codes": True,
                "expires_at": (billing.now() + timedelta(hours=1)).isoformat(),
                "url": "https://sandbox.polar.sh/checkout/test"}
    calls = []

    def request(method, path, body=None, **kwargs):
        calls.append((method, path, body))
        if path.endswith("/state"):
            return state
        if path == "/customer-sessions/":
            return {"customer_portal_url": "https://sandbox.polar.sh/portal"}
        if method == "PATCH":
            checkout.update(body)
        return checkout

    monkeypatch.setattr(billing, "polar", request)
    return state, checkout, calls


def test_catalog_and_disabled_checkout(client, make_business):
    make_business()
    make_business(user="bob")
    catalog = client.get(ROOT + "/plans").json()
    assert catalog["business"]["limits"]["storage_mb"] == 1024
    assert catalog["business"]["prices"]["pkr"] == [19999, 199990]
    assert client.get(ROOT).status_code == 401
    data = client.get(ROOT, headers=bearer("alice")).json()
    assert data["usage"]["businesses"] == 1
    assert data["available"] == []
    assert client.post(ROOT + "/checkout", json=SELECTION, headers=bearer("alice")).status_code == 503
    snapshot = Path(__file__).resolve().parents[2] / "frontend/src/billingPlans.json"
    if snapshot.exists():
        assert json.loads(snapshot.read_text()) == catalog


def test_payment_ownership_and_reuse(client, polar):
    _, checkout, calls = polar
    headers = bearer("alice")
    for bad in [{"uid": "bob"}, {"amount": 1}, {"plan": "free"}]:
        assert client.post(ROOT + "/checkout", headers=headers, json={**SELECTION, **bad}).status_code == 422
    for _ in range(2):
        result = client.post(ROOT + "/checkout", headers=headers, json=SELECTION)
        assert result.json() == {"url": checkout["url"]}
    creates = [c for c in calls if c[0] == "POST"]
    assert len(creates) == 1
    assert creates[0][2]["external_customer_id"] == "alice-uid"
    assert creates[0][2]["products"] == ["prod"]
    assert creates[0][2]["allow_discount_codes"] is True
    assert not any(call[0] == "PATCH" for call in calls)
    assert client.post(ROOT + "/portal", headers=headers).status_code == 200
    assert calls[-1][2]["external_customer_id"] == "alice-uid"


def test_resume_enables_coupons_without_creating_another_checkout(client, polar):
    _, checkout, calls = polar
    headers = bearer("alice")
    assert client.post(ROOT + "/checkout", headers=headers, json=SELECTION).status_code == 200
    checkout["allow_discount_codes"] = False
    result = client.post(ROOT + "/checkout", headers=headers, json=SELECTION)
    assert result.json() == {"url": checkout["url"]}
    assert calls[-1] == ("PATCH", "/checkouts/checkout", {"allow_discount_codes": True})
    assert sum(method == "POST" for method, *_ in calls) == 1


def test_wrong_amount(client, polar):
    polar[1]["amount"] = 1
    assert client.post(ROOT + "/checkout", headers=bearer("alice"), json=SELECTION).status_code == 502


def test_webhook_reconciles_current_state(client, polar, fake_db):
    state, _, _ = polar
    state["active_subscriptions"] = [{"status": "active", "product_id": "prod", "amount": 799900,
                                      "currency": "pkr", "recurring_interval": "month"}]
    body = json.dumps({"type": "customer.state_changed", "data": {"external_id": "alice-uid"}})
    stamp = billing.now()
    headers = {"webhook-id": "evt", "webhook-timestamp": str(int(stamp.timestamp())),
               "webhook-signature": Webhook(SECRET).sign("evt", stamp, body)}
    assert client.post(ROOT + "/webhook", headers=headers, content=body + " ").status_code == 400
    for _ in range(2):
        assert client.post(ROOT + "/webhook", headers=headers, content=body).status_code == 200
    assert fake_db.docs["polar_sandbox_accounts" + "/alice-uid"]["plan"] == "pro"
    assert client.post(ROOT + "/checkout", headers=bearer("alice"), json=SELECTION).status_code == 409
    state["active_subscriptions"] = []
    assert client.post(ROOT + "/webhook", headers=headers, content=body).status_code == 200
    assert fake_db.docs["polar_sandbox_accounts" + "/alice-uid"]["plan"] == "free"
