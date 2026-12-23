import json
from dataclasses import replace

import httpx
import pytest

from app.api.routes.whatsapp import get_evolution_client, get_whatsapp_rag_factory
from app.services.evolution_client import EvolutionClient, WEBHOOK_HEADER
from tests.conftest import add_member, bearer
from tests.test_agents import create_agent
from tests.test_widget_stream import StreamingRag, settings_for, operations_url


class Evolution:
    def __init__(self):
        self.instances = {}
        self.webhooks = {}
        self.sent = []
        self.send_error = None

    def respond(self, req):
        assert req.headers.get("apikey") == "test-evolution-key"
        path = req.url.path
        body = json.loads(req.content) if req.content else {}
        instance = path.rsplit("/", 1)[-1]
        if path == "/instance/create":
            assert req.method == "POST" and body["integration"] == "WHATSAPP-BAILEYS"
            assert body["groupsIgnore"] is True and body["syncFullHistory"] is False
            self.instances[body["instanceName"]] = "close"
            return httpx.Response(201, json={"hash": "never-expose-instance-token"})
        if path == "/instance/fetchInstances":
            return httpx.Response(200, json=[{"name": req.url.params["instanceName"], "ownerJid": "923000000000@s.whatsapp.net"}])
        if instance not in self.instances:
            return httpx.Response(404)
        if path.startswith("/webhook/set/"):
            self.webhooks[instance] = body["webhook"]
            assert req.method == "POST" and not body["webhook"]["byEvents"]
            assert set(body["webhook"]["events"]) == {"MESSAGES_UPSERT", "QRCODE_UPDATED", "CONNECTION_UPDATE"}
            return httpx.Response(201, json=body)
        if path.startswith("/instance/connect/"):
            self.instances[instance] = "connecting"
            return httpx.Response(200, json={"base64": "A" * 120})
        if path.startswith("/instance/connectionState/"):
            return httpx.Response(200, json={"instance": {"state": self.instances[instance]}})
        if path.startswith("/instance/logout/"):
            assert req.method == "DELETE"
            self.instances[instance] = "close"
            return httpx.Response(200, json={"status": "SUCCESS"})
        if path.startswith("/instance/delete/"):
            assert req.method == "DELETE"
            del self.instances[instance]
            return httpx.Response(200, json={"status": "SUCCESS"})
        if path.startswith("/message/sendText/"):
            if self.send_error:
                error, self.send_error = self.send_error, None
                raise error("mock network error", request=req)
            self.sent.append((instance, body["number"], body["text"]))
            return httpx.Response(201, json={"key": {"id": f"sent-{len(self.sent)}"}})
        raise AssertionError(path)


@pytest.fixture
def evolution(client):
    provider = Evolution()
    settings = replace(client.app.state.settings, evolution_api_url="https://evolution.example.test",
                       evolution_api_key="test-evolution-key", evolution_webhook_base_url="https://backend.example.test")
    client.app.state.settings = settings
    api = EvolutionClient(settings, transport=httpx.MockTransport(provider.respond))
    client.app.dependency_overrides[get_evolution_client] = lambda: api
    rag = StreamingRag()
    client.app.dependency_overrides[get_whatsapp_rag_factory] = lambda: lambda: rag
    return provider, rag


def endpoint(business):
    return f"/api/v1/businesses/{business['id']}/integrations/whatsapp"


def connect(client, provider, business, agent, user="alice"):
    existing = set(provider.instances)
    result = client.post(endpoint(business) + "/connect", headers=bearer(user), json={"agent_id": agent["agent_id"]})
    assert result.status_code == 200, result.text
    assert result.json()["connection_status"] == "waiting_for_scan"
    assert result.json()["qr_code"].startswith("data:image/png;base64,")
    assert "never-expose" not in result.text and "test-evolution-key" not in result.text
    return (set(provider.instances) - existing).pop()


def test_free_owner_cannot_connect_or_reconnect(client, evolution, make_business, fake_db, monkeypatch):
    from app.services import billing

    monkeypatch.setenv("POLAR_MODE", "sandbox")
    monkeypatch.setenv("BILLING_ENFORCE_LIMITS", "true")
    provider, _ = evolution
    business = make_business()
    agent = create_agent(client, business["id"]).json()
    account = billing.account(fake_db, "alice-uid")
    url = endpoint(business)
    headers = bearer("alice")

    def attempt():
        return client.post(url + "/connect", headers=headers, json={"agent_id": agent["agent_id"]})

    assert attempt().status_code == 403
    assert not provider.instances
    account.set({"plan": "starter"})
    connect(client, provider, business, agent)
    assert attempt().status_code == 200
    account.set({"plan": "free"})
    assert client.get(url, headers=headers).json()["qr_code"] is None
    assert attempt().status_code == 403
    assert client.post(url + "/disconnect", headers=headers).status_code == 200
    assert attempt().status_code == 403
    assert client.delete(url, headers=headers).status_code == 204


