"""Public streaming and Firestore-backed restaurant action regressions."""
from datetime import date, timedelta
import json
from types import SimpleNamespace

import pytest

from app.api.routes.public_widget import get_widget_rag_factory
from app.dependencies.rag import get_rag_service
from app.schemas.rag import RagQueryOut
from tests.conftest import ALLOWED_ORIGIN, bearer
from tests.test_agents import FakeRag, create_agent
from tests.test_website_deployments import create_deployment, initialize, send


class ModelStream:
    def __init__(self, chunks):
        self.chunks = chunks

    def __enter__(self):
        return iter(self.chunks)

    def __exit__(self, *_):
        return False


class StreamingRag(FakeRag):
    def __init__(self):
        super().__init__()
        self.settings.openai_chat_model = "test-model"
        self.openai = SimpleNamespace(chat=SimpleNamespace(completions=self))
        self.chunks = []
        self.requests = []
        self.answer_text = ""

    def create(self, **request):
        self.requests.append(request)
        if self.chunks is None:
            return super().create(**request)
        return ModelStream(
            [SimpleNamespace(choices=[SimpleNamespace(delta=delta)]) for delta in self.chunks]
        )

    def answer(self, *pieces):
        self.answer_text = "".join(pieces)
        self.chunks = None

    def generate_answer(self, question, sources, **kwargs):
        if not self.answer_text:
            return super().generate_answer(question, sources, **kwargs)
        return RagQueryOut(answer=self.answer_text, sources=sources, sufficient_context=True)

    def choose(self, tool_name, **arguments):
        parts = json.dumps(arguments)
        self.chunks = [
            SimpleNamespace(content=None, tool_calls=[SimpleNamespace(
                index=0, function=SimpleNamespace(name=tool_name, arguments=parts[:2])
            )]),
            SimpleNamespace(content=None, tool_calls=[SimpleNamespace(
                index=0, function=SimpleNamespace(name=None, arguments=parts[2:])
            )]),
        ]
        if tool_name == "prepare_order":
            intent = "order_edit" if arguments.get("edits") else "order_creation"
            self.chunks.append(SimpleNamespace(content=None, tool_calls=[SimpleNamespace(
                index=1, function=SimpleNamespace(name="route_conversation", arguments=json.dumps({"intents": [intent]})),
            )]))


def setup(client, business, **branding):
    rag = StreamingRag()
    client.app.dependency_overrides[get_widget_rag_factory] = lambda: lambda: rag
    agent = create_agent(client, business["id"]).json()
    deployment = create_deployment(client, business["id"], agent["agent_id"], **branding).json()
    session = initialize(client, deployment["deployment_id"]).json()
    return rag, deployment, session


def stream(client, session, message, **extra):
    response = client.post("/api/v1/public/widget/chat/stream", json={
        "session_token": session["session_token"], "site_origin": "https://www.example.com",
        "message": message, **extra,
    })
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("application/x-ndjson")
    return [json.loads(line) for line in response.text.splitlines()]


def complete_contact(client, session, response):
    assert response["confirmation"] is None
    assert "contact number" in response["answer"]
    notes = stream(client, session, "+92 300 1234567")[-1]
    assert notes["confirmation"] is not None  # notes are optional, review is already available
    assert "additional details" in notes["answer"]
    return stream(client, session, "None")[-1]["confirmation"]


def operations_url(business):
    return f"/api/v1/businesses/{business['id']}/website-deployments/operations/restaurant"


def settings_for(client, business, **kwargs):
    response = client.put(operations_url(business), json=kwargs, headers=bearer("alice"))
    assert response.status_code == 200, response.text
    return response.json()


def test_other_business_uses_only_knowledge(client, make_business, fake_db, monkeypatch):
    monkeypatch.setenv("BILLING_ENFORCE_LIMITS", "true")
    business = make_business(business_type="other", name="Bookshop")
    rag, deployment, session = setup(client, business)
    client.app.dependency_overrides[get_rag_service] = lambda: rag
    rag.choose("prepare_order", items=[])
    base = f"/api/v1/businesses/{business['id']}"
    preview = client.post(f"{base}/agents/{deployment['agent_id']}/chat",
                          json={"message": "What are your hours?"}, headers=bearer("alice"))
    assert preview.status_code == 200, preview.text
    assert send(client, session["session_token"]).status_code == 200
    result = stream(client, session, "What are your hours?")[-1]
    assert result["type"] == "done" and result["sources"]
    assert result["confirmation"] is None and not result["options"]
    assert rag.searched_businesses == [business["id"]] * 3
    assert not rag.requests
    assert stream(client, session, "Confirm", confirmation_id="a" * 32)[-1]["type"] == "error"
    assert stream(client, session, "Select", choice_id="b" * 32)[-1]["type"] == "error"
    rag.retrieve_sources = lambda *args, **kwargs: []
    result = stream(client, session, "Book an appointment for 5 pm")[-1]
    assert result["type"] == "done" and result["answer"] and not result["sources"]
    assert not result["confirmation"] and not rag.requests
    assert not any("/website_actions/" in path for path in fake_db.docs)


