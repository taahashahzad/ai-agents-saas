"""Webhook conversation replays with synthetic inputs and no customer writes."""
from tests.test_whatsapp import evolution, connect, open_connection, hook, message, create_agent
from tests.test_agent_intelligence import choose_many
from tests.test_widget_stream import settings_for

def test_misrouted_delivery(client, make_business, evolution, fake_db):
    provider, rag = evolution
    b = make_business()
    instance = connect(client, provider, b, create_agent(client, b["id"]).json())
    open_connection(client, provider, instance)
    settings_for(client, b, orders_enabled=True, delivery_enabled=True, currency="PKR", currency_decimals=0,
                 menu=[{"id":"fajita","name":"Fajita Pizza","size":"Small","price_minor":700}])
    lines = [{"item":"menu:fajita","quantity":2}]
    trace = []
    def send(text, fields, intent="custom"):
        choose_many(rag, ("prepare_order", fields), ("route_conversation", {"intents":[intent]}))
        assert hook(client, provider, instance, message(str(len(trace)), text)).status_code == 204
        conversation = next(r for r in fake_db.docs.values() if r.get("whatsapp_number"))
        state = conversation.get("tool_state") or {}
        result = provider.sent[-1][2]
        trace.append((text, state.get("workflow", {}).get("expected"), result.splitlines()[0]))
        return state
    send("Hlo", {})
    send("I want to order 2 small fajita.", {"items":lines}, "product_inquiry")
    send("Order.", {})
    send("Delivery please", {"items":lines,"fulfillment":"delivery"}, "order_creation")
    name = send("Umair.", {"name":"Umair"})
    rude = send("fuck you", {"name":"fuck you"}, "order_edit")
    send("My name is Umair", {"name":"Umair"}, "order_edit")
    address = send("House 3 Burewala.", {"address":"House 3 Burewala"})
    send("Deliver to House 3 Burewala", {"address":"House 3 Burewala"}, "order_edit")
    send("03001234567", {})
    done = send("Done.", {})
    assert "Sorry" in trace[5][-1]
    assert all("checking prices" not in row[-1] for row in trace)
    assert name["draft"]["name"].rstrip(".") == "Umair" and rude["draft"] == name["draft"]
    assert "Burewala" in address["draft"]["address"] and done["proposal"]
    assert not any("/website_actions/" in path for path in fake_db.docs)


def test_quoted_contact_and_correction(client, make_business, evolution, fake_db):
    provider, rag = evolution
    business = make_business()
    instance = connect(client, provider, business, create_agent(client, business["id"]).json())
    open_connection(client, provider, instance)
    settings_for(client, business, orders_enabled=True, delivery_enabled=True,
                 menu=[{"id":"soup","name":"Soup","price_minor":700}])

    def send(key, text, quote=None):
        event = message(key, text)
        if quote:
            event["message"] = {"extendedTextMessage":{"text":text,"contextInfo":{
                "stanzaId":quote,"quotedMessage":{"conversation":"Use fake name"}}}}
        assert hook(client, provider, instance, event).status_code == 204
        return provider.sent[-1][2]

    rag.choose("prepare_order", items=[{"item":"menu:soup","quantity":1}],
               fulfillment="delivery", name="Umair", address="House 3 Burewala")
    assert "contact number" in send("a", "Order one soup for delivery to Umair at House 3 Burewala")
    assert "Umair" in send("b", "03001234567", "sent-1")
    rag.choose("prepare_order", name="Ahmed")
    assert "Ahmed" in send("c", "Actually change the name to Ahmed")
    assert "earlier" in send("d", "Yes", "sent-2")
    assert not any("/website_actions/" in path for path in fake_db.docs)
    send("e", "Yes, please confirm")
    send("e", "Yes, please confirm")
    rows = [row for path,row in fake_db.docs.items() if "/website_actions/" in path]
    assert len(rows) == 1 and rows[0]["details"]["name"] == "Ahmed"
    assert rows[0]["details"]["address"] == "House 3 Burewala"


