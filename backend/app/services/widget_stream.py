"""Website turn streaming over the existing RAG pipeline and scoped tool registry."""
import json
import logging
from time import perf_counter

from app.core.errors import AppError, ConflictError, ServiceUnavailableError
from app.schemas.public_widget import PublicWidgetSource
from app.services import conversation_service, public_widget_service, widget_tools
from app.services.agent_turn import generate_turn
from app.services.rag_service import RagServiceError
from app.services.observability import context as telemetry

logger = logging.getLogger(__name__)


def _event(kind, **data):
    return json.dumps({"type": kind, **data}, ensure_ascii=False) + "\n"


def stream_turn(db, payload, ctx, session, agent, rag_factory, started):
    try:
        with telemetry.stage("conversation_configuration"):
            loaded = conversation_service.load_conversation(db, ctx, session["conversation_id"], agent.agent_id)
        ref, conversation = loaded
        if conversation.get("status") != "active" or (
            conversation.get("channel"), conversation.get("deployment_id")
        ) != ("website", session["deployment_id"]):
            raise ConflictError("This conversation is no longer active.")
        sources, confirmation, options = [], None, []
        if payload.confirmation_id:
            answer = widget_tools.confirm(
                db, ctx, ref, session, payload.confirmation_id, payload.message,
                lambda transaction: public_widget_service.authorize_deployment(db, session, transaction)["business"],
            )
        else:
            state = conversation.get("tool_state")
            settings, registry = widget_tools.get_registry(db, ctx.business_id, ctx.business)
            call = widget_tools.resolve_follow_up(settings, registry, state, payload.message, payload.choice_id)
            state = widget_tools.discard_proposal(db, ref, state)
            if not call:
                rag = rag_factory()
                if rag is None:
                    raise ServiceUnavailableError("The website chatbot is temporarily unavailable.",
                                                  code="widget_runtime_unavailable")
                history = conversation_service.history_for(ref)
                turn = generate_turn(rag, ctx, agent, payload.message, history, registry, state)
                try:
                    while True:
                        yield _event("delta", text=next(turn))
                except StopIteration as complete:
                    answer, sources, call = complete.value
                finally:
                    turn.close()
            if call:
                answer, confirmation, options = widget_tools.run_tool(
                    db, ctx, ref, state, settings, registry, *call
                )

            with telemetry.stage("conversation_persistence"):
                conversation_service.persist_chat(
                    db, ctx, agent.agent_id, payload.message, answer, sources, session["conversation_id"],
                    loaded_conversation=loaded,
                )
        yield _event(
            "done", answer=answer, confirmation=confirmation, options=options,
            sources=[
                PublicWidgetSource(title=source.title, document_name=source.document_name,
                                   excerpt=source.excerpt).model_dump()
                for source in sources
            ],
        )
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
        logger.info("widget_turn total_ms=%.1f", (perf_counter() - started) * 1000)
