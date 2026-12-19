"""Website routing and action regressions with a mocked OpenAI stream."""
from datetime import date, datetime, timedelta
import json
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from app.schemas.rag import RagQueryOut
from tests.conftest import bearer
from tests.test_website_deployments import initialize
from tests.test_widget_stream import complete_contact, operations_url, setup, settings_for, stream


def choose_many(rag, *specifications):
    rag.chunks = [SimpleNamespace(content=None, tool_calls=[
        SimpleNamespace(index=index, function=SimpleNamespace(name=name, arguments=json.dumps(arguments)))
        for index, (name, arguments) in enumerate(specifications)
    ])]


def configure(client, business, deployment, **intelligence):
    return client.patch(
        f"/api/v1/businesses/{business['id']}/agents/{deployment['agent_id']}",
        headers=bearer("alice"), json={"intelligence": intelligence},
    )


def test_multiple_live_lookups_then_dependent_preparation(client, make_business, fake_db):
    business = make_business()
    rag, _, session = setup(client, business)
    day = (date.today() + timedelta(days=2)).isoformat()
    settings_for(client, business, orders_enabled=True, reservations_enabled=True,
                 menu=[{"id": "soup", "name": "Soup", "price_minor": 600}],
                 slots=[{"date": day, "time": "18:00", "seats": 5}])
    choose_many(rag, ("check_menu", {"query": "soup"}), ("check_reservation_slots", {"date": day}),
                ("prepare_reservation", {"date": day, "time": "18:00", "guests": 2}))
    result = stream(client, session, "How much is soup and could we book for two at 6?")[-1]
    assert "USD 6.00" in result["answer"] and "18:00" in result["answer"]
    assert "What name" in result["answer"]
    assert rag.requests[-1]["parallel_tool_calls"] is True
    state = next(row["tool_state"] for row in fake_db.docs.values() if row.get("tool_state"))
    assert state["missing_fields"] == ["name"] and state["draft"]["guests"] == 2
    rag.choose("prepare_reservation", name="Sam")
    proposal = complete_contact(client, session, stream(client, session, "Sam")[-1])
    assert "Sam" in proposal["summary"]
    assert not any("/website_actions/" in path for path in fake_db.docs)


def test_disabled_tool_blocks_preparation_and_confirmation(client, make_business, fake_db):
    business = make_business()
    rag, deployment, session = setup(client, business)
    settings_for(client, business, orders_enabled=True, menu=[{"id": "soup", "name": "Soup", "price_minor": 600}])
    rag.choose("prepare_order", items=[{"item": "soup", "quantity": 1}])
    proposal = complete_contact(client, session, stream(client, session, "order one soup")[-1])
    assert configure(client, business, deployment, disabled_tools=["prepare_order"]).status_code == 200
    assert stream(client, session, "Confirm", confirmation_id=proposal["id"])[-1]["type"] == "error"
    rag.choose("prepare_order", items=[{"item": "soup", "quantity": 2}])
    assert "isn't available" in stream(client, session, "I would like two soups")[-1]["answer"]
    assert not any("/website_actions/" in path for path in fake_db.docs)


def test_scoped_preferences_and_no_evidence_fallback(client, make_business):
    business = make_business()
    rag, deployment, one = setup(client, business)
    two = initialize(client, deployment["deployment_id"]).json()
    assert configure(client, business, deployment, memory_enabled=True).status_code == 200
    assert "Hello there" in stream(client, one, "Hello")[-1]["answer"]
    stream(client, one, "keep replies brief")
    assert not rag.requests
    rag.answer("Our hours are in the business information.")
    stream(client, one, "When are you open?")
    assert '"style": "brief"' in rag.requests[-1]["messages"][0]["content"]
    stream(client, two, "When are you open?")
    assert '"style": "brief"' not in rag.requests[-1]["messages"][0]["content"]
    stream(client, one, "forget my preferences")
    stream(client, one, "When are you open?")
    assert '"style": "brief"' not in rag.requests[-1]["messages"][0]["content"]
    rag.retrieve_sources = lambda *_args, **_kwargs: []
    rag.answer("It costs $999.")
    result = stream(client, one, "How much is the consultation?")[-1]
    assert "couldn’t verify" in result["answer"] and "999" not in result["answer"]


