"""Short-lived visitor sessions and rate-limited public website chat."""
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import logging
import secrets
from time import perf_counter
from urllib.parse import urlsplit

from google.cloud.firestore import Client

from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ServiceUnavailableError, TooManyRequestsError
from app.core import transactions
from app.core.security import AuthenticatedUser
from app.schemas.agent import AgentOut, AgentStatus, AgentVoice
from app.schemas.business import BusinessRole, BusinessStatus
from app.schemas.conversation import AgentChatIn
from app.schemas.public_widget import (
    PublicWidgetChatIn,
    PublicWidgetChatOut,
    PublicWidgetConfig,
    PublicWidgetSessionOut,
    PublicWidgetSource,
)
from app.schemas.website_deployment import DeploymentStatus, WidgetBranding
from app.services import agent_runtime, website_deployment_service
from app.services.membership_service import BusinessContext
from app.services.observability import context as telemetry
from app.services.rag_service import RagService

SESSION_COLLECTION = "website_chat_sessions"
RATE_LIMIT_COLLECTION = "website_widget_rate_limits"
SESSION_TTL_SECONDS = 30 * 60
RATE_WINDOW_SECONDS = 60
logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def normalize_origin(origin: str) -> tuple[str, str]:
    try:
        parsed = urlsplit(origin)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError
        host = parsed.hostname.encode("idna").decode("ascii").lower().rstrip(".")
        port = parsed.port
        if host != "localhost" and (parsed.scheme != "https" or port not in {None, 443}):
            raise ValueError
        normalized = f"{parsed.scheme}://{host}"
        default_port = 443 if parsed.scheme == "https" else 80
        if port is not None and port != default_port:
            normalized += f":{port}"
        return normalized, host
    except (UnicodeError, ValueError):
        raise ForbiddenError("This website is not allowed to use the chatbot.", code="widget_origin_denied")


def _check_domain(origin: str, allowed_domains: list[str]) -> str:
    normalized, host = normalize_origin(origin)
    if host not in allowed_domains:
        raise ForbiddenError("This website is not allowed to use the chatbot.", code="widget_origin_denied")
    return normalized


def _rate_limit(
    db: Client, secret: str | None, *limits: tuple[str, str, int],
) -> None:
    if not secret or len(secret) < 32:
        raise ServiceUnavailableError(
            "Website chat is not configured.",
            code="widget_not_configured",
        )
    now = _now()
    window_start = int(now.timestamp()) // RATE_WINDOW_SECONDS * RATE_WINDOW_SECONDS
    collection = db.collection(RATE_LIMIT_COLLECTION)
    refs = {}
    for scope, key, limit in limits:
        hashed_id = hmac.new(secret.encode(), f"{scope}:{key}:{window_start}".encode(),
                             hashlib.sha256).hexdigest()
        ref = collection.document(hashed_id)
        refs[ref.path] = (ref, limit)
    expires_at = datetime.fromtimestamp(window_start + RATE_WINDOW_SECONDS * 2, tz=timezone.utc)

    def update_counter(transaction):
        snapshots = {snap.reference.path: snap.to_dict() or {} for snap in
                     db.get_all([ref for ref, _ in refs.values()], transaction=transaction)}
        for path, (ref, limit) in refs.items():
            count = int(snapshots.get(path, {}).get("count", 0))
            if count >= limit:
                return False
            transaction.set(ref, {"count": count + 1, "expires_at": expires_at})
        return True

    if not transactions.run_in_transaction(db, update_counter):
        raise TooManyRequestsError()


def _resolve_active_deployment(db: Client, deployment_id: str, transaction=None) -> dict:
    resolved = website_deployment_service.public_deployment(db, deployment_id, transaction)
    deployment = resolved["deployment"]
    agent = resolved["agent"]
    if deployment.get("status") != DeploymentStatus.active.value:
        raise NotFoundError("Website chatbot is unavailable.", code="deployment_not_found")
    if agent.get("status") != AgentStatus.active.value:
        raise ConflictError("This website chatbot is temporarily unavailable.", code="agent_inactive")
    if resolved["business"].get("status") == BusinessStatus.archived.value:
        raise ConflictError("This website chatbot is temporarily unavailable.", code="business_archived")
    return resolved


