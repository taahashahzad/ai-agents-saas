"""Runs an authorized agent chat and persists successful turns."""
from app.core.errors import ConflictError
from app.schemas.agent import AgentOut, AgentStatus
from app.schemas.conversation import AgentChatIn, AgentChatOut
from app.services import agent_service, conversation_service, widget_tools
from app.services.agent_orchestrator import run_agent
from app.services.agent_turn import generate_turn
from app.services.guards import require_active_business
from app.services.membership_service import BusinessContext
from app.services.rag_service import RagService
from app.services.observability import context as telemetry


def chat_agent(
    db,
    ctx: BusinessContext,
    agent_id: str,
    payload: AgentChatIn,
    rag: RagService,
    *,
    agent: AgentOut | None = None,
) -> AgentChatOut:
    require_active_business(ctx)
    with telemetry.stage("agent_configuration"):
        agent = agent or agent_service.get_agent(db, ctx, agent_id)
    telemetry.bind(db=db, business_id=ctx.business_id, agent_id=agent.agent_id)
    if agent.status != AgentStatus.active:
        raise ConflictError("This agent is inactive.", code="agent_inactive")

    loaded = (
        conversation_service.load_conversation(db, ctx, payload.conversation_id, agent_id)
        if payload.conversation_id
        else None
    )
    if loaded:
        telemetry.bind(conversation_id=loaded[0].id)
    history = conversation_service.history_for(loaded[0]) if loaded else []
    settings, registry = widget_tools.get_registry(db, ctx.business_id, ctx.business)
    state = None
    if registry:
        previous = loaded[1].get("preview_tool_state") if loaded else None
        call = widget_tools.resolve_follow_up(settings, registry, previous, payload.message)
        sources = []
        if not call:
            turn = generate_turn(rag, ctx, agent, payload.message, history, registry, previous)
            try:
                while True:
                    next(turn)
            except StopIteration as complete:
                answer, sources, call = complete.value
        if call:
            answer, state = widget_tools.preview_tool(db, ctx, previous, settings, registry, *call)
    else:
        response = run_agent(db, ctx, agent_id, payload.message, history, rag, agent=agent)
        answer, sources = response.answer, response.sources
    with telemetry.stage("conversation_persistence"):
        result = conversation_service.persist_chat(
            db, ctx, agent_id, payload.message, answer, sources, payload.conversation_id,
            loaded_conversation=loaded, preview_state=state,
        )
    telemetry.bind(conversation_id=result.conversation_id)
    return result
