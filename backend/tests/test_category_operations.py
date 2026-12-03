"""Category-specific configuration, agent tools, and booking confirmation regressions."""
from datetime import date, timedelta

import pytest

from tests.conftest import bearer
from tests.test_website_deployments import initialize
from tests.test_widget_stream import setup, stream


def settings_url(business, category):
    return f"/api/v1/businesses/{business['id']}/website-deployments/operations/{category}"


def configuration(category):
    day = (date.today() + timedelta(days=7)).isoformat()
    return {
        "enabled": True, "timezone": "Asia/Karachi",
        "resources": [{
            "id": "first", "name": "Dr. Sam" if category == "clinic" else "Campus tour",
            "description": "General practice" if category == "clinic" else "Main campus",
        }],
        "slots": [{"resource_id": "first", "date": day, "time": "15:30"}],
    }


@pytest.mark.parametrize("category, prepare, availability, book_message, lookup_message, confirmed_text", [
    ("clinic", "prepare_clinic_appointment", "check_clinic_appointment_slots",
     "Book an appointment", "Show appointment availability", "Clinic appointment confirmed"),
    ("school", "prepare_school_visit", "check_school_visit_slots",
     "Book a campus tour", "Show visit slots", "Admissions visit confirmed"),
])
def test_category_widget_can_book_only_its_own_services(
    client, make_business, category, prepare, availability, book_message, lookup_message, confirmed_text,
):
    business = make_business(business_type=category)
    rag, deployment, session = setup(client, business)
    url = settings_url(business, category)
    owner = bearer("alice")
    config = configuration(category)
    assert client.get(url, headers=owner).json()["enabled"] is False
    assert client.put(url, json=config, headers=owner).status_code == 200
    assert client.get(url, headers=owner).json()["resources"] == config["resources"]

    wrong = "school" if category == "clinic" else "clinic"
    assert client.put(settings_url(business, wrong), json=config, headers=owner).status_code == 409
    assert client.get(settings_url(business, "restaurant"), headers=owner).status_code == 409
    assert client.get(url + "/actions", headers=bearer("bob")).status_code in {403, 404}

    rag.choose(availability)
    offered = stream(client, session, lookup_message)[-1]
    assert len(offered["options"]) == 1
    option = offered["options"][0]
    assert config["resources"][0]["name"] in option["label"] and "15:30" in option["label"]
    assert option["price"] == ""
    definitions = {tool["function"]["name"] for tool in rag.requests[-1]["tools"]}
    assert definitions == {prepare, availability, "list_clinic_providers" if category == "clinic" else "list_school_visit_types"}

    # A stable option token belongs to a single visitor conversation.
    contender = initialize(client, deployment["deployment_id"]).json()
    denied = stream(client, contender, "Choose this time", choice_id=option["id"])[-1]
    assert denied["code"] == "widget_choice_expired"
    chosen = stream(client, session, "Choose this time", choice_id=option["id"])[-1]
    assert "What name" in chosen["answer"]

    rag.choose(prepare, name="Alex")
    proposal = stream(client, session, "Alex")[-1]["confirmation"]
    assert "Alex" in proposal["summary"] and "Asia/Karachi" in proposal["summary"]
    assert client.get(url + "/actions", headers=owner).json() == []

    rag.choose(prepare, name="Jordan", resource="first", date=config["slots"][0]["date"], time="15:30")
    competing = stream(client, contender, book_message)[-1]["confirmation"]
    confirmed = stream(client, session, "Confirm", confirmation_id=proposal["id"])[-1]
    assert confirmed_text in confirmed["answer"]
    assert stream(client, session, "Confirm", confirmation_id=proposal["id"])[-1] == confirmed
    assert stream(client, contender, "Confirm", confirmation_id=competing["id"])[-1]["type"] == "error"
    records = client.get(url + "/actions", headers=owner).json()
    assert len(records) == 1 and records[0]["kind"] == prepare
    assert records[0]["details"]["resource_id"] == "first"
    assert client.get(settings_url(business, wrong) + "/actions", headers=owner).status_code == 409

    rag.choose("prepare_order", items=[{"item": "pizza", "quantity": 1}])
    foreign_tool = stream(client, session, "Could you put through some food?")[-1]
    assert foreign_tool["confirmation"] is None
    assert "isn't available" in foreign_tool["answer"]
    assert len(client.get(url + "/actions", headers=owner).json()) == 1


def test_category_change_blocks_a_previously_staged_booking(client, make_business):
    business = make_business(business_type="clinic")
    rag, _, session = setup(client, business)
    owner = bearer("alice")
    config = configuration("clinic")
    clinic = settings_url(business, "clinic")
    assert client.put(clinic, json=config, headers=owner).status_code == 200
    rag.choose("prepare_clinic_appointment", name="Sam", resource="first",
               date=config["slots"][0]["date"], time="15:30")
    proposal = stream(client, session, "Book an appointment")[-1]["confirmation"]
    change = client.patch(f"/api/v1/businesses/{business['id']}", json={"business_type": "school"}, headers=owner)
    assert change.status_code == 200
    assert stream(client, session, "Confirm", confirmation_id=proposal["id"])[-1]["type"] == "error"
    assert client.get(clinic + "/actions", headers=owner).status_code == 409
    assert client.get(settings_url(business, "school") + "/actions", headers=owner).json() == []


def test_clinic_settings_reject_parallel_bookings_for_same_provider(client, make_business):
    business = make_business(business_type="clinic")
    config = configuration("clinic")
    config["slots"][0]["capacity"] = 2
    result = client.put(settings_url(business, "clinic"), json=config, headers=bearer("alice"))
    assert result.status_code == 422


def test_two_clinics_with_identical_slot_keys_have_separate_capacity(client, make_business, fake_db):
    clinics = [make_business(business_type="clinic"), make_business(business_type="clinic")]
    config = configuration("clinic")
    owner = bearer("alice")
    for clinic, visitor in zip(clinics, ("Alex", "Jordan")):
        rag, _, session = setup(client, clinic)
        url = settings_url(clinic, "clinic")
        assert client.put(url, json=config, headers=owner).status_code == 200
        rag.choose("prepare_clinic_appointment", name=visitor, resource="first",
                   date=config["slots"][0]["date"], time="15:30")
        proposal = stream(client, session, "Book an appointment")[-1]["confirmation"]
        assert "Clinic appointment confirmed" in stream(
            client, session, "Confirm", confirmation_id=proposal["id"],
        )[-1]["answer"]
        records = client.get(url + "/actions", headers=owner).json()
        assert [record["details"]["name"] for record in records] == [visitor]
    counts = [doc["bookings"] for path, doc in fake_db.docs.items() if "/operations/clinic-slot-" in path]
    assert counts == [1, 1]


def test_restaurant_cannot_run_clinic_or_school_tools(client, make_business):
    business = make_business(business_type="restaurant")
    rag, _, session = setup(client, business)
    config = {"orders_enabled": True, "menu": [{"id": "pizza", "name": "Pizza", "price_minor": 1000}]}
    assert client.put(settings_url(business, "restaurant"), json=config, headers=bearer("alice")).status_code == 200
    for tool in ("prepare_clinic_appointment", "prepare_school_visit"):
        rag.choose(tool)
        response = stream(client, session, "Can you handle this request?")[-1]
        assert response["confirmation"] is None
        assert "isn't available" in response["answer"]
        assert tool not in {item["function"]["name"] for item in rag.requests[-1]["tools"]}