def hook(client, provider, instance, data, *, event="messages.upsert", use_secret=True, actual=None):
    webhook = provider.webhooks[instance]
    url = httpx.URL(webhook["url"]).path
    headers = webhook["headers"] if use_secret else {}
    return client.post(url, headers=headers, json={"event": event, "instance": actual or instance,
                                                   "business_id": "forged", "agent_id": "forged", "data": data})


def message(msg_id="msg-1", text="What are your hours?", *, jid="923001234567@s.whatsapp.net", own=False):
    return {"key": {"id": msg_id, "fromMe": own, "remoteJid": jid}, "message": {"conversation": text}}


def open_connection(client, provider, instance):
    provider.instances[instance] = "open"
    assert hook(client, provider, instance, {"state": "open"}, event="connection.update").status_code == 204


def test_other_whatsapp_uses_knowledge_only(client, make_business, evolution, fake_db, monkeypatch):
    from app.services import billing

    monkeypatch.setenv("BILLING_ENFORCE_LIMITS", "true")
    billing.account(fake_db, "alice-uid").set({"plan": "starter"})
    provider, rag = evolution
    business = make_business(business_type="other")
    agent = create_agent(client, business["id"]).json()
    instance = connect(client, provider, business, agent)
    open_connection(client, provider, instance)
    assert hook(client, provider, instance, message()).status_code == 204
    assert "5 PM" in provider.sent[-1][2]
    assert rag.searched_businesses == [business["id"]]
    assert not rag.requests


def test_management_is_scoped_and_requires_agent_permission(client, make_business, fake_db, evolution):
    provider, _ = evolution
    alice = make_business()
    bob = make_business(user="bob", name="Bob clinic")
    alice_agent = create_agent(client, alice["id"]).json()
    bob_agent = create_agent(client, bob["id"], user="bob").json()
    add_member(fake_db, alice["id"], "carol")
    assert client.post(endpoint(alice) + "/connect", headers=bearer("carol"), json={"agent_id": alice_agent["agent_id"]}).status_code == 403
    assert client.post(endpoint(alice) + "/connect", headers=bearer("alice"), json={"agent_id": bob_agent["agent_id"]}).status_code == 404
    first = connect(client, provider, alice, alice_agent)
    second = connect(client, provider, bob, bob_agent, "bob")
    assert first != second
    assert client.get(endpoint(bob), headers=bearer("alice")).status_code == 404
    assert client.post(endpoint(alice) + "/disconnect", headers=bearer("carol")).status_code == 403
    assert hook(client, provider, first, message(), actual=second).status_code == 403
    assert hook(client, provider, first, message(), use_secret=False).status_code == 403
    open_connection(client, provider, first)
    result = client.get(endpoint(alice), headers=bearer("alice")).json()
    assert result["connection_status"] == "connected" and result["connected_phone_number"] == "923000000000"
    assert WEBHOOK_HEADER not in str(result)
    assert client.post(endpoint(alice) + "/disconnect", headers=bearer("alice")).json()["connection_status"] == "disconnected"
    assert client.delete(endpoint(alice), headers=bearer("alice")).status_code == 204
    assert first not in provider.instances and second in provider.instances


def test_messages_are_scoped_and_deduplicated(client, make_business, fake_db, evolution):
    provider, rag = evolution
    alice = make_business()
    bob = make_business(user="bob", name="Bob cafe")
    alice_agent = create_agent(client, alice["id"], name="Alice Assistant").json()
    bob_agent = create_agent(client, bob["id"], user="bob", name="Bob Assistant").json()
    first = connect(client, provider, alice, alice_agent)
    second = connect(client, provider, bob, bob_agent, "bob")
    assert hook(client, provider, first, message()).status_code == 204 and not provider.sent
    open_connection(client, provider, first)
    open_connection(client, provider, second)
    for skipped in (message(own=True), message(jid="123@g.us"), message(jid="status@broadcast"), message(jid="123@lid")):
        assert hook(client, provider, first, skipped).status_code == 204
    assert not rag.requests and not provider.sent
    rag.answer("Open at 9 AM.")
    assert hook(client, provider, first, message()).status_code == 204
    assert hook(client, provider, first, message()).status_code == 204
    assert hook(client, provider, second, message()).status_code == 204
    assert [item[:2] for item in provider.sent] == [(first, "923001234567"), (second, "923001234567")]
    assert rag.searched_businesses == [alice["id"], bob["id"]]
    assert "Alice Assistant" in rag.requests[0]["messages"][0]["content"]
    assert "Bob Assistant" in rag.requests[1]["messages"][0]["content"]
    conversations = [row for row in fake_db.docs.values() if row.get("channel") == "whatsapp" and "conversation_id" in row]
    assert {(row["business_id"], row["agent_id"], row["whatsapp_number"]) for row in conversations} == {
        (alice["id"], alice_agent["agent_id"], "923001234567"), (bob["id"], bob_agent["agent_id"], "923001234567"),
    }
    assert hook(client, provider, first, message("msg-2", "And Friday?")).status_code == 204
    assert any(row["content"] == "What are your hours?" for row in rag.requests[-1]["messages"][:-1])
    assert len([row for row in fake_db.docs.values() if row.get("content") == "What are your hours?"]) == 2