def test_status_receipt_is_visible_only_in_the_originating_conversation(client, make_business, fake_db):
    business = make_business()
    rag, deployment, origin = setup(client, business)
    other_chat = initialize(client, deployment["deployment_id"]).json()
    settings_for(client, business, orders_enabled=True, menu=[{"id": "soup", "name": "Soup", "price_minor": 600}])
    rag.choose("prepare_order", items=[{"item": "soup", "quantity": 1}])
    proposal = complete_contact(client, origin, stream(client, origin, "Order one soup")[-1])
    reference = proposal["id"]
    for _ in range(2):
        result = stream(client, origin, "Confirm", confirmation_id=reference)[-1]
        assert "Pickup order placed" in result["answer"]
    assert sum("/website_actions/" in path for path in fake_db.docs) == 1
    rag.choose("route_conversation", intents=["order_status"], reference=reference)
    assert "received your request" in stream(client, origin, f"What is the status of {reference}?")[-1]["answer"]
    assert "couldn't find" in stream(client, other_chat, f"What is the status of {reference}?")[-1]["answer"]


def test_edit_and_fulfillment_preserve_validated_draft(client, make_business):
    business = make_business()
    rag, _, session = setup(client, business)
    settings_for(client, business, orders_enabled=True, menu=[
        {"id": "soup", "name": "Soup", "price_minor": 600},
        {"id": "salad", "name": "Salad", "price_minor": 800},
    ])
    rag.choose("prepare_order", items=[{"item": "soup", "quantity": 2}], fulfillment="delivery")
    response = stream(client, session, "Order two soups for delivery")[-1]
    assert "pickup" in response["answer"] and response["confirmation"] is None
    assert "contact number" in stream(client, session, "Pickup")[-1]["answer"]
    assert "additional details" in stream(client, session, "+92 300 1234567")[-1]["answer"]
    rag.choose("prepare_order", items=[{"item": "salad", "quantity": 1}])
    response = stream(client, session, "Actually change that to one salad")[-1]
    assert "additional details" in response["answer"]
    summary = stream(client, session, "No notes")[-1]["confirmation"]["summary"]
    assert "Salad" in summary and "Soup" not in summary and "USD 8.00" in summary


def test_ambiguous_or_unsupported_model_text_is_not_streamed(client, make_business):
    business = make_business()
    rag, _, session = setup(client, business)
    rag.answer("The consultation costs ", "$999.")
    response = stream(client, session, "How much is a consultation?")
    assert [row["type"] for row in response] == ["done"]
    assert "999" not in response[0]["answer"]
    rag.choose("route_conversation", intents=["clarification"], response="clarify")
    assert "Could you share" in stream(client, session, "Can you do that?")[-1]["answer"]


def test_roman_urdu_language_question_does_not_need_business_knowledge(client, make_business):
    rag, _, session = setup(client, make_business())
    result = stream(client, session, "ap urdu me baat nhi kr skte?")[-1]
    assert "Ji bilkul" in result["answer"]
    assert "Roman Urdu" in result["answer"] and result["sources"] == []
    assert not rag.requests and not rag.searched_businesses

    rag.choose("route_conversation", intents=["language_preference"], reply_language="ur-Latn")
    result = stream(client, session, "English thori mushkil hai, zara apni zubaan mein guftagu ho sakti hai?")[-1]
    assert "Roman Urdu" in result["answer"]


