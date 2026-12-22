"""Business-scoped AI agent configuration stored in Firestore."""
from datetime import datetime, timezone
from uuid import uuid4

from google.cloud.firestore import Client

from app.services import quotas
from app.core.errors import NotFoundError, UnprocessableEntityError
from app.core.config import Settings
from app.schemas.agent import (
    AgentCreate,
    AgentKnowledgeScope,
    AgentKnowledgeSource,
    AgentIntelligence,
    AgentOut,
    AgentStatus,
    AgentUpdate,
    AgentVoice,
)
from app.services.guards import require_active_business
from app.services.membership_service import BUSINESS_ID_RE, BusinessContext

BUSINESSES = "businesses"
AGENTS = "agents"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _collection(db: Client, business_id: str):
    return db.collection(BUSINESSES).document(business_id).collection(AGENTS)


def _validate_model(model: str, settings: Settings) -> str:
    if model == "default":
        return settings.openai_chat_model
    if model != settings.openai_chat_model:
        raise UnprocessableEntityError(
            "The requested model is not enabled by the backend.",
            code="unsupported_agent_model",
        )
    return model


def _validate_knowledge_sources(
    db: Client,
    ctx: BusinessContext,
    sources: list[AgentKnowledgeSource | dict],
) -> None:
    for source_value in sources:
        source = AgentKnowledgeSource.model_validate(source_value)
        if not BUSINESS_ID_RE.fullmatch(source.source_id):
            raise UnprocessableEntityError(
                "One or more selected knowledge sources are unavailable for this business.",
                code="invalid_agent_knowledge_source",
            )
        collection = "documents" if source.source_type == "document" else "knowledge_entries"
        data = (
            db.collection(BUSINESSES)
            .document(ctx.business_id)
            .collection(collection)
            .document(source.source_id)
            .get()
            .to_dict()
        )
        if (
            not data
            or data.get("business_id") != ctx.business_id
            or (source.source_type == "document" and data.get("is_deleted"))
        ):
            raise UnprocessableEntityError(
                "One or more selected knowledge sources are unavailable for this business.",
                code="invalid_agent_knowledge_source",
            )


def load_agent(db: Client, ctx: BusinessContext, agent_id: str):
    if not BUSINESS_ID_RE.fullmatch(agent_id):
        raise NotFoundError("Agent not found.", code="agent_not_found")
    ref = _collection(db, ctx.business_id).document(agent_id)
    snap = ref.get()
    data = snap.to_dict() if snap.exists else None
    if not data or data.get("business_id") != ctx.business_id:
        raise NotFoundError("Agent not found.", code="agent_not_found")
    return ref, data


def get_agent(db: Client, ctx: BusinessContext, agent_id: str) -> AgentOut:
    _, data = load_agent(db, ctx, agent_id)
    return AgentOut.model_validate(data)


def list_agents(db: Client, ctx: BusinessContext) -> list[AgentOut]:
    agents = []
    for snap in _collection(db, ctx.business_id).stream():
        data = snap.to_dict() or {}
        if data.get("business_id") == ctx.business_id:
            agents.append(AgentOut.model_validate(data))
    agents.sort(key=lambda agent: agent.created_at, reverse=True)
    return agents


def create_agent(db: Client, ctx: BusinessContext, settings: Settings, payload: AgentCreate) -> AgentOut:
    require_active_business(ctx)
    if payload.knowledge_scope == AgentKnowledgeScope.selected:
        _validate_knowledge_sources(db, ctx, payload.knowledge_sources)
    now = _now()
    ref = _collection(db, ctx.business_id).document()
    agent = {
        **payload.model_dump(exclude={"model", "knowledge_scope", "knowledge_sources"}),
        "model": _validate_model(payload.model, settings),
        "knowledge_scope": payload.knowledge_scope.value,
        "knowledge_sources": [source.model_dump() for source in payload.knowledge_sources],
        "agent_id": ref.id,
        "business_id": ctx.business_id,
        "status": AgentStatus.active.value,
        "created_by": ctx.user.uid,
        "created_at": now,
        "updated_at": now,
    }
    quotas.create(db, ctx, "agents", ref, agent)
    return AgentOut.model_validate(agent)


def update_agent(db: Client, ctx: BusinessContext, settings: Settings,
                 agent_id: str, payload: AgentUpdate) -> AgentOut:
    require_active_business(ctx)
    ref, data = load_agent(db, ctx, agent_id)
    changes = payload.model_dump(exclude_unset=True)
    if "voice" in changes:
        current_voice = AgentVoice.model_validate(data.get("voice") or {})
        changes["voice"] = {**current_voice.model_dump(), **changes["voice"]}
    if "intelligence" in changes:
        existing = AgentIntelligence.model_validate(data.get("intelligence") or {})
        updated = {**existing.model_dump(), **changes["intelligence"]}
        if updated["memory_enabled"] != existing.memory_enabled:
            changes["memory_revision"] = uuid4().hex
        changes["intelligence"] = updated
    effective_scope = changes.get("knowledge_scope", data.get("knowledge_scope", AgentKnowledgeScope.all))
    effective_sources = changes.get(
        "knowledge_sources",
        data.get("knowledge_sources", []),
    )
    if "knowledge_scope" in changes or "knowledge_sources" in changes:
        if effective_scope == AgentKnowledgeScope.selected:
            if not effective_sources:
                raise UnprocessableEntityError(
                    "Select at least one knowledge source before limiting this agent.",
                    code="agent_knowledge_sources_required",
                )
            _validate_knowledge_sources(db, ctx, effective_sources)
        elif "knowledge_sources" in changes:
            _validate_knowledge_sources(db, ctx, effective_sources)
    if "knowledge_scope" in changes:
        changes["knowledge_scope"] = changes["knowledge_scope"].value
    if "knowledge_sources" in changes:
        changes["knowledge_sources"] = [
            AgentKnowledgeSource.model_validate(source).model_dump()
            for source in changes["knowledge_sources"]
        ]
    if "model" in changes:
        changes["model"] = _validate_model(changes["model"], settings)
    changes["updated_at"] = _now()
    ref.update(changes)
    return AgentOut.model_validate({**data, **changes})


def set_agent_status(db: Client, ctx: BusinessContext,
                     agent_id: str, status: AgentStatus) -> AgentOut:
    require_active_business(ctx)
    ref, data = load_agent(db, ctx, agent_id)
    changes = {"status": status.value, "updated_at": _now()}
    ref.update(changes)
    return AgentOut.model_validate({**data, **changes})


def delete_agent(db: Client, ctx: BusinessContext, agent_id: str) -> None:
    require_active_business(ctx)
    ref, _ = load_agent(db, ctx, agent_id)
    from app.services import conversation_service, website_deployment_service

    conversation_service.delete_agent_conversations(db, ctx.business_id, agent_id)
    website_deployment_service.delete_agent_deployments(db, ctx.business_id, agent_id)
    ref.delete()