def test_stream_preserves_scope_and_public_branding(client, make_business):
    business = make_business(business_type="clinic")
    rag, deployment, session = setup(
        client, business, theme="dark", suggested_questions=["When are you open?"],
        secondary_color="#abcdef", business_logo_url="https://images.example.com/logo.png",
    )
    assert session["config"]["theme"] == "dark"
    assert session["config"]["business_name"] == business["name"]
    assert session["config"]["suggested_questions"] == ["When are you open?"]
    rag.answer("We close at ", "**5 PM**.")
    events = stream(client, session, "When are you open?")
    assert [event["type"] for event in events] == ["delta", "done"]
    assert events[-1]["answer"] == "We close at **5 PM**."
    assert events[-1]["sources"] == [{
        "title": "Opening hours", "document_name": None, "excerpt": "Open daily from 9 AM to 5 PM.",
    }]
    assert [tool["function"]["name"] for tool in rag.requests[0]["tools"]] == ["route_conversation"]
    assert rag.searched_businesses == [business["id"]]
    client.patch(
        f"/api/v1/businesses/{business['id']}/website-deployments/{deployment['deployment_id']}",
        json={"allowed_domains": ["new.example.com"]}, headers=bearer("alice"),
    )
    response = client.post("/api/v1/public/widget/chat/stream", json={
        "session_token": session["session_token"], "site_origin": "https://www.example.com", "message": "Hi",
    })
    assert response.status_code == 403


def test_pickup_order_requires_explicit_scoped_idempotent_confirmation(client, make_business, fake_db):
    business = make_business()
    rag, deployment, session = setup(client, business)
    menu = [{"id": "soup", "name": "Tomato soup", "price_minor": 1250}]
    settings_for(client, business, orders_enabled=True, menu=menu)
    denied = client.put(operations_url(business), json={}, headers=bearer("bob"))
    assert denied.status_code in (403, 404)
    cors = client.options(operations_url(business), headers={
        "Origin": ALLOWED_ORIGIN, "Access-Control-Request-Method": "PUT",
    })
    assert cors.status_code == 200

    rag.choose("check_menu", query="soup")
    lookup = stream(client, session, "Is soup available?")[-1]
    assert "USD 12.50" in lookup["answer"] and lookup["options"] == []
    rag.choose("prepare_order", items=[{"item": "soup"}])
    result = stream(client, session, "I'd like soup")[-1]
    assert "How many" in result["answer"]
    assert result["confirmation"] is None
    rag.choose("prepare_order", items=[{"item": "soup", "quantity": 2}])
    proposal = complete_contact(client, session, stream(client, session, "Two, please")[-1])
    assert "USD 25.00" in proposal["summary"]
    assert not any("/website_actions/" in path for path in fake_db.docs)

    other_session = initialize(client, deployment["deployment_id"]).json()
    assert stream(client, other_session, "Confirm", confirmation_id=proposal["id"])[-1]["type"] == "error"
    other_business = make_business(user="bob")
    other_agent = create_agent(client, other_business["id"], user="bob").json()
    other_deployment = create_deployment(client, other_business["id"], other_agent["agent_id"], user="bob").json()
    cross_tenant = initialize(client, other_deployment["deployment_id"]).json()
    assert stream(client, cross_tenant, "Confirm", confirmation_id=proposal["id"])[-1]["type"] == "error"

    record = stream(client, session, "Confirm", confirmation_id=proposal["id"])[-1]
    assert "Pickup order placed" in record["answer"]
    assert proposal["id"][:10] in record["answer"]
    assert stream(client, session, "Confirm", confirmation_id=proposal["id"])[-1] == record
    records = client.get(operations_url(business) + "/actions", headers=bearer("alice")).json()
    assert len(records) == 1
    assert records[0]["id"] == proposal["id"]
    assert records[0]["details"]["total_minor"] == 2500
    assert records[0]["channel"] == "website"
    assert records[0]["details"]["contact_number"] == "+92 300 1234567"
    assert records[0]["details"]["notes"] == ""
    action = operations_url(business) + f"/actions/{proposal['id']}"
    assert client.delete(action, headers=bearer("bob")).status_code == 404
    assert client.delete(action, headers=bearer("alice")).status_code == 204
    assert client.get(operations_url(business) + "/actions", headers=bearer("alice")).json() == []
    assert stream(client, session, "Confirm", confirmation_id=proposal["id"])[-1]["type"] == "error"
    assert client.get(operations_url(other_business) + "/actions", headers=bearer("bob")).json() == []
    assert len(rag.requests) == 2


