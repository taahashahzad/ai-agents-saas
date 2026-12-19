"""Category-specific configuration, agent tools, and booking confirmation regressions."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.services import scheduled_bookings

from tests.conftest import bearer
from tests.test_website_deployments import initialize
from tests.test_widget_stream import complete_contact, setup, stream


def settings_url(business, category):
    return f"/api/v1/businesses/{business['id']}/website-deployments/operations/{category}"


def configuration():
    day = (datetime.now(ZoneInfo("Asia/Karachi")).date() + timedelta(days=2)).isoformat()
    return {
        "enabled": True, "timezone": "Asia/Karachi",
        "resources": [{
            "id": "first", "name": "Dr. Sam",
            "description": "General practice", "duration_minutes": 30, "weekly_hours": [],
        }],
        "slots": [{"resource_id": "first", "date": day, "time": "15:30"}],
    }


def test_clinic_widget_books_only_its_own_doctors(client, make_business):
    category = "clinic"
    prepare = "prepare_clinic_appointment"
    availability = "check_clinic_appointment_slots"
    book_message = "Book an appointment for Jordan"
    lookup_message = "Show appointment availability"
    business = make_business(business_type=category)
    rag, deployment, session = setup(client, business)
    url = settings_url(business, category)
    owner = bearer("alice")
    config = configuration()
    assert client.get(url, headers=owner).json()["enabled"] is False
    assert client.put(url, json=config, headers=owner).status_code == 200
    assert client.get(url, headers=owner).json()["resources"] == config["resources"]

    wrong = "school"
    assert client.put(settings_url(business, wrong), json=config, headers=owner).status_code == 422
    assert client.get(settings_url(business, "restaurant"), headers=owner).status_code == 409
    assert client.get(url + "/actions", headers=bearer("bob")).status_code in {403, 404}

    rag.choose(availability)
    offered = stream(client, session, lookup_message)[-1]
    assert len(offered["options"]) == 1
    option = offered["options"][0]
    assert config["resources"][0]["name"] in option["label"] and "15:30" in option["label"]
    assert option["price"] == ""
    definitions = {tool["function"]["name"] for tool in rag.requests[-1]["tools"]}
    assert definitions == {prepare, availability, "list_clinic_providers", "route_conversation"}

    # A stable option token belongs to a single visitor conversation.
    contender = initialize(client, deployment["deployment_id"]).json()
    denied = stream(client, contender, "Choose this time", choice_id=option["id"])[-1]
    assert denied["code"] == "widget_choice_expired"
    chosen = stream(client, session, "Choose this time", choice_id=option["id"])[-1]
    assert "What name" in chosen["answer"]

    rag.choose(prepare, name="Alex")
    proposal = complete_contact(client, session, stream(client, session, "Alex")[-1])
    assert "Alex" in proposal["summary"] and "Asia/Karachi" in proposal["summary"]
    assert client.get(url + "/actions", headers=owner).json() == []

    rag.choose(prepare, name="Jordan", resource="first", date=config["slots"][0]["date"], time="15:30")
    competing = complete_contact(client, contender, stream(client, contender, book_message)[-1])
    submitted = stream(client, session, "Confirm", confirmation_id=proposal["id"])[-1]
    assert "Clinic appointment request sent" in submitted["answer"]
    assert stream(client, session, "Confirm", confirmation_id=proposal["id"])[-1] == submitted
    assert stream(client, contender, "Confirm", confirmation_id=competing["id"])[-1]["type"] == "error"
    records = client.get(url + "/actions", headers=owner).json()
    assert len(records) == 1 and records[0]["kind"] == prepare
    assert records[0]["details"]["resource_id"] == "first"
    assert records[0]["status"] == "pending"
    approval = url + f"/actions/{proposal['id']}/confirm"
    assert client.patch(approval, headers=bearer("bob")).status_code == 404
    assert client.patch(approval, headers=owner).status_code == 204
    assert client.patch(approval, headers=owner).status_code == 204
    assert client.get(url + "/actions", headers=owner).json()[0]["status"] == "confirmed"
    assert "Clinic appointment confirmed" in stream(client, session, "Confirm", confirmation_id=proposal["id"])[-1]["answer"]
    assert client.get(settings_url(business, wrong) + "/actions", headers=owner).status_code == 422

    rag.choose("prepare_order", items=[{"item": "pizza", "quantity": 1}])
    foreign_tool = stream(client, session, "Could you put through some food?")[-1]
    assert foreign_tool["confirmation"] is None
    assert "isn't available" in foreign_tool["answer"]
    assert len(client.get(url + "/actions", headers=owner).json()) == 1


def test_category_change_blocks_a_previously_staged_booking(client, make_business):
    business = make_business(business_type="clinic")
    rag, _, session = setup(client, business)
    owner = bearer("alice")
    config = configuration()
    clinic = settings_url(business, "clinic")
    assert client.put(clinic, json=config, headers=owner).status_code == 200
    rag.choose("prepare_clinic_appointment", name="Sam", resource="first",
               date=config["slots"][0]["date"], time="15:30")
    proposal = complete_contact(client, session, stream(client, session, "Book an appointment for Sam")[-1])
    change = client.patch(f"/api/v1/businesses/{business['id']}", json={"business_type": "restaurant"}, headers=owner)
    assert change.status_code == 200
    assert stream(client, session, "Confirm", confirmation_id=proposal["id"])[-1]["type"] == "error"
    assert client.get(clinic + "/actions", headers=owner).status_code == 409
    assert client.get(settings_url(business, "restaurant") + "/actions", headers=owner).json() == []


def test_clinic_settings_reject_parallel_bookings_for_same_provider(client, make_business):
    business = make_business(business_type="clinic")
    config = configuration()
    config["slots"][0]["capacity"] = 2
    result = client.put(settings_url(business, "clinic"), json=config, headers=bearer("alice"))
    assert result.status_code == 422


def test_weekly_hours_roll_forward_and_manual_bookings_block_the_widget(client, make_business, monkeypatch):
    now = datetime(2026, 12, 7, 8)
    monkeypatch.setattr(scheduled_bookings, "_local_now", lambda _: now)
    business = make_business(business_type="clinic")
    rag, deployment, session = setup(client, business)
    url = settings_url(business, "clinic")
    schedule_url = url + "/doctors/first/schedule"
    owner = bearer("alice")
    config = configuration()
    config["slots"] = []
    config["resources"][0]["weekly_hours"] = [{"weekday": 0, "start": "09:00", "end": "10:15"}]
    assert client.put(url, json=config, headers=owner).status_code == 200
    assert client.get(schedule_url, headers=bearer("bob")).status_code == 404
    week = client.get(schedule_url, headers=owner).json()
    assert len(week["days"]) == 7
    monday = week["days"][0]
    assert monday == {"date": "2026-12-07", "slots": [
        {"time": "09:00", "end": "09:30", "status": "available"},
        {"time": "09:30", "end": "10:00", "status": "available"},
    ]}

    rag.choose("prepare_clinic_appointment", name="Sam", resource="first", date=monday["date"], time="09:00")
    proposal = complete_contact(client, session, stream(client, session, "Book an appointment for Sam")[-1])
    change = {"date": monday["date"], "time": "09:00", "booked": True}
    assert client.patch(schedule_url, json=change, headers=owner).status_code == 204
    assert stream(client, session, "Confirm", confirmation_id=proposal["id"])[-1]["type"] == "error"
    assert client.get(schedule_url, headers=owner).json()["days"][0]["slots"][0]["status"] == "manual"
    rag.choose("check_clinic_appointment_slots")
    options = stream(client, session, "Show appointment availability")[-1]["options"]
    assert len(options) == 1 and "09:30" in options[0]["label"]
    assert client.patch(schedule_url, json={**change, "booked": False}, headers=owner).status_code == 204

    session = initialize(client, deployment["deployment_id"]).json()
    rag.choose("prepare_clinic_appointment", name="Sam", resource="first", date=monday["date"], time="09:00")
    proposal = complete_contact(client, session, stream(client, session, "Book an appointment for Sam")[-1])
    assert "Clinic appointment request sent" in stream(
        client, session, "Confirm", confirmation_id=proposal["id"],
    )[-1]["answer"]
    assert client.patch(schedule_url, json=change, headers=owner).status_code == 409
    held_slot = client.get(schedule_url, headers=owner).json()["days"][0]["slots"][0]
    assert held_slot["status"] == "pending" and held_slot["request_id"] == proposal["id"]
    rag.choose("check_clinic_appointment_slots", date=monday["date"])
    options = stream(client, session, "Show appointment availability")[-1]["options"]
    assert len(options) == 1 and "09:30" in options[0]["label"]
    assert client.patch(url + f"/actions/{proposal['id']}/confirm", headers=owner).status_code == 204
    assert client.get(schedule_url, headers=owner).json()["days"][0]["slots"][0]["status"] == "booked"

    now += timedelta(days=1)
    dates = client.get(schedule_url, headers=owner).json()["days"]
    assert dates[0]["date"] == "2026-12-08"
    assert dates[-1]["date"] == "2026-12-14"
    assert dates[-1]["slots"][0]["status"] == "available"
    assert client.patch(schedule_url, json=change, headers=owner).status_code == 409


def test_doctors_have_independent_lengths_and_deleting_frees_the_appointment(client, make_business):
    business = make_business(business_type="clinic")
    rag, deployment, session = setup(client, business)
    owner = bearer("alice")
    url = settings_url(business, "clinic")
    config = configuration()
    day = config["slots"][0]["date"]
    config["resources"].append({"id": "second", "name": "Dr. Lee", "duration_minutes": 15})
    config["slots"].append({"resource_id": "second", "date": day, "time": "15:45"})
    assert client.put(url, json=config, headers=owner).status_code == 200
    rag.choose("prepare_clinic_appointment", name="Sam", resource="first", date=day, time="15:30")
    initial = stream(client, session, "Book an appointment for Sam")[-1]
    assert initial["confirmation"] is None
    assert "contact number" in initial["answer"]
    assert "additional details" in stream(client, session, "03001234567")[-1]["answer"]
    rag.choose("prepare_clinic_appointment", notes="Please use the accessible entrance.")
    proposal = stream(client, session, "Please use the accessible entrance.")[-1]["confirmation"]
    assert "30 minutes" in proposal["summary"]
    assert "Clinic appointment request sent" in stream(
        client, session, "Confirm", confirmation_id=proposal["id"],
    )[-1]["answer"]
    receipt = client.get(url + "/actions", headers=owner).json()[0]
    assert receipt["details"]["notes"] == "Please use the accessible entrance."

    config["slots"][0]["time"] = "15:45"
    assert client.put(url, json=config, headers=owner).status_code == 200
    another = initialize(client, deployment["deployment_id"]).json()
    rag.choose("check_clinic_appointment_slots", date=day)
    available = stream(client, another, "Show appointment availability")[-1]["options"]
    assert [choice["label"].split(" · ")[0] for choice in available] == ["Dr. Lee"]
    assert client.patch(url + f"/actions/{receipt['id']}/confirm", headers=owner).status_code == 409
    assert client.delete(url + f"/actions/{receipt['id']}", headers=owner).status_code == 204
    available = stream(client, another, "Show appointment availability")[-1]["options"]
    assert {choice["label"].split(" · ")[0] for choice in available} == {"Dr. Lee", "Dr. Sam"}


def test_two_clinics_with_identical_slot_keys_have_separate_capacity(client, make_business, fake_db):
    clinics = [make_business(business_type="clinic"), make_business(business_type="clinic")]
    config = configuration()
    owner = bearer("alice")
    for clinic, visitor in zip(clinics, ("Alex", "Jordan")):
        rag, _, session = setup(client, clinic)
        url = settings_url(clinic, "clinic")
        assert client.put(url, json=config, headers=owner).status_code == 200
        rag.choose("prepare_clinic_appointment", name=visitor, resource="first",
                   date=config["slots"][0]["date"], time="15:30")
        proposal = complete_contact(client, session, stream(client, session, f"Book an appointment for {visitor}")[-1])
        assert "Clinic appointment request sent" in stream(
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