def test_cheapest_menu_question_returns_one_available_item_without_checkout(client, make_business, fake_db):
    business = make_business()
    rag, deployment, session = setup(client, business)
    menu = [
        {"id": "pizza", "name": "Pizza", "price_minor": 900},
        {"id": "tea", "name": "Tea", "price_minor": 100, "available": False},
        {"id": "soup", "name": "Soup", "price_minor": 300},
    ]
    settings_for(client, business, orders_enabled=True, menu=menu)
    result = stream(client, session, "ap k menu me sab se sasta kya he?")[-1]
    assert "Sab se sasta" in result["answer"] and "**Soup**" in result["answer"]
    assert "USD 3.00" in result["answer"] and "Pizza" not in result["answer"] and "Tea" not in result["answer"]
    assert result["options"] == [] and result["confirmation"] is None
    assert not rag.requests and not any(row.get("tool_state") for row in fake_db.docs.values())

    rag.choose("check_menu", sort_by="lowest_price", query="pizza", reply_language="ur-Latn")
    ranked = stream(client, session, "Pizza mein kam paison mein konsa mil jaye ga?")[-1]
    assert "**Pizza**" in ranked["answer"] and ranked["options"] == []

    settings_for(client, business, menu=[{**item, "available": False} for item in menu])
    assert "koi cheez available nahi" in stream(client, session, "ap k menu me sab se sasta kya he?")[-1]["answer"]
    assert configure(client, business, deployment, disabled_tools=["check_menu"]).status_code == 200
    result = stream(client, session, "ap k menu me sab se sasta kya he?")[-1]
    assert "isn't available" in result["answer"] and result["options"] == []


@pytest.mark.parametrize(("question", "answer"), [
    ("jumay ko shutter kab giratay", "Jumay ko hum 5 PM par band karte hain."),
    ("¿A qué hora cierran el viernes?", "El viernes cerramos a las 5 PM."),
])
def test_multilingual_question_can_recover_with_normalized_knowledge_search(client, make_business, question, answer):
    business = make_business()
    rag, _, session = setup(client, business)
    seen = []
    saved_lookup = rag.retrieve_sources

    def lookup(business_id, query, top_k, allowed_sources):
        seen.append((business_id, query, allowed_sources))
        if query == "Friday closing time":
            return saved_lookup(business_id, query, top_k, allowed_sources)
        return []

    def generate(original, sources, **options):
        assert original == question
        assert "visitor's language and script" in options["system_prompt"]
        return RagQueryOut(answer=answer, sufficient_context=True, sources=sources)

    rag.retrieve_sources = lookup
    rag.generate_answer = generate
    rag.choose("route_conversation", intents=["business_information"], search_query="Friday closing time")
    result = stream(client, session, question)[-1]
    assert result["answer"] == answer and result["sources"][0]["title"] == "Opening hours"
    assert rag.requests[-1]["tool_choice"] == "required"
    assert seen == [(business["id"], "Friday closing time", None)]


def test_roman_urdu_question_is_not_saved_as_order_notes(client, make_business, fake_db):
    business = make_business()
    rag, _, session = setup(client, business)
    settings_for(client, business, orders_enabled=True, menu=[{"id": "soup", "name": "Soup", "price_minor": 600}])
    rag.choose("prepare_order", items=[{"item": "soup", "quantity": 1}])
    stream(client, session, "Order one soup")
    stream(client, session, "+92 300 1234567")
    rag.choose("check_menu", sort_by="lowest_price", reply_language="ur-Latn")
    result = stream(client, session, "kam paison wali koi aur cheez batao")[-1]
    assert "Sab se sasta" in result["answer"] and result["confirmation"] is None
    state = next(record["tool_state"] for record in fake_db.docs.values() if record.get("tool_state"))
    assert state["awaiting_contact"] == "notes" and state["draft"]["notes"] is None