def test_reservation_draft_merges_fields_and_rechecks_capacity(client, make_business):
    business = make_business()
    rag, deployment, session = setup(client, business)
    day = (date.today() + timedelta(days=7)).isoformat()
    settings_for(client, business, reservations_enabled=True, timezone="Asia/Karachi",
                 slots=[{"date": day, "time": "18:00", "seats": 4}])
    for message, arguments, expected in [
        ("I'd like a reservation", {}, "What name"),
        ("It's Sam", {"name": "Sam"}, "What date"),
        (day, {"date": day}, "What time"),
        ("6 pm", {"time": "18:00"}, "How many guests"),
    ]:
        rag.choose("prepare_reservation", **arguments)
        assert expected in stream(client, session, message)[-1]["answer"]
    rag.choose("prepare_reservation", guests=4)
    proposal = complete_contact(client, session, stream(client, session, "Four guests")[-1])
    assert f"Sam · 4 guests · {day} at 18:00 (Asia/Karachi)" in proposal["summary"]

    competing = initialize(client, deployment["deployment_id"]).json()
    rag.choose("prepare_reservation", name="Taylor", date=day, time="18:00", guests=1)
    competing_proposal = complete_contact(client, competing, stream(client, competing, "Book for Taylor")[-1])
    assert "Reservation confirmed" in stream(client, session, "Confirm", confirmation_id=proposal["id"])[-1]["answer"]
    denied = stream(client, competing, "Confirm", confirmation_id=competing_proposal["id"])[-1]
    assert denied["type"] == "error"
    assert "aren't enough seats" in denied["message"]
    action = operations_url(business) + f"/actions/{proposal['id']}"
    assert client.delete(action, headers=bearer("alice")).status_code == 204
    assert client.delete(action, headers=bearer("alice")).status_code == 404
    assert "Reservation confirmed" in stream(
        client, competing, "Confirm", confirmation_id=competing_proposal["id"],
    )[-1]["answer"]


def test_order_price_change_and_model_confirmation_attempt_cannot_write(client, make_business, fake_db):
    business = make_business()
    rag, _, session = setup(client, business)
    settings_for(client, business, orders_enabled=True,
                 menu=[{"id": "soup", "name": "Soup", "price_minor": 1250}])
    rag.choose("create_order", items=[{"item": "soup", "quantity": 1}])
    rejected = stream(client, session, "Order soup now")[-1]
    assert "isn't available" in rejected["answer"] and rejected["confirmation"] is None
    rag.choose("prepare_order", items=[{"item": "soup", "quantity": 1}])
    proposal = complete_contact(client, session, stream(client, session, "One soup")[-1])
    settings_for(client, business, orders_enabled=True,
                 menu=[{"id": "soup", "name": "Soup", "price_minor": 1500}])
    denied = stream(client, session, "Confirm", confirmation_id=proposal["id"])[-1]
    assert denied["type"] == "error"
    assert "price changed" in denied["message"]
    assert not any("/website_actions/" in path for path in fake_db.docs)


