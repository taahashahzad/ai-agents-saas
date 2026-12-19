"""Website turn streaming over the existing RAG pipeline and scoped tool registry."""
import json
import logging
from time import perf_counter

from app.core.errors import AppError, ConflictError, ServiceUnavailableError
from app.schemas.public_widget import PublicWidgetSource
from app.services import booking_changes, agent_intelligence, conversation_service, public_widget_service, widget_tools, widget_voice
from app.services.agent_turn import direct_turn, generate_turn
from app.services.rag_service import RagServiceError
from app.services.observability import context as telemetry

logger = logging.getLogger(__name__)


def _event(kind, **data):
    return json.dumps({"type": kind, **data}, ensure_ascii=False) + "\n"


def stream_turn(db, payload, ctx, session, agent, rag_factory, started, *, authorize=None, render_history=None):
    voice_ref = lease = None
    saved = False
    try:
        with telemetry.stage("conversation_configuration"):
            loaded = conversation_service.load_conversation(db, ctx, session["conversation_id"], agent.agent_id)
        ref, conversation = loaded
        channel = session.get("channel", "website")
        binding_field = "whatsapp_instance" if channel == "whatsapp" else "deployment_id"
        if conversation.get("status") != "active" or (
            conversation.get("channel"), conversation.get(binding_field)
        ) != (channel, session["deployment_id"]):
            raise ConflictError("This conversation is no longer active.")
        if payload.voice_message_id:
            voice_ref, lease, replay = widget_voice.claim_chat(
                db, session, payload.voice_message_id, payload.message,
            )
            if replay:
                saved = True
                yield _event("done", **replay)
                return
        sources, confirmation, options = [], None, []
        candidate = memory_update = None
        language = agent_intelligence.action_language(payload.message, conversation.get("reply_language"))
        state = conversation.get("tool_state")
        proposal = (state or {}).get("proposal")
        confirmation_id = payload.confirmation_id
        reply = " ".join(payload.message.casefold().strip().rstrip(".!؟۔").split())
        if proposal and not (payload.voice_message_id or payload.choice_id or confirmation_id) and reply in {
            "جی ہاں", "yes", "confirm", "yes confirm", "yes, confirm", "ji haan", "haan confirm", "ہاں", "تصدیق کریں",
        }:
            confirmation_id = proposal["id"]
        if (proposal and state.get("tool") == "prepare_order" and not payload.voice_message_id and
                not payload.choice_id and not confirmation_id and reply in {"place the order", "confirm my order", "order confirm kar do"}):
            confirmation_id = proposal["id"]
        if confirmation_id and payload.voice_message_id:
            raise ConflictError("Use the confirmation button to submit this request.")
        if proposal and payload.voice_message_id and reply in {
            "yes", "confirm", "yes confirm", "yes, confirm", "place the order", "confirm my order", "ji haan",
            "haan confirm", "ہاں", "تصدیق کریں", "جی ہاں", "order confirm kar do",
        }:
            answer = "Please use the confirmation button to submit this request."
            confirmation = {"id": proposal["id"], "summary": proposal["summary"]}
        elif confirmation_id:
            answer = widget_tools.confirm(
                db, ctx, ref, session, confirmation_id, payload.message,
                authorize or (lambda transaction: public_widget_service.authorize_deployment(db, session, transaction)),
            )
        elif not payload.choice_id and (change := booking_changes.prepare(db, ctx, ref, session, conversation, reply, agent)):
            answer, confirmation = change
        else:
            memory = agent_intelligence.load_memory(agent, conversation)
            direct = None if payload.choice_id else direct_turn(
                agent, payload.message, memory, state, ctx.business.get("business_type"),
            )
            if proposal and not payload.choice_id and reply in {"no", "no thanks", "nahi", "nhi", "نہیں"}:
                widget_tools.discard_proposal(db, ref, state)
                answer = widget_tools.localize_action("What would you like to change?", language)
            elif direct:
                answer, memory_update = direct.answer, direct.memory
                language = direct.reply_language or language
                if direct.clear_draft:
                    widget_tools.clear_draft(db, ref, state)
                else:
                    widget_tools.discard_proposal(db, ref, state)
            else:
                settings, registry = widget_tools.get_registry(db, ctx.business_id, ctx.business, agent=agent)
                call = widget_tools.resolve_follow_up(settings, registry, state, payload.message, payload.choice_id, conversation.get("order_candidate"))
                state = widget_tools.discard_proposal(db, ref, state)
                answer, calls = "", [call] if call else []
                if call:
                    telemetry.intelligence("intent", intents=[registry[call[0]].intent], strategy="follow_up")
                else:
                    rag = rag_factory()
                    if rag is None:
                        raise ServiceUnavailableError("The website chatbot is temporarily unavailable.",
                                                      code="widget_runtime_unavailable")
                    history = conversation_service.history_for(ref)
                    turn = generate_turn(rag, ctx, agent, payload.message, history, registry, state, memory,
                                         catalog=widget_tools.planning_catalog(settings, registry))
                    try:
                        while True:
                            yield _event("delta", text=next(turn))
                    except StopIteration as complete:
                        outcome = complete.value
                    finally:
                        turn.close()
                    answer, sources, calls = outcome.answer, outcome.sources, outcome.calls
                    candidate = outcome.candidate
                    memory_update = outcome.memory_update
                    language = outcome.reply_language or language
                    if outcome.status_kind:
                        reference = outcome.status_reference or conversation.get(f"last_{outcome.status_kind}_reference")
                        status = widget_tools.request_status(db, ctx, session, reference, outcome.status_kind)
                        answer = "\n\n".join(filter(None, (answer, widget_tools.localize_action(status, language))))
                    if outcome.clear_draft:
                        widget_tools.clear_draft(db, ref, state)
                if calls:
                    reply, confirmation, options = widget_tools.run_plan(db, ctx, ref, state, settings, registry, calls, language, agent.intelligence.human_contact)
                    answer = "\n\n".join(filter(None, (answer, reply)))

        result = {
            "answer": answer, "confirmation": confirmation, "options": options,
            "sources": [
                PublicWidgetSource(title=source.title, document_name=source.document_name,
                                   excerpt=source.excerpt).model_dump()
                for source in sources
            ],
        }
        if not confirmation_id:
            history_answer = render_history(result) if render_history else answer
            def persist(transaction=None):
                return conversation_service.persist_chat(
                    db, ctx, agent.agent_id, payload.message, history_answer, sources, session["conversation_id"],
                    loaded_conversation=loaded, transaction=transaction,
                    conversation_memory=memory_update, order_candidate=candidate,
                    reply_language=language,
                )
            with telemetry.stage("conversation_persistence"):
                if voice_ref:
                    widget_voice.persist_chat(db, voice_ref, lease, result, persist)
                else:
                    persist()
        saved = True
        telemetry.intelligence("turn_completed", pending_confirmation=bool(confirmation))
        yield _event("done", **result)
    except AppError as exc:
        telemetry.fail(telemetry.category(exc), "widget_stream")
        yield _event("error", code=exc.code, message=exc.message)
    except RagServiceError:
        telemetry.fail("agent_runtime", "widget_stream")
        yield _event("error", code="widget_runtime_unavailable",
                     message="The website chatbot is temporarily unavailable.")
    except Exception as exc:
        telemetry.fail(telemetry.category(exc), "widget_stream")
        logger.error("widget_turn_failed error_type=%s", type(exc).__name__)
        yield _event("error", code="internal_error", message="Your message could not be processed. Try again.")
    finally:
        if voice_ref and not saved:
            try:
                widget_voice.release_chat(db, voice_ref, lease)
            except Exception as exc:
                logger.warning("widget_voice_release_failed error_type=%s", type(exc).__name__)
        logger.info("widget_turn total_ms=%.1f", (perf_counter() - started) * 1000)