def test_response_timeout_after_save(client, make_business, fake_db, monkeypatch):
    from tests.test_widget_stream import setup, stream
    business = make_business()
    rag, _, session = setup(client, business)
    settings_for(client, business, orders_enabled=True, delivery_enabled=True,
                 menu=[{"id":"soup","name":"Soup","price_minor":700}])
    rag.choose("prepare_order", items=[{"item":"menu:soup","quantity":1}], fulfillment="delivery")
    assert "name" in stream(client, session, "Order one soup for delivery")[-1]["answer"]
    monkeypatch.setenv("OPENAI_RESPONSE_MODEL", "mock")
    original = rag.create
    attempts = []
    def create(**request):
        if request.get("model") == "mock":
            attempts.append(True)
            raise TimeoutError()
        return original(**request)
    monkeypatch.setattr(rag, "create", create)
    rag.choose("route_conversation", intents=["workflow_update"], interaction="field_reply", field_value="Umair")
    assert "address" in stream(client, session, "Umair.")[-1]["answer"]
    assert attempts
    assert any(r.get("tool_state", {}).get("draft", {}).get("name") == "Umair" for r in fake_db.docs.values() if r.get("tool_state"))


def test_evening_booking(client, make_business):
    from datetime import date, timedelta
    from tests.test_widget_stream import setup, stream, complete_contact
    business = make_business()
    rag, _, session = setup(client, business)
    day = (date.today() + timedelta(days=3)).isoformat()
    settings_for(client, business, reservations_enabled=True, timezone="Asia/Karachi",
                 slots=[{"date":day, "time":t, "seats":4} for t in ("12:00", "20:00")])
    rag.choose("prepare_reservation", date=day, guests=3, period="evening", name="Invented")
    answer = stream(client, session, f"Table for three on {day} in the evening")[-1]["answer"]
    assert "20:00" in answer and "12:00" not in answer
    assert "name" in stream(client, session, "8 PM is fine")[-1]["answer"]
    rag.choose("prepare_reservation", name="Sam")
    proposal = complete_contact(client, session, stream(client, session, "Sam")[-1])
    assert "20:00" in proposal["summary"]
    assert "Reservation confirmed" in stream(client, session, "Yes")[-1]["answer"]


def test_resume_after_history_rollover(client, make_business, evolution, fake_db):
    from copy import deepcopy
    provider, rag = evolution
    business = make_business()
    instance = connect(client, provider, business, create_agent(client, business["id"]).json())
    open_connection(client, provider, instance)
    settings_for(client, business, orders_enabled=True, delivery_enabled=True,
                 menu=[{"id":"soup","name":"Soup","price_minor":700}])
    def send(key, text):
        assert hook(client, provider, instance, message(str(key), text)).status_code == 204
        return provider.sent[-1][2]
    rag.choose("prepare_order", items=[{"item":"menu:soup","quantity":1}],
               fulfillment="delivery", name="Umair")
    assert "address" in send(1, "Order a soup for delivery. My name is Umair.")
    rag.answer("Open at 9 AM.")
    choose_many(rag, ("route_conversation", {"intents":["business_information"],"search_query":"hours"}),
                ("prepare_order", {"address":"opening hours"}))
    assert "9 AM" in send(2, "What are your opening hours?")
    for n in range(3, 12):
        send(n, "Hi")
    # Rehydrate the database from persisted data without retaining object references.
    snapshot = deepcopy(fake_db.docs)
    fake_db.docs.clear()
    fake_db.docs.update(snapshot)
    rag.choose("prepare_order", address="House 3 Burewala")
    answer = send(12, "House 3 Burewala. Use my WhatsApp number.")
    assert "Umair" in answer and "House 3 Burewala" in answer and "923001234567" in answer
    assert not any("/website_actions/" in p for p in fake_db.docs)
    send(13, "Yes")
    assert sum("/website_actions/" in p for p in fake_db.docs) == 1


def test_urdu_consent_is_separate_from_confirmation(client, make_business, evolution, fake_db):
    provider, rag = evolution
    business = make_business()
    instance = connect(client, provider, business, create_agent(client, business["id"]).json())
    open_connection(client, provider, instance)
    settings_for(client, business, orders_enabled=True,
                 menu=[{"id":"soup","name":"Soup","price_minor":700}])
    def send(key, text):
        assert hook(client, provider, instance, message(key, text)).status_code == 204
        return provider.sent[-1][2]
    choose_many(rag, ("prepare_order", {"items":[{"item":"menu:soup","quantity":1}]}),
                ("route_conversation", {"intents":["order_creation"],"reply_language":"ur"}))
    assert "نمبر" in send("u1", "ایک سوپ آرڈر کر دیں")
    assert "923001234567" in send("u2", "جی ہاں")
    assert not any("/website_actions/" in p for p in fake_db.docs)
    send("u3", "تصدیق کریں")
    rows = [r for p,r in fake_db.docs.items() if "/website_actions/" in p]
    assert len(rows) == 1 and rows[0]["status"] == "received"