def test_live_menu_and_reservation_tools_work_in_widget_and_dashboard(client, make_business, fake_db):
    business = make_business()
    rag, deployment, session = setup(client, business)
    client.app.dependency_overrides[get_rag_service] = lambda: rag
    day = (date.today() + timedelta(days=7)).isoformat()
    settings_for(
        client, business, orders_enabled=True, reservations_enabled=True, timezone="Asia/Karachi",
        menu=[{"id": "bbq-chicken", "name": "BBQ Chicken Burger", "price_minor": 1500}],
        slots=[{"date": day, "time": "18:00", "seats": 4}],
    )
    rag.choose("prepare_order", items=[{"item": "chicken burgers", "quantity": 2}])
    ordered = stream(client, session, "I want to order two chicken burgers")[-1]
    assert "2 × BBQ Chicken Burger" in complete_contact(client, session, ordered)["summary"]
    assert rag.requests[-1]["tool_choice"] == "required"
    assert rag.searched_businesses == []

    rag.choose("check_reservation_slots", date=day, guests=3)
    available = stream(client, session, "What slots are available?")[-1]
    assert f"{day} at 18:00" in available["answer"]
    assert "Asia/Karachi" in available["answer"]
    assert rag.requests[-1]["tool_choice"] == "required"

    rag.choose("prepare_reservation", name="Sam", date=day, time="19:00", guests=3)
    alternative = stream(client, session, "Book a table for Sam at 7pm")[-1]
    assert alternative["confirmation"] is None
    assert f"{day} at 18:00" in alternative["answer"]

    dashboard = f"/api/v1/businesses/{business['id']}/agents/{deployment['agent_id']}/chat"
    rag.choose("prepare_reservation", name="Sam", date=day, time="18:00")
    first = client.post(dashboard, json={"message": "Book a table at 6pm for Sam"}, headers=bearer("alice"))
    assert first.status_code == 200, first.text
    assert "How many guests" in first.json()["assistant_message"]["content"]
    rag.choose("prepare_reservation", guests=3)
    preview = client.post(dashboard, json={
        "message": "Three guests", "conversation_id": first.json()["conversation_id"],
    }, headers=bearer("alice"))
    assert preview.status_code == 200, preview.text
    assert "contact number" in preview.json()["assistant_message"]["content"]
    preview_id = first.json()["conversation_id"]
    reply = client.post(dashboard, json={"message": "+92 300 1234567", "conversation_id": preview_id}, headers=bearer("alice"))
    assert "additional details" in reply.json()["assistant_message"]["content"]
    reply = client.post(dashboard, json={"message": "None", "conversation_id": preview_id}, headers=bearer("alice"))
    assert f"Sam · 3 guests · {day} at 18:00" in reply.json()["assistant_message"]["content"]
    assert "Preview only" in reply.json()["assistant_message"]["content"]

    rag.choose("check_menu", query="chicken burgers")
    legacy = send(client, session["session_token"], message="Show the menu")
    assert legacy.status_code == 200, legacy.text
    assert "BBQ Chicken Burger" in legacy.json()["answer"]
    assert not any("/website_actions/" in path for path in fake_db.docs)


def test_saved_operations_distinguish_disabled_actions_and_ambiguous_items(client, make_business):
    business = make_business()
    rag, _, session = setup(client, business)
    menu = [
        {"id": "chicken-burger", "name": "Chicken Burger", "price_minor": 1000},
        {"id": "veggie-burger", "name": "Veggie Burger", "price_minor": 1100},
    ]
    settings_for(client, business, menu=menu)
    rag.choose("prepare_order", items=[{"item": "burgers", "quantity": 1}])
    disabled = stream(client, session, "I want to order one burger")[-1]
    assert "turned off" in disabled["answer"]
    assert disabled["confirmation"] is None

    settings_for(client, business, menu=menu, orders_enabled=True)
    ambiguous = stream(client, session, "I want to order one burger")[-1]
    assert "Chicken Burger" in ambiguous["answer"] and "Veggie Burger" in ambiguous["answer"]
    assert ambiguous["options"] == []
    assert ambiguous["confirmation"] is None