def test_order_edits_keep_other_items_and_require_a_new_confirmation(client, make_business, fake_db):
    business = make_business()
    rag, _, session = setup(client, business)
    settings_for(client, business, orders_enabled=True, menu=[
        {"id": "soup", "name": "Soup", "price_minor": 500},
        {"id": "salad", "name": "Salad", "price_minor": 700},
        {"id": "tea", "name": "Tea", "price_minor": 200},
    ])
    rag.choose("prepare_order", items=[{"item": "soup", "quantity": 2}, {"item": "tea", "quantity": 1}])
    original = complete_contact(client, session, stream(client, session, "Order two soups and a tea")[-1])
    clarification = stream(client, session, "Mera order change karna hai")[-1]
    assert "Order mein kya badalna hai?" in clarification["answer"]
    assert clarification["confirmation"] is None

    replaced = stream(client, session, "Replace soup with salad")[-1]["confirmation"]
    assert "2 × Salad" in replaced["summary"] and "1 × Tea" in replaced["summary"]
    assert "Soup" not in replaced["summary"] and "USD 16.00" in replaced["summary"]
    assert "+92 300 1234567" in replaced["summary"] and "Additional details: None" in replaced["summary"]

    choose_many(rag, ("route_conversation", {"intents": ["order_edit"]}), ("prepare_order", {"edits": [
        {"operation": "remove", "item": "Tea"},
        {"operation": "set_quantity", "item": "Salad", "quantity": 3},
        {"operation": "add", "item": "Soup", "quantity": 1},
    ]}))
    edited = stream(client, session, "Chai hata dein, salad teen kar dein aur aik soup bhi daal dein")[-1]["confirmation"]
    assert "3 × Salad" in edited["summary"] and "1 × Soup" in edited["summary"]
    assert "Tea" not in edited["summary"] and "USD 26.00" in edited["summary"]
    for quote in (original, replaced):
        assert stream(client, session, "Confirm", confirmation_id=quote["id"])[-1]["type"] == "error"
    assert not any("/website_actions/" in path for path in fake_db.docs)
    assert "Pickup order place ho gaya" in stream(client, session, "Confirm", confirmation_id=edited["id"])[-1]["answer"]

    guidance = stream(client, session, "Can you change my order?")[-1]
    assert "contact the restaurant" in guidance["answer"] and guidance["confirmation"] is None
    choose_many(rag, ("route_conversation", {"intents": ["order_edit"]}),
                ("prepare_order", {"items": [{"item": "Tea", "quantity": 1}]}))
    result = stream(client, session, "Could the order I just placed be amended to tea instead?")[-1]
    assert "contact the restaurant" in result["answer"] and result["confirmation"] is None
    assert sum("/website_actions/" in path for path in fake_db.docs) == 1


def test_ambiguous_order_edit_keeps_the_draft(client, make_business):
    business = make_business()
    rag, _, session = setup(client, business)
    settings_for(client, business, orders_enabled=True, menu=[
        {"id": "chicken", "name": "Chicken Burger", "price_minor": 500},
        {"id": "veggie", "name": "Veggie Burger", "price_minor": 600},
    ])
    rag.choose("prepare_order", items=[{"item": "chicken", "quantity": 1}, {"item": "veggie", "quantity": 2}])
    complete_contact(client, session, stream(client, session, "Order one chicken burger and two veggie burgers")[-1])
    ambiguous = stream(client, session, "Remove burger from my order")[-1]
    assert "Which item in your order" in ambiguous["answer"] and ambiguous["confirmation"] is None
    amended = stream(client, session, "Remove veggie burger from my order")[-1]["confirmation"]
    assert "1 × Chicken Burger" in amended["summary"] and "Veggie Burger" not in amended["summary"]


def test_delivery_with_variant_split_creates_the_dashboard_order(client, make_business, fake_db):
    business = make_business()
    rag, _, session = setup(client, business)
    settings_for(client, business, orders_enabled=True, delivery_enabled=True, delivery_fee_minor=250, menu=[
        {"id": "large", "name": "Chicken Tikka Pizza", "size": "Large", "price_minor": 1800},
        {"id": "medium", "name": "Chicken Tikka Pizza", "size": "Medium", "price_minor": 1500},
    ])
    rag.choose("prepare_order", items=[{"item": "large chicken tikka pizza", "quantity": 2}])
    assert "pickup or delivery" in stream(client, session, "I want two large chicken tikka pizzas.")[-1]["answer"]
    rag.choose("prepare_order", edits=[{
        "operation": "replace", "item": "menu:large", "replacement": "medium chicken tikka pizza", "split_quantity": 1,
    }])
    assert "pickup or delivery" in stream(client, session, "Make one of them medium.")[-1]["answer"]
    assert "What name" in stream(client, session, "Delivery.")[-1]["answer"]
    rag.choose("prepare_order", name="Ali")
    assert "delivery address" in stream(client, session, "My name is Ali.")[-1]["answer"]
    rag.choose("prepare_order", address="12 Main Street")
    result = stream(client, session, "12 Main Street")[-1]
    proposal = complete_contact(client, session, result)
    assert "USD 35.50" in proposal["summary"] and "Ali" in proposal["summary"]
    assert not any("/website_actions/" in key for key in fake_db.docs)
    completed = stream(client, session, "Yes")[-1]
    assert "Delivery order placed" in completed["answer"] and proposal["id"][:10] in completed["answer"]
    records = client.get(operations_url(business) + "/actions", headers=bearer("alice")).json()
    details = records[0]["details"]
    assert [(item["id"], item["quantity"]) for item in details["items"]] == [("large", 1), ("medium", 1)]
    assert (details["address"], details["total_minor"], details["delivery_fee_minor"]) == ("12 Main Street", 3550, 250)
    rag.choose("route_conversation", intents=["order_status"])
    assert "received your request" in stream(client, session, "Is my order ready?")[-1]["answer"]
    assert not rag.searched_businesses


