"""Customer changes use the original conversation and a fresh one-time review."""
from datetime import date, datetime, time, timedelta, timezone
import re
from uuid import uuid4
from zoneinfo import ZoneInfo

from app.core import transactions
from app.core.errors import ConflictError
from app.services import request_management as actions, workflow
from app.services.agent_tools import ToolResult


def target_day(text, today):
    if text in ("tomorrow", "kal", "کل"):
        return today + timedelta(days=1)
    if text in ("today", "tonight", "aaj", "آج"):
        return today
    for offset in range(1, 8):
        day = today + timedelta(days=offset)
        if day.strftime("%A").casefold() == text.removeprefix("next "):
            return day
    return date.fromisoformat(text)


def target_time(text):
    value = text.strip().upper().replace(" ", "")
    for pattern in ("%H:%M", "%I%p", "%I:%M%p"):
        try:
            return datetime.strptime(value, pattern).time()
        except ValueError:
            continue
    raise ValueError


def owned(db, ctx, session, key, tx):
    record = actions.reference(db, ctx.business_id, key).get(transaction=tx).to_dict() or {}
    if (record.get("business_id") != ctx.business_id or record.get("conversation_id") != session["conversation_id"]
            or record.get("deployment_id") != session["deployment_id"]
            or record.get("channel", "website") != session.get("channel", "website")
            or record.get("agent_id", session["agent_id"]) != session["agent_id"]
            or record.get("kind") not in (actions.TABLE, actions.APPOINTMENT)
            or record.get("status") not in ("pending", "confirmed")):
        raise ConflictError("I couldn't find an open booking with that reference in this chat.")
    details = record["details"]
    start = datetime.combine(date.fromisoformat(details["date"]), time.fromisoformat(details["time"]),
                             ZoneInfo(details["timezone"]))
    if datetime.now(timezone.utc) >= start - timedelta(hours=details.get("cancellation_hours", 0)):
        raise ConflictError("The change deadline has passed. Please contact the business.")
    return record


def prepare(db, ctx, ref, session, conversation, reply, agent):
    match = re.fullmatch(r"(?:please )?(cancel|move|reschedule|change) (?:my |the )?(?:appointment|reservation|booking)"
                         r"(?: ([a-f0-9]{10}|[a-f0-9]{32}))?(?: (?:to|for) (.+))?", reply)
    if not match:
        return None
    if (conversation.get("tool_state") or {}).get("draft"):
        return "Finish or discard your current draft before changing a submitted booking.", None
    key = match[2] or conversation.get("last_booking_reference")
    if key and len(key) == 10:
        key = conversation.get("public_references", {}).get(key)
    if not key:
        return "Please include the booking reference from this chat.", None

    def stage(tx):
        record = owned(db, ctx, session, key, tx)
        if record["kind"] in agent.intelligence.disabled_tools:
            raise ConflictError("Booking changes are disabled. Please contact the business.")
        current = ref.get(transaction=tx).to_dict()
        if current.get("tool_state") != conversation.get("tool_state") or current.get("status") != "active":
            raise ConflictError("The conversation changed. Please try again.")
        details = record["details"]
        revision = record.get("revision", 0)
        if match[1] == "cancel" and not match[3]:
            change = actions.Change(revision=revision, status="cancelled")
        else:
            if not match[3] or match[1] == "cancel":
                return "Please specify the new date and time, for example ‘Move my booking to Friday at 3 PM’.", None
            day, _, clock = match[3].partition(" at ")
            try:
                today = datetime.now(ZoneInfo(details["timezone"])).date()
                change = actions.Change(revision=revision, day=target_day(day, today),
                                        at=target_time(clock or details["time"][:5]))
            except ValueError:
                return "Please use a date and local time, for example ‘Move my booking to Friday at 3 PM’.", None
        updates = actions.change_record(db, ctx.business_id, ctx.business["business_type"], record, change,
                                        tx, "customer", preview=True, customer=True)
        summary = (f"Cancel booking {key} for {details['date']} at {details['time'][:5]}?" if change.status else
                   f"Move booking {key} to {updates['summary']}? Status after change: {updates['status']}.")
        proposal = {"id": uuid4().hex, "summary": summary, "expires_at": datetime.now(timezone.utc) + timedelta(minutes=10),
                    "change": change.model_dump(mode="json"), "target": key, "updates": updates}
        state = {"tool": record["kind"], "draft": {}, "proposal": proposal}
        meta = workflow.advance(current.get("tool_state"), state, ToolResult(summary))
        proposal["revision"] = meta.revision
        tx.update(ref, {"tool_state": state})
        return "Review this booking change before confirming.", {"id": proposal["id"], "summary": summary}
    return transactions.run_in_transaction(db, stage)


def submit(db, ctx, session, proposal, tx):
    key = proposal["target"]
    record = owned(db, ctx, session, key, tx)
    change = actions.Change.model_validate(proposal["change"])
    updates = actions.change_record(db, ctx.business_id, ctx.business["business_type"], record, change, tx,
                                    "customer", customer=True, expected=proposal["updates"])
    return f"Booking {key} · {updates.get('summary', record['summary'])} · {updates['status']}"