def test_retry_only_before_provider_can_accept_reply(client, make_business, evolution):
    provider, rag = evolution
    business = make_business()
    agent = create_agent(client, business["id"]).json()
    instance = connect(client, provider, business, agent)
    open_connection(client, provider, instance)
    rag.answer("Open at 9 AM.")
    provider.send_error = httpx.ConnectTimeout
    assert hook(client, provider, instance, message()).status_code == 503
    assert hook(client, provider, instance, message()).status_code == 204
    assert len(rag.requests) == 1 and len(provider.sent) == 1
    provider.send_error = httpx.ReadTimeout
    assert hook(client, provider, instance, message("ambiguous")).status_code == 204
    assert hook(client, provider, instance, message("ambiguous")).status_code == 204
    assert len(rag.requests) == 2 and len(provider.sent) == 1


def test_archived_business_cannot_manage_or_reply(client, make_business, fake_db, evolution):
    provider, _ = evolution
    business = make_business()
    agent = create_agent(client, business["id"]).json()
    instance = connect(client, provider, business, agent)
    open_connection(client, provider, instance)
    fake_db.docs[f"businesses/{business['id']}"]["status"] = "archived"
    assert client.post(endpoint(business) + "/connect", headers=bearer("alice"), json={"agent_id": agent["agent_id"]}).status_code == 409
    assert client.post(endpoint(business) + "/disconnect", headers=bearer("alice")).status_code == 409
    assert client.delete(endpoint(business), headers=bearer("alice")).status_code == 409
    assert hook(client, provider, instance, message()).status_code == 204 and not provider.sent


def test_whatsapp_can_confirm_an_order_using_the_shared_checkout(client, make_business, evolution):
    provider, rag = evolution
    business = make_business()
    agent = create_agent(client, business["id"]).json()
    instance = connect(client, provider, business, agent)
    open_connection(client, provider, instance)
    settings_for(client, business, orders_enabled=True, menu=[{"id": "soup", "name": "Soup", "price_minor": 450}])
    rag.choose("prepare_order", items=[{"item": "soup", "quantity": 1}])
    for index, text in enumerate(["I want one soup", "+923001234567", "None", "Yes"]):
        assert hook(client, provider, instance, message(str(index), text)).status_code == 204
    assert "Reply YES" in provider.sent[-2][2]
    assert "Pickup order placed" in provider.sent[-1][2]
    result = client.get(operations_url(business) + "/actions", headers=bearer("alice")).json()
    assert len(result) == 1 and result[0]["details"]["total_minor"] == 450
    assert result[0]["channel"] == "whatsapp"

def test_whatsapp_fajita_missing_route(client, make_business, evolution, fake_db):
    from tests.test_agent_intelligence import choose_many
    provider, rag = evolution
    business = make_business()
    agent = create_agent(client, business["id"]).json()
    instance = connect(client, provider, business, agent)
    open_connection(client, provider, instance)
    settings_for(client, business, orders_enabled=True, currency="PKR", currency_decimals=0,
                 menu=[{"id": key, "name": key.title() + " Pizza", "size": "Small", "price_minor": price}
                       for key, price in [("tikka", 660), ("fajita", 700), ("vegetable", 550)]])
    rag.choose("check_menu", query="small pizza")
    def send(index, text):
        assert hook(client, provider, instance, message(str(index), text)).status_code == 204
        return provider.sent[-1][2]
    assert "Fajita" in send(1, "I want pizza in small.")
    choose_many(rag, ("prepare_order", {"items": [{"item": "menu:fajita", "quantity": 2}]}))
    replies = [send(2, "I want to order 2 small fajita."), send(3, "Order.")]
    assert "contact number" in replies[0] and "checking prices" not in replies[1], replies
    assert "PKR 1400" in send(4, "+923001234567")
    reminder = send(5, "none")
    assert "Reply YES" in reminder and "PKR" not in reminder
    send(6, "place the order")
    send(6, "place the order")
    records = client.get(operations_url(business) + "/actions", headers=bearer("alice")).json()
    assert len(records) == 1 and records[0]["details"]["total_minor"] == 1400