def test_roman_urdu_order_quantity_and_language_switch_keep_the_draft(client, make_business, fake_db):
    business = make_business()
    rag, _, session = setup(client, business)
    settings_for(client, business, orders_enabled=True, menu=[
        {"id": "zinger", "name": "Zinger Burger", "price_minor": 700},
    ])
    rag.choose("prepare_order", items=[{"item": "zinger burger", "quantity": 1}])
    first = stream(client, session, "Mujhe aik zinger burger order karna hai.")[-1]
    assert "contact number bata dein" in first["answer"]
    updated = stream(client, session, "Do kar do.")[-1]
    assert "contact number bata dein" in updated["answer"]
    draft = next(row["tool_state"]["draft"] for row in fake_db.docs.values() if row.get("tool_state"))
    assert draft["items"] == [{"item": "menu:zinger", "quantity": 2}]
    stream(client, session, "Please reply in English.")
    notes = stream(client, session, "+92 300 1234567")[-1]
    assert "additional details" in notes["answer"]
    quote = stream(client, session, "None")[-1]["confirmation"]
    assert "2 × Zinger Burger" in quote["summary"] and "USD 14.00" in quote["summary"]
    assert "Pickup order placed" in stream(client, session, "Confirm", confirmation_id=quote["id"])[-1]["answer"]
    assert not rag.searched_businesses


def test_live_price_estimate_does_not_stage_an_order_or_search_documents(client, make_business, fake_db):
    business = make_business()
    rag, _, session = setup(client, business)
    settings_for(client, business, orders_enabled=True, menu=[
        {"id": "pizza", "name": "Pizza", "price_minor": 975},
    ])
    rag.choose("check_menu", query="pizza", quantity=2)
    answer = stream(client, session, "How much will two pizzas cost?")[-1]
    assert "2 × Pizza" in answer["answer"] and "USD 19.50" in answer["answer"]
    assert answer["confirmation"] is None and answer["options"] == []
    assert not rag.searched_businesses and not any(row.get("tool_state") for row in fake_db.docs.values())


def test_restaurant_tool_plan_distinguishes_questions_from_orders(client, make_business, fake_db):
    business = make_business()
    rag, _, session = setup(client, business)
    settings_for(client, business, orders_enabled=True, menu=[
        {"id": "zinger", "name": "Zinger Burger", "price_minor": 700},
    ])
    choose_many(rag, ("route_conversation", {"intents": ["price_inquiry"], "reply_language": "ur-Latn"}),
                ("check_menu", {"query": "zinger", "reply_language": "ur-Latn"}),
                ("prepare_order", {"items": [{"item": "menu:zinger", "quantity": 2}]}))
    answer = stream(client, session, "Agar do zinger order karun to pehle qeemat batao")[-1]
    assert "Zinger Burger" in answer["answer"] and "USD 7.00" in answer["answer"]
    assert answer["confirmation"] is None and answer["options"] == []
    assert not any(record.get("tool_state") for record in fake_db.docs.values())
    assert rag.requests[-1]["tool_choice"] == "required"
    assert "menu:zinger" in rag.requests[-1]["messages"][0]["content"]

    choose_many(rag, ("route_conversation", {"intents": ["price_inquiry"]}),
                ("prepare_order", {"items": [{"item": "menu:zinger", "quantity": 2}]}))
    corrected = stream(client, session, "Just the price for two zingers, please")[-1]
    assert "USD 14.00" in corrected["answer"] and corrected["confirmation"] is None
    assert not any(record.get("tool_state") for record in fake_db.docs.values())

    choose_many(rag, ("prepare_order", {"items": [{"item": "menu:zinger", "quantity": 2}]}))
    uncertain = stream(client, session, "Maybe two then?")[-1]
    assert "checking prices and availability" in uncertain["answer"]
    assert not any(record.get("tool_state") for record in fake_db.docs.values())

    rag.choose("prepare_order", items=[{"item": "zingr burger", "quantity": 2}])
    result = stream(client, session, "Haan, do zingr burger de dein")[-1]
    assert "contact number bata dein" in result["answer"] and result["options"] == []
    draft = next(record["tool_state"]["draft"] for record in fake_db.docs.values() if record.get("tool_state"))
    assert draft["items"] == [{"item": "menu:zinger", "quantity": 2}]
    assert not rag.searched_businesses