def initialize_session(
    db: Client, deployment_id: str, payload, client_ip: str, rate_limit_secret: str | None, settings=None
) -> PublicWidgetSessionOut:
    started = perf_counter()
    ip_hash = hmac.new(
        (rate_limit_secret or "").encode(), client_ip.encode(), hashlib.sha256
    ).hexdigest()
    _rate_limit(db, rate_limit_secret, ("widget-init-requests", ip_hash, 120),
                (f"init:{deployment_id}", ip_hash, 20))
    config_started = perf_counter()
    resolved = _resolve_active_deployment(db, deployment_id)
    deployment = resolved["deployment"]
    normalized_origin = _check_domain(payload.site_origin, deployment["allowed_domains"])
    config_ms = (perf_counter() - config_started) * 1000

    now = _now()
    expires_at = now + timedelta(seconds=SESSION_TTL_SECONDS)
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode()).hexdigest()

    conversation_ref = (
        db.collection("businesses")
        .document(resolved["business_id"])
        .collection("conversations")
        .document()
    )
    batch = db.batch()
    batch.create(conversation_ref, {
        "conversation_id": conversation_ref.id,
        "business_id": resolved["business_id"],
        "agent_id": deployment["agent_id"],
        "status": "active",
        "channel": "website",
        "deployment_id": deployment_id,
        "created_at": now,
        "updated_at": now,
        "last_message_preview": "",
    })
    batch.create(db.collection(SESSION_COLLECTION).document(token_hash), {
        "deployment_id": deployment_id,
        "business_id": resolved["business_id"],
        "agent_id": deployment["agent_id"],
        "conversation_id": conversation_ref.id,
        "site_origin": normalized_origin,
        "created_at": now,
        "expires_at": expires_at,
    })
    batch.commit()
    telemetry.bind(db=db, business_id=resolved["business_id"], agent_id=deployment["agent_id"],
                   conversation_id=conversation_ref.id, deployment_id=deployment_id)
    logger.info("widget_init config_ms=%.1f total_ms=%.1f", config_ms, (perf_counter() - started) * 1000)

    voice = AgentVoice.model_validate(resolved["agent"].get("voice") or {})
    return PublicWidgetSessionOut(
        session_token=token,
        expires_in_seconds=SESSION_TTL_SECONDS,
        config=PublicWidgetConfig(
            deployment_id=deployment_id,
            title=deployment["widget_title"],
            welcome_message=deployment["welcome_message"],
            primary_color=deployment["primary_color"],
            position=deployment["widget_position"],
            language=deployment["language"],
            business_name=resolved["business"].get("name", ""),
            voice_input_enabled=bool(settings and settings.openai_api_key and settings.voice_input_enabled and voice.input_enabled),
            voice_max_duration_seconds=settings.voice_max_duration_seconds if settings else 60,
            voice_max_bytes=settings.voice_max_bytes if settings else 5 * 1024 * 1024,
            **WidgetBranding.model_validate(deployment).model_dump(),
        ),
    )


def validate_session(
    db: Client,
    payload: PublicWidgetChatIn,
    client_ip: str,
    rate_limit_secret: str | None,
    *, operation: str = "chat",
) -> tuple[BusinessContext, dict, AgentOut]:
    ip_hash = hmac.new(
        (rate_limit_secret or "").encode(), client_ip.encode(), hashlib.sha256
    ).hexdigest()
    voice = operation != "chat"
    _rate_limit(db, rate_limit_secret, (f"widget-{operation}-requests", ip_hash, 30 if voice else 120))
    token_hash = hashlib.sha256(payload.session_token.encode()).hexdigest()
    session_ref = db.collection(SESSION_COLLECTION).document(token_hash)
    snapshot = session_ref.get()
    session = snapshot.to_dict() if snapshot.exists else None
    now = _now()
    if not session or session.get("expires_at") <= now:
        raise NotFoundError("Chat session expired. Please start a new chat.", code="widget_session_expired")

    normalized_origin, _ = normalize_origin(payload.site_origin)
    if normalized_origin != session.get("site_origin"):
        raise ForbiddenError("This chat session is not valid for this website.", code="widget_origin_denied")

    with telemetry.stage("business_agent_configuration", "widget_session"):
        resolved = authorize_deployment(db, session)
    telemetry.bind(db=db, business_id=resolved["business_id"], agent_id=session["agent_id"],
                   conversation_id=session["conversation_id"], deployment_id=session["deployment_id"])

    _rate_limit(db, rate_limit_secret, (f"session:{token_hash}", operation if voice else "messages", 8 if voice else 20),
                (f"{operation}-by-ip" if voice else "messages-by-ip", ip_hash, 20 if voice else 60))

    ctx = BusinessContext(
        user=AuthenticatedUser(uid=f"website-{token_hash[:24]}", email=None),
        business_id=resolved["business_id"],
        business=resolved["business"],
        role=BusinessRole.member,
    )
    return ctx, session, AgentOut.model_validate(resolved["agent"])


def authorize_deployment(db, session, transaction=None):
    if session["expires_at"] <= _now():
        raise NotFoundError("Chat session expired. Please start a new chat.", code="widget_session_expired")
    resolved = _resolve_active_deployment(db, session["deployment_id"], transaction)
    if (
        resolved["business_id"] != session.get("business_id")
        or resolved["deployment"]["agent_id"] != session.get("agent_id")
    ):
        raise NotFoundError("Chat session expired. Please start a new chat.", code="widget_session_expired")
    _check_domain(session["site_origin"], resolved["deployment"]["allowed_domains"])
    return resolved


def send_message(
    db: Client,
    payload: PublicWidgetChatIn,
    ctx: BusinessContext,
    session: dict,
    rag: RagService | None,
    agent: AgentOut,
) -> PublicWidgetChatOut:
    if rag is None:
        raise ServiceUnavailableError(
            "The website chatbot is temporarily unavailable.",
            code="widget_runtime_unavailable",
        )

    result = agent_runtime.chat_agent(
        db,
        ctx,
        session["agent_id"],
        AgentChatIn(message=payload.message, conversation_id=session["conversation_id"]),
        rag,
        agent=agent,
    )
    return PublicWidgetChatOut(
        answer=result.assistant_message.content,
        sources=[
            PublicWidgetSource(
                title=source.title,
                document_name=source.document_name,
                excerpt=source.excerpt,
            )
            for source in result.assistant_message.sources
        ],
    )
