"""Select, stage and confirm tools in a server-owned website conversation."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import logging
import re
from time import perf_counter
from uuid import uuid4

from app.core import transactions
from app.core.errors import ConflictError
from app.services import conversation_service, restaurant_actions, scheduled_bookings
from app.services.agent_tools import ToolResult

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ContactReply:
    field: str
    value: str


def get_registry(db, business_id, business, transaction=None):
    business_type = business.get("business_type")
    if business_type == "restaurant":
        return restaurant_actions.build_registry(db, business_id, transaction)
    category = scheduled_bookings.CATEGORIES.get(business_type)
    if category:
        return scheduled_bookings.build_registry(db, business_id, category, transaction)
    return None, {}


def receipt_category(receipt):
    if category := receipt.get("business_type"):
        return category
    if receipt.get("kind") in {"prepare_order", "prepare_reservation"}:
        return "restaurant"
    return None


def _contact(draft):
    if draft.contact_number is None or draft.notes is None:
        return None
    return {"contact_number": draft.contact_number, "notes": draft.notes}


def _with_contact(summary, contact):
    return f"{summary}\n\nContact number: {contact['contact_number']}\n\nAdditional details: {contact['notes'] or 'None'}"


def _receipt_reply(label, summary, contact, reference, note=""):
    answer = f"**{label}**\n\n{_with_contact(summary, contact)}"
    if note:
        answer += f"\n\n{note}"
    return f"{answer}\n\nReference: `{reference}`"


def _same_state(ref, previous, transaction):
    current = ref.get(transaction=transaction).to_dict()
    if not current or current.get("status") != "active":
        raise ConflictError("This conversation is no longer active.")
    if current.get("tool_state") != previous:
        raise ConflictError("Another message updated this conversation. Please try again.")
    return current


def discard_proposal(db, ref, previous):
    if not previous or not previous.get("proposal"):
        return previous
    state = {**previous, "proposal": None}

    def write(transaction):
        _same_state(ref, previous, transaction)
        transaction.update(ref, {"tool_state": state})

    transactions.run_in_transaction(db, write)
    return state


def _prepare_tool(db, ctx, previous, settings, registry, name, arguments):
    tool = registry.get(name)
    if tool is None:
        return None, ToolResult("That action isn't available here.")
    started = perf_counter()
    try:
        if isinstance(arguments, ContactReply):
            data = {arguments.field: arguments.value}
        else:
            data = json.loads(arguments) if isinstance(arguments, str) else arguments
        if not isinstance(data, dict):
            raise ValueError("Tool input must be an object")
        if tool.commit and not isinstance(arguments, ContactReply):
            data = {**data}
            data.pop("contact_number", None)
            if not previous or previous.get("tool") != name or previous.get("awaiting_contact") != "notes":
                data.pop("notes", None)
        if tool.commit and previous and previous.get("tool") == name:
            saved = previous["draft"]
            data = {**saved, **{key: value for key, value in data.items() if value is not None}}
        draft = tool.schema.model_validate(data)
        try:
            result = tool.prepare(db, ctx.business_id, settings, draft)
        except ConflictError as exc:
            result = ToolResult(exc.message)
        state = {"tool": name, "draft": draft.model_dump(mode="json")} if tool.commit else None
        if tool.commit and result.details is not None:
            contact = _contact(draft)
            if contact is None:
                if draft.contact_number is None:
                    state["awaiting_contact"] = "contact_number"
                    result = ToolResult("What contact number should we use for this request?")
                else:
                    state["awaiting_contact"] = "notes"
                    result = ToolResult("Any additional details for this request? Reply \"none\" if there are no notes. Please share logistics only.")
            else:
                result = ToolResult(_with_contact(result.answer, contact), details={**result.details, **contact})
        if result.options:
            choice_line = result.choice_line
            if tool.choice_tool:
                saved = previous if previous and previous.get("tool") == tool.choice_tool else {}
                state = {"tool": tool.choice_tool, "draft": saved.get("draft", {})}
                choice_line = saved.get("choice_line")
            state["choice_line"] = choice_line
            state["options"] = [
                {"id": uuid4().hex, "key": option.key, "label": option.label} for option in result.options
            ]
        return state, result
    except ValueError:
        return None, ToolResult("I couldn't use those details. Please check them and try again.")
    finally:
        logger.info("widget_tool tool=%s duration_ms=%.1f", name, (perf_counter() - started) * 1000)


def preview_tool(db, ctx, previous, settings, registry, name, arguments):
    state, result = _prepare_tool(db, ctx, previous, settings, registry, name, arguments)
    answer = result.answer
    if result.options:
        lines = [f"- {option.label}" + (f" · {option.price}" if option.price else "") for option in result.options]
        answer += "\n\n" + "\n".join(lines)
    if result.details is not None:
        answer += "\n\nPreview only. Submit requests through the website widget."
        state = {}
    return answer, state


def _contact_reply(field, text):
    text = text.strip()
    if field == "contact_number":
        phone = re.sub(
            r"^(?:my (?:contact |phone )?number is|phone(?: number)?\s*:|contact(?: number)?\s*:)\s*",
            "", text, flags=re.I,
        )
        if re.fullmatch(r"\+?[0-9(). -]+", phone) and 7 <= sum(c.isdigit() for c in phone) <= 15:
            return ContactReply(field, phone)
    if field == "notes":
        if re.fullmatch(r"(?:no|none|no notes|nothing|nothing else|no thanks|no thank you)[.!]?", text, flags=re.I):
            return ContactReply(field, "")
        if 0 < len(text) <= 500 and not re.match(
            r"^(?:(?:cancel|confirm|change|start over|actually)\b|(?:yes|ok(?:ay)?)[.!]?$)", text, flags=re.I
        ):
            return ContactReply(field, text)
    return None


def resolve_follow_up(settings, registry, state, text, choice_id=None):
    state = state or {}
    tool = registry.get(state.get("tool"))
    selected = next((option["key"] for option in state.get("options", []) if option["id"] == choice_id), None)
    if choice_id and (not selected or not tool or not tool.follow_up or not tool.commit):
        raise ConflictError("This option is no longer available. Ask to see the current choices.",
                            code="widget_choice_expired")
    if tool and tool.commit and not choice_id:
        contact = _contact_reply(state.get("awaiting_contact"), text)
        if contact is not None:
            return tool.name, contact
    if tool and tool.follow_up and tool.commit:
        arguments = tool.follow_up(settings, state, text, selected)
        if arguments is not None:
            return tool.name, arguments
    return None


def run_tool(db, ctx, ref, previous, settings, registry, name, arguments):
    state, result = _prepare_tool(db, ctx, previous, settings, registry, name, arguments)
    if state is None:
        return result.answer, None, []
    proposal = None
    if result.details is not None:
        proposal = {
            "id": uuid4().hex, "summary": result.answer, "details": result.details,
            "expires_at": datetime.now(timezone.utc) + timedelta(minutes=10),
        }
    state["proposal"] = proposal

    def stage(transaction):
        _same_state(ref, previous, transaction)
        transaction.update(ref, {"tool_state": state})

    transactions.run_in_transaction(db, stage)
    if proposal:
        message = (
            "Review the details and send your request to the clinic for confirmation."
            if registry[name].receipt_status == "pending" else "Review the details and confirm to continue."
        )
        return message, {"id": proposal["id"], "summary": proposal["summary"]}, []
    options = [
        {"id": saved["id"], "label": option.label, "price": option.price, "description": option.description}
        for saved, option in zip(state.get("options", []), result.options)
    ]
    return result.answer, None, options


def confirm(db, ctx, ref, session, confirmation_id, message, authorize):
    """Recheck operational data and commit the action, receipt, and reply together."""
    started = perf_counter()
    receipt_ref = ref.parent.parent.collection("website_actions").document(confirmation_id)

    def commit(transaction):
        business = authorize(transaction)
        receipt = receipt_ref.get(transaction=transaction).to_dict()
        if receipt:
            if (receipt.get("business_id"), receipt.get("conversation_id"), receipt.get("deployment_id"),
                    receipt_category(receipt)) == (
                        ctx.business_id, ref.id, session["deployment_id"], business.get("business_type"),
                    ):
                if receipt.get("confirmed_at") and receipt.get("kind") == "prepare_clinic_appointment":
                    return _receipt_reply("Clinic appointment confirmed", receipt["summary"], receipt["details"], confirmation_id)
                return receipt["answer"]
            raise ConflictError("This confirmation is no longer available.")
        current = ref.get(transaction=transaction).to_dict()
        if not current or current.get("status") != "active":
            raise ConflictError("This conversation is no longer active.")
        state = current.get("tool_state") or {}
        proposal = state.get("proposal")
        if not proposal or proposal["id"] != confirmation_id or proposal["expires_at"] <= datetime.now(timezone.utc):
            raise ConflictError("This confirmation expired or was replaced. Please request updated details.")
        settings, registry = get_registry(db, ctx.business_id, business, transaction)
        tool = registry.get(state["tool"])
        if tool is None or tool.commit is None:
            raise ConflictError("This action is no longer available.")
        draft = tool.schema.model_validate(state["draft"])
        contact = _contact(draft)
        if contact is None or any(proposal["details"].get(key) != value for key, value in contact.items()):
            raise ConflictError("Please provide a contact number and answer the additional details question before confirming.")
        original_details = {key: value for key, value in proposal["details"].items() if key not in contact}
        details, summary = tool.commit(db, ctx.business_id, settings, draft, {**proposal, "details": original_details}, transaction)
        answer = _receipt_reply(tool.success_label, summary, contact, confirmation_id, tool.success_note)
        transaction.set(receipt_ref, {
            "id": confirmation_id, "kind": tool.name,
            "business_id": ctx.business_id, "conversation_id": ref.id,
            "business_type": business["business_type"],
            "deployment_id": session["deployment_id"], "details": {**details, **contact}, "answer": answer,
            "status": tool.receipt_status, "summary": summary,
            "created_at": datetime.now(timezone.utc),
        })
        transaction.update(ref, {"tool_state": None})
        conversation_service.persist_chat(
            db, ctx, session["agent_id"], message, answer, [], ref.id,
            loaded_conversation=(ref, current), transaction=transaction,
        )
        return answer

    try:
        return transactions.run_in_transaction(db, commit)
    finally:
        logger.info("widget_tool tool=confirm duration_ms=%.1f", (perf_counter() - started) * 1000)