def test_tomorrow_booking_is_committed_in_business_timezone(client, make_business):
    business = make_business()
    rag, _, session = setup(client, business)
    zone = "Asia/Karachi"
    today = datetime.now(ZoneInfo(zone)).date()
    tomorrow = (today + timedelta(days=1)).isoformat()
    settings_for(client, business, reservations_enabled=True, timezone=zone,
                 slots=[{"date": tomorrow, "time": "20:00", "seats": 4}])
    rag.choose("prepare_reservation", date=tomorrow, time="20:00", guests=4)
    initial = stream(client, session, "I want to reserve a table for four people tomorrow at 8 PM.")[-1]
    assert "What name" in initial["answer"]
    tool = next(row["function"] for row in rag.requests[-1]["tools"] if row["function"]["name"] == "prepare_reservation")
    assert str(today) in tool["description"] and zone in tool["description"]
    rag.choose("prepare_reservation", name="Ali")
    quote = complete_contact(client, session, stream(client, session, "Ali")[-1])
    assert f"{tomorrow} at 20:00" in quote["summary"]
    assert "Reservation confirmed" in stream(client, session, "Yes, confirm")[-1]["answer"]
    record = client.get(operations_url(business) + "/actions", headers=bearer("alice")).json()[0]
    assert (record["details"]["date"], record["details"]["guests"]) == (tomorrow, 4)
    assert not rag.searched_businesses


def test_routed_rag_and_fifteen_message_recall_are_tenant_scoped(client, make_business, fake_db):
    business = make_business()
    rag, _, session = setup(client, business)
    settings_for(client, business, orders_enabled=True, menu=[{"id": "soup", "name": "Soup", "price_minor": 700}])
    rag.choose("prepare_order", items=[{"item": "soup", "quantity": 2}])
    stream(client, session, "Order two soups")
    stream(client, session, "Hello")
    stream(client, session, "Shukriya")
    for index in range(2, 9):
        rag.choose("route_conversation", intents=["thanks"])
        stream(client, session, f"Thank you {index}")
    rag.choose("route_conversation", intents=["custom"], history_excerpt="Thank you 3")
    recall = stream(client, session, "What did I say in the third numbered message?")[-1]
    assert recall["answer"] == "Thank you 3"
    history = rag.requests[-1]["messages"][1:-1]
    assert len(history) == 15 and history[-1]["role"] == "assistant"
    assert "Order two soups" not in [row["content"] for row in history]
    assert not rag.searched_businesses
    draft = next(row["tool_state"]["draft"] for row in fake_db.docs.values() if row.get("tool_state"))
    assert draft["items"][0]["quantity"] == 2
    saved_lookup = rag.retrieve_sources

    def lookup(business_id, query, top_k, allowed_sources):
        local, = saved_lookup(business_id, query, top_k, allowed_sources)
        return [local.model_copy(update={"business_id": "foreign", "excerpt": "A foreign business refund policy."}),
                local.model_copy(update={"title": "Refund policy", "excerpt": "Ask about refunds before preparation."})]

    rag.retrieve_sources = lookup
    rag.answer("Ask about refunds before preparation.")
    result = stream(client, session, "What is your refund policy?")[-1]
    assert [source["title"] for source in result["sources"]] == ["Refund policy"]
    assert rag.searched_businesses == [business["id"]]
