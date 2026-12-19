"""Widget voice authorization, media validation, and shared chat regressions."""
from dataclasses import replace
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4
import wave

from fastapi.testclient import TestClient
import pytest

from app.api.routes.public_widget import get_widget_audio_factory
from app.main import create_app
from app.services.observability.retention import EXPIRING_COLLECTIONS
from tests.conftest import add_member, bearer
from tests.test_website_deployments import initialize
from tests.test_widget_stream import setup, settings_for, stream


VOICE = "/api/v1/public/widget/voice"
ORIGIN = "https://www.example.com"


def wav_audio(seconds=0.5):
    data = BytesIO()
    with wave.open(data, "wb") as audio:
        audio.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        audio.writeframes(b"\x01\x00" * int(8000 * seconds))
    return data.getvalue()


class AudioProvider:
    def __init__(self):
        self.transcripts = []
        self.text = "When do you close?"
        self.audio = SimpleNamespace(transcriptions=SimpleNamespace(create=self.transcribe))

    def transcribe(self, **kwargs):
        self.transcripts.append(kwargs)
        return SimpleNamespace(text=self.text, usage=SimpleNamespace(input_tokens=10, output_tokens=5, total_tokens=15))



@pytest.fixture
def voice_client(client):
    settings = replace(client.app.state.settings, openai_api_key="test-key",
                       voice_input_enabled=True,
                       voice_max_duration_seconds=1, voice_max_bytes=100_000)
    app = create_app(settings)
    app.dependency_overrides.update(client.app.dependency_overrides)
    provider = AudioProvider()
    app.dependency_overrides[get_widget_audio_factory] = lambda: lambda: provider
    with TestClient(app) as test_client:
        yield test_client, provider


def enable_voice(client, business, deployment, **overrides):
    path = f"/api/v1/businesses/{business['id']}/agents/{deployment['agent_id']}"
    response = client.patch(path, headers=bearer("alice"), json={
        "voice": {"input_enabled": True, "language": "ur", **overrides},
    })
    assert response.status_code == 200, response.text
    return initialize(client, deployment["deployment_id"]).json()


def upload(client, session, data, message_id=None, origin=ORIGIN):
    return client.post(VOICE + "/transcribe", data={
        "session_token": session["session_token"], "site_origin": origin, "voice_message_id": message_id or uuid4().hex,
    }, files={"audio": ("voice.wav", data, "audio/wav")})


def test_voice_shares_text_history_and_retries_once(voice_client, make_business, fake_db):
    client, provider = voice_client
    business = make_business()
    rag, deployment, _ = setup(client, business)
    session = enable_voice(client, business, deployment)
    assert session["config"]["voice_input_enabled"]
    rag.answer("I can help.")
    stream(client, session, "Hello")
    voice_id = uuid4().hex
    recorded = wav_audio()
    first = upload(client, session, recorded, voice_id)
    assert first.status_code == 200
    assert first.json() == {"transcript": provider.text, "duration_seconds": 0.5}
    assert upload(client, session, recorded, voice_id).json() == first.json()
    assert len(provider.transcripts) == 1
    assert provider.transcripts[0]["language"] == "ur"

    rag.answer("Open until **5 PM**.")
    reply = stream(client, session, provider.text, voice_message_id=voice_id)[-1]
    assert reply["type"] == "done"
    assert reply["sources"]
    generation_count = len(rag.requests)
    assert stream(client, session, provider.text, voice_message_id=voice_id)[-1] == reply
    assert len(rag.requests) == generation_count
    assert any(message["content"] == "Hello" for message in rag.requests[-1]["messages"])
    documents = [doc for name, doc in fake_db.docs.items() if "/messages/" in name]
    assert sum(doc["content"] == provider.text for doc in documents) == 1
    assert any(doc["content"] == "Open until **5 PM**." for doc in documents)
    other_business = make_business()
    _, other_deployment, _ = setup(client, other_business)
    cross_tenant = enable_voice(client, other_business, other_deployment)
    denied = stream(client, cross_tenant, provider.text, voice_message_id=voice_id)[-1]
    assert denied["code"] == "widget_voice_not_found"
    assert client.post(VOICE + "/speech", json={}).status_code == 404
    assert "website_voice_turns" in EXPIRING_COLLECTIONS


def test_spoken_yes_requires_button(voice_client, make_business, fake_db):
    from tests.test_widget_stream import complete_contact
    client, provider = voice_client
    business = make_business()
    rag, deployment, _ = setup(client, business)
    session = enable_voice(client, business, deployment)
    settings_for(client, business, orders_enabled=True, menu=[{"id": "tea", "name": "Tea", "price_minor": 200}])
    rag.choose("prepare_order", items=[{"item": "tea", "quantity": 1}])
    proposal = complete_contact(client, session, stream(client, session, "Order one tea")[-1])
    provider.text = "yes"
    voice_id = uuid4().hex
    assert upload(client, session, wav_audio(), voice_id).status_code == 200
    result = stream(client, session, "yes", voice_message_id=voice_id)[-1]
    assert result["confirmation"]["id"] == proposal["id"]
    assert not any("/website_actions/" in path for path in fake_db.docs)
    assert "Pickup order placed" in stream(client, session, "Confirm", confirmation_id=proposal["id"])[-1]["answer"]


def test_voice_validation_and_rate_limits(voice_client, make_business):
    client, provider = voice_client
    _, deployment, disabled = setup(client, make_business())
    assert upload(client, disabled, wav_audio()).status_code == 403
    session = enable_voice(client, {"id": deployment["business_id"]}, deployment)
    assert upload(client, session, b"MZ executable").status_code == 415
    invalid = upload(client, session, b"RIFF\x00\x00\x00\x00WAVE")
    assert invalid.status_code == 422
    assert upload(client, session, wav_audio(2)).status_code == 413
    assert upload(client, session, b"x" * 120_000).status_code == 413
    assert upload(client, session, wav_audio(), origin="https://attacker.example").status_code == 403
    assert not provider.transcripts
    for _ in range(5):
        assert upload(client, session, wav_audio()).status_code == 200
    assert upload(client, session, wav_audio()).status_code == 429


def test_voice_uses_live_tools_and_respects_agent_permissions(voice_client, make_business, fake_db):
    client, provider = voice_client
    business = make_business()
    rag, deployment, _ = setup(client, business)
    session = enable_voice(client, business, deployment)
    settings_for(client, business, orders_enabled=True, menu=[{"id": "soup", "name": "Soup", "price_minor": 500}])
    provider.text = "Show the menu"
    voice_id = uuid4().hex
    assert upload(client, session, wav_audio(), voice_id).status_code == 200
    rag.choose("check_menu")
    reply = stream(client, session, provider.text, voice_message_id=voice_id)[-1]
    assert "Soup" in reply["answer"] and reply["options"] == []
    assert not reply["confirmation"]
    assert not any("/website_actions/" in path for path in fake_db.docs)
    agent_url = f"/api/v1/businesses/{business['id']}/agents/{deployment['agent_id']}"
    add_member(fake_db, business["id"], "bob")
    assert client.patch(agent_url, headers=bearer("bob"), json={"voice": {"input_enabled": False}}).status_code == 403
    fake_db.docs[f"businesses/{business['id']}"]["status"] = "archived"
    assert client.patch(agent_url, headers=bearer("alice"), json={"voice": {"input_enabled": False}}).status_code == 409
