"""Bounded audio processing and retry-safe widget voice turns."""
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from hashlib import sha256
from uuid import uuid4

from openai import APIStatusError, OpenAI, OpenAIError, RateLimitError

from app.services import quotas
from app.core import transactions
from app.core.errors import (
    ConflictError, ForbiddenError, NotFoundError, PayloadTooLargeError,
    ServiceUnavailableError, TooManyRequestsError, UnprocessableEntityError,
)
from app.services.audio_media import inspect_recording
from app.services.observability import context as telemetry

VOICE_TURNS = "website_voice_turns"


@lru_cache(maxsize=4)
def audio_client(key):
    return OpenAI(api_key=key, timeout=25, max_retries=0)


def require_voice(settings, agent):
    if not settings.voice_input_enabled or not agent.voice.input_enabled:
        raise ForbiddenError("This voice feature is disabled.", code="widget_voice_disabled")
    if not settings.openai_api_key:
        raise ServiceUnavailableError("Voice is temporarily unavailable.", code="widget_voice_unavailable")


def _provider_error(exc):
    if isinstance(exc, RateLimitError):
        return TooManyRequestsError("Voice processing is busy or has reached its quota. Try again later.")
    if isinstance(exc, APIStatusError) and exc.status_code in {400, 415, 422}:
        return UnprocessableEntityError("The recording could not be transcribed. Try a new recording.",
                                        code="widget_audio_invalid")
    return ServiceUnavailableError("Voice processing is temporarily unavailable.", code="widget_voice_unavailable")


def _turn_ref(db, session, message_id):
    key = sha256(f"{session['business_id']}:{session['conversation_id']}:{message_id}".encode()).hexdigest()
    return db.collection(VOICE_TURNS).document(key)


def transcribe(db, session, agent, settings, client, message_id, data, *, business=None):
    if not data:
        raise UnprocessableEntityError("Record a voice message before sending.", code="widget_audio_empty")
    if len(data) > settings.voice_max_bytes:
        raise PayloadTooLargeError("This recording exceeds the upload size limit.")
    ref = _turn_ref(db, session, message_id)
    digest = sha256(data).hexdigest()
    lease = uuid4().hex
    now = datetime.now(timezone.utc)

    def claim(transaction):
        record = ref.get(transaction=transaction).to_dict() or {}
        if record and record["digest"] != digest:
            raise ConflictError("This voice message ID is already in use.")
        if record.get("transcript"):
            return record
        if record.get("lease_until", now) > now:
            raise ConflictError("This recording is already being transcribed.", code="widget_voice_busy")
        transaction.set(ref, {"digest": digest, "lease": lease, "lease_until": now + timedelta(seconds=60),
                              "expires_at": session["expires_at"]})
        return None

    def settle(result):
        def write(transaction):
            record = ref.get(transaction=transaction).to_dict() or {}
            if record.get("lease") != lease:
                raise ConflictError("The recording changed. Try again.")
            if result is None:
                transaction.delete(ref)
            else:
                transaction.set(ref, {"digest": digest, "expires_at": session["expires_at"], **result})
        transactions.run_in_transaction(db, write)

    cached = transactions.run_in_transaction(db, claim)
    if cached:
        return {key: cached[key] for key in ("transcript", "duration_seconds")}
    ticket = None
    try:
        with telemetry.stage("voice_audio_validation"):
            filename, content_type, seconds = inspect_recording(data, settings.voice_max_duration_seconds)
        ticket = quotas.reserve(db, business or {}, seconds=seconds)
        language = {} if agent.voice.language == "auto" else {"language": agent.voice.language}
        with telemetry.provider_call("voice_transcription", settings.voice_transcription_model) as operation:
            operation.audio_seconds = seconds
            result = client.audio.transcriptions.create(
                model=settings.voice_transcription_model, file=(filename, data, content_type), **language,
            )
            operation.observe(result)
        transcript = (getattr(result, "text", None) or "").strip()
        if not transcript:
            raise UnprocessableEntityError("No speech was detected. Try recording again.", code="widget_no_speech")
        output = {"transcript": transcript[:4000].strip(), "duration_seconds": seconds}
    except Exception as exc:
        quotas.finish(ticket, False)
        settle(None)
        if isinstance(exc, OpenAIError):
            raise _provider_error(exc) from exc
        raise
    try:
        settle(output)
    except Exception:
        quotas.finish(ticket, False)
        raise
    quotas.finish(ticket, True)
    return output


def claim_chat(db, session, message_id, message):
    ref = _turn_ref(db, session, message_id)
    lease = uuid4().hex
    now = datetime.now(timezone.utc)

    def claim(transaction):
        record = ref.get(transaction=transaction).to_dict() or {}
        if record.get("transcript") != message:
            raise NotFoundError("Voice message not found for this chat.", code="widget_voice_not_found")
        if record.get("result"):
            return record["result"]
        if record.get("chat_until", now) > now:
            raise ConflictError("This voice message is already being processed. Try again shortly.", code="widget_voice_busy")
        transaction.update(ref, {"chat_lease": lease, "chat_until": now + timedelta(minutes=3)})
        return None

    return ref, lease, transactions.run_in_transaction(db, claim)


def persist_chat(db, ref, lease, result, persist):
    def write(transaction):
        record = ref.get(transaction=transaction).to_dict() or {}
        if record.get("chat_lease") != lease:
            raise ConflictError("This voice message changed. Try again.")
        persist(transaction)
        transaction.update(ref, {"result": result})
    transactions.run_in_transaction(db, write)


def release_chat(db, ref, lease):
    def release(transaction):
        record = ref.get(transaction=transaction).to_dict() or {}
        if record.get("chat_lease") == lease and not record.get("result"):
            transaction.update(ref, {"chat_until": datetime.now(timezone.utc)})
    transactions.run_in_transaction(db, release)
