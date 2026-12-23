"""Runs an authorized agent chat and persists successful turns."""
from app.services import quotas
from app.core.errors import ConflictError
from app.core import transactions
from app.schemas.agent import AgentOut, AgentStatus
from app.schemas.conversation import AgentChatIn, AgentChatOut
from app.services import conversation_engine as engine
from app.services import agent_intelligence, agent_service, conversation_service, widget_tools
from app.services.agent_orchestrator import run_agent
from app.services.agent_turn import complete_turn, direct_turn, knowledge_turn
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
    ticket = quotas.reserve(db, ctx.business)
    try:
        result = _chat(db, ctx, agent_id, payload, rag, agent)
    except BaseException:
        quotas.finish(ticket, False)
        raise
    quotas.finish(ticket, True)
    return result


def _chat(db, ctx, agent_id, payload, rag, agent):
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
    record = loaded[1] if loaded else {}
    if record.get("channel") == "whatsapp":
        raise ConflictError("WhatsApp conversations accept replies through the connected number.")
    previous = record.get("preview_tool_state")
    memory = agent_intelligence.load_memory(agent, record)
    language = agent_intelligence.action_language(payload.message, record.get("reply_language"))
    knowledge_only = ctx.business.get("business_type") == "other"
    candidate = state = memory_update = None
    sources = []
    if knowledge_only:
        history = conversation_service.history_for(loaded[0]) if loaded else []
        result = knowledge_turn(rag, ctx, agent, payload.message, history, memory)
        answer, sources = result.answer, result.sources
    else:
        direct = direct_turn(agent, payload.message, memory, previous, ctx.business.get("business_type"))
        if direct:
            answer, memory_update = direct.answer, direct.memory
            language = direct.reply_language or language
            if direct.clear_draft:
                state = {}
        else:
            history = conversation_service.history_for(loaded[0]) if loaded else []
            settings, registry = widget_tools.get_registry(db, ctx.business_id, ctx.business, agent=agent)
        if not direct and registry:
            context = engine.ReplyContext(agent, payload.message, memory, language, "preview")
            outcome = complete_turn(engine.interpret(context, lambda: rag, ctx, settings, registry, previous,
                                                     lambda: history, candidate=record.get("preview_order_candidate")))
            answer, sources, calls = outcome.answer, outcome.sources, outcome.calls
            candidate, memory_update = outcome.candidate, outcome.memory_update
            language = context.language
            if outcome.status_kind:
                answer = "\n\n".join(filter(None, (answer, "Check the reference in the original website chat.")))
            if outcome.clear_draft:
                state = {}
            if calls:
                reply, state = widget_tools.preview_plan(db, ctx, previous, settings, registry, calls, context)
                answer = "\n\n".join(filter(None, (answer, widget_tools.localize_action(reply, language))))
        elif not direct:
            response, memory_update = run_agent(db, ctx, agent_id, payload.message, history, rag, agent=agent, memory=memory)
            answer, sources = response.answer, response.sources
    with telemetry.stage("conversation_persistence"):
        def save_preview(transaction=None):
            if transaction is not None:
                current = loaded[0].get(transaction=transaction).to_dict() or {}
                if current.get("status") != "active" or current.get("preview_tool_state") != previous:
                    raise ConflictError("Another message updated this preview. Please try again.")
            return conversation_service.persist_chat(
                db, ctx, agent_id, payload.message, answer, sources, payload.conversation_id,
                loaded_conversation=loaded, preview_state=state, transaction=transaction,
                conversation_memory=memory_update, order_candidate=candidate,
                reply_language=language, preview=True,
            )
        result = transactions.run_in_transaction(db, save_preview) if loaded and state is not None else save_preview()
    telemetry.bind(conversation_id=result.conversation_id)
    telemetry.intelligence("turn_completed", pending_confirmation=False)
    return result