@pytest.mark.parametrize(
    "selection", ["Chicken tikka large", "Tikka Pizza Large (003)", "003", "legacy", "narrow"],
)
def test_pizza_order_resolves_saved_choices_without_repeating_the_question(
    client, make_business, fake_db, selection,
):
    business = make_business()
    rag, _, session = setup(client, business)
    menu = [
        {"id": "001", "name": "Chicken Tikka Pizza Small", "price_minor": 800},
        {"id": "002", "name": "Chicken Tikka Pizza Medium", "price_minor": 1200},
        {"id": "003", "name": "Chicken Tikka Pizza Large", "price_minor": 1600},
        {"id": "004", "name": "Fajita", "category": "Pizza", "size": "Large", "price_minor": 1500,
         "attributes": [{"label": "Crust", "value": "Thin"}]},
    ]
    settings_for(client, business, menu=menu, orders_enabled=True)
    rag.choose("prepare_order", items=[{"item": "pizza"}])
    choices = stream(client, session, "I want to order pizza.")[-1]
    assert choices["options"] == [] and "Fajita · Large" in choices["answer"]
    assert "Chicken Tikka Pizza Large · USD 16.00" in choices["answer"]
    rag.answer("This turn should use the saved options rather than the model.")

    if selection == "legacy":
        state = next(doc["tool_state"] for doc in fake_db.docs.values() if doc.get("tool_state"))
        old_id = "1" * 32
        state["options"][0]["id"] = old_id
        old_button = stream(client, session, "Chicken Tikka Pizza Small", choice_id=old_id)[-1]
        assert old_button["code"] == "widget_choice_expired"
        state.pop("options")
        state.pop("choice_line")
        state["draft"]["items"][0]["item"] = "Chicken Tikka Pizza"
        chosen = stream(client, session, "003")[-1]
    elif selection == "narrow":
        narrowed = stream(client, session, "Chicken tikka")[-1]
        assert narrowed["options"] == [] and "Fajita" not in narrowed["answer"]
        chosen = stream(client, session, "Large wala")[-1]
    else:
        chosen = stream(client, session, selection)[-1]
    assert "How many" in chosen["answer"]
    assert "Chicken Tikka Pizza Large" in chosen["answer"]
    assert chosen["options"] == []

    proposed = complete_contact(client, session, stream(client, session, "Two, please.")[-1])
    assert "2 × Chicken Tikka Pizza Large" in proposed["summary"]
    assert "USD 32.00" in proposed["summary"]
    assert len(rag.requests) == 1
    assert not any("/website_actions/" in path for path in fake_db.docs)
    confirmed = stream(client, session, "Confirm", confirmation_id=proposed["id"])[-1]
    assert "Pickup order placed" in confirmed["answer"]


def test_deals_use_configured_bundle_prices_and_recheck_component_availability(
    client, make_business, fake_db,
):
    business = make_business()
    rag, _, session = setup(client, business)
    menu = [
        {"id": "003", "name": "Chicken Tikka Pizza Large", "price_minor": 1700},
        {"id": "cola", "name": "Cola", "price_minor": 300},
    ]
    deal = {"id": "pizza-meal", "name": "Pizza Meal Deal", "price_minor": 1900,
            "items": [{"item_id": "003", "quantity": 1}, {"item_id": "cola", "quantity": 2}]}
    invalid = client.put(operations_url(business), json={
        "menu": menu, "deals": [{**deal, "items": [{"item_id": "missing"}]}],
    }, headers=bearer("alice"))
    assert invalid.status_code == 422

    settings_for(client, business, menu=menu, deals=[deal], orders_enabled=True)
    rag.choose("check_deals")
    listed = stream(client, session, "Do you have any deals?")[-1]
    assert listed["options"] == [] and "USD 19.00" in listed["answer"] and "2 × Cola" in listed["answer"]
    rag.choose("prepare_order", items=[{"item": "deal:pizza-meal", "quantity": 1}])
    quote = complete_contact(client, session, stream(client, session, "I'll take one Pizza Meal Deal")[-1])
    assert "USD 19.00" in quote["summary"]

    menu[1]["available"] = False
    settings_for(client, business, menu=menu, deals=[deal], orders_enabled=True)
    blocked = stream(client, session, "Confirm", confirmation_id=quote["id"])[-1]
    assert blocked["type"] == "error"
    assert not any("/website_actions/" in path for path in fake_db.docs)
    rag.choose("check_deals")
    unavailable = stream(client, session, "Show all deals")[-1]
    assert unavailable["options"] == [] and "no available deals" in unavailable["answer"]

    menu[1]["available"] = True
    settings_for(client, business, menu=menu, deals=[deal], orders_enabled=True)
    assert "cleared" in stream(client, session, "Cancel")[0]["answer"]
    rag.choose("prepare_order", items=[{"item": "deal:pizza-meal", "quantity": 1}])
    quote = complete_contact(client, session, stream(client, session, "Order one Pizza Meal Deal")[-1])
    assert "Pickup order placed" in stream(client, session, "Confirm", confirmation_id=quote["id"])[-1]["answer"]
    receipt = client.get(operations_url(business) + "/actions", headers=bearer("alice")).json()[0]
    assert receipt["details"]["items"][0]["included_items"][1] == {
        "item_id": "cola", "quantity": 2, "name": "Cola",
    }
