"""Select, stage and confirm tools in a server-owned website conversation."""
from concurrent.futures import ThreadPoolExecutor, wait
from contextvars import copy_context
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
import logging
import re
from time import perf_counter
from unicodedata import decimal
from uuid import uuid4

from app.core import transactions
from app.core.errors import ConflictError
from app.schemas.restaurant import RestaurantSettings
from app.services import conversation_engine as engine
from app.services.conversation_engine import ContactReply
from app.services import quotas, booking_changes, workflow, conversation_service, restaurant_actions, scheduled_bookings
from app.services.agent_tools import ToolResult
from app.services.observability import context as telemetry
from app.services.restaurant_catalog import entries_for

logger = logging.getLogger(__name__)
_LOOKUP_POOL = ThreadPoolExecutor(max_workers=6, thread_name_prefix="agent-lookups")

_ACTION_LABELS = {
    "What contact number should we use for this request?": ("اس درخواست کے لیے رابطہ نمبر بتائیں۔", "Is request ke liye contact number bata dein."),
    'Any additional details for this request? Reply "none" if there are no notes. Please share logistics only.': (
        "کوئی ضروری ہدایت ہو تو بتائیں۔ اگر کچھ نہیں تو ’کچھ نہیں‘ لکھیں۔", "Koi zaroori hidayat hai? Agar nahi, to 'kuch nahi' likh dein."),
    "Would you like pickup or delivery?": ("آپ پک اپ چاہیں گے یا ڈیلیوری؟", "Aap pickup chahenge ya delivery?"),
    "What name should I put on the delivery?": ("ڈیلیوری کس نام پر ہے؟", "Delivery kis naam par hai?"),
    "What is the delivery address?": ("ڈیلیوری کا پتہ بتائیں۔", "Delivery ka address bata dein."),
    "What would you like to order?": ("آپ کیا آرڈر کرنا چاہیں گے؟", "Aap kya order karna chahenge?"),
    "Which one did you mean? Tell me the item name or size.": (
        "آپ کی مراد کون سی چیز ہے؟ اس کا نام یا سائز بتائیں۔", "Kaunsa item chahiye? Us ka naam ya size bata dein."),
    "What would you like to change?": ("آپ کیا بدلنا چاہیں گے؟", "Aap kya badalna chahenge?"),
    "What name should I put on the reservation?": ("بکنگ کس نام پر ہے؟", "Booking kis naam par hai?"),
    "What name should I put on the appointment?": ("اپائنٹمنٹ کس نام پر ہے؟", "Appointment kis naam par hai?"),
    "What date would you like to reserve?": ("آپ کس تاریخ کی بکنگ چاہتے ہیں؟", "Aap kis tareekh ki booking chahenge?"),
    "What time would you like to reserve?": ("آپ کس وقت کی بکنگ چاہتے ہیں؟", "Aap kis waqt ki booking chahenge?"),
    "How many guests will be joining?": ("کتنے مہمان ہوں گے؟", "Kitne mehmaan honge?"),
    "Here are the matching menu items.": ("یہ مینو میں ملنے والی اشیا ہیں۔", "Menu mein yeh items milay hain."),
    "Here are the available deals.": ("یہ ڈیلز دستیاب ہیں۔", "Yeh deals available hain."),
    "Available reservation times ": ("بکنگ کے دستیاب اوقات ", "Booking ke available times "),
    "Choose a appointment time ": ("اپائنٹمنٹ کا وقت منتخب کریں ", "Appointment ka waqt chun lein "),
    "The clinic received your request. It is waiting for clinic confirmation.": ("کلینک کو درخواست مل گئی ہے۔ تصدیق باقی ہے۔", "Clinic ko request mil gayi hai. Tasdeeq ka intezar hai."),
    "The business has confirmed this request.": ("کاروبار نے اس درخواست کی تصدیق کر دی ہے۔", "Business ne is request ki tasdeeq kar di hai."),
    "Review the details and confirm to continue.": ("تفصیلات دیکھ کر تصدیق کریں۔", "Details dekh kar confirm kar dein."),
    "Review the details and send your request to the clinic for confirmation.": ("تفصیلات دیکھ کر کلینک کو تصدیق کے لیے بھیجیں۔", "Details dekh kar clinic ko tasdeeq ke liye bhej dein."),
    "Pickup order placed": ("پک اپ آرڈر درج ہو گیا", "Pickup order place ho gaya"),
    "Delivery order placed": ("ڈیلیوری آرڈر درج ہو گیا", "Delivery order place ho gaya"),
    "Reservation confirmed": ("بکنگ کی تصدیق ہو گئی", "Booking confirm ho gayi"),
    "Clinic appointment request sent": ("اپائنٹمنٹ کی درخواست بھیج دی گئی", "Appointment request bhej di gayi"),
    "Pickup order": ("پک اپ آرڈر", "Pickup order"),
    "**Total · ": ("**کل · ", "**Kul · "),
    "Contact number: ": ("رابطہ نمبر: ", "Contact number: "),
    "Additional details: ": ("اضافی تفصیلات: ", "Mazeed details: "),
    "Delivery fee · ": ("ڈیلیوری فیس · ", "Delivery fee · "),
    "Delivery for ": ("ڈیلیوری برائے ", "Delivery baraye "),
    "How many of each would you like? ": ("ہر چیز کی کتنی تعداد چاہیے؟ ", "Har item ki kitni quantity chahiye? "),
    "Share the reference from this chat so I can check the recorded status.": ("حیثیت جاننے کے لیے اس چیٹ کا ریفرنس نمبر دیں۔", "Status check karne ke liye is chat ka reference number dein."),
    "The business received your request. Contact them for fulfillment updates.": ("کاروبار کو آپ کی درخواست مل گئی ہے۔ مزید معلومات کے لیے ان سے رابطہ کریں۔", "Business ko aap ki request mil gayi hai. Tayari ka status un se maloom karein."),
}


def localize_action(text, language):
    if language not in {"ur", "ur-Latn"}:
        return text
    index = 0 if language == "ur" else 1
    lines = []
    for line in text.split("\n"):
        for label, translations in _ACTION_LABELS.items():
            if line == label or label.endswith(" ") and line.startswith(label):
                line = translations[index] + line[len(label):]
                break
        lines.append(line)
    return "\n".join(lines)


def get_registry(db, business_id, business, transaction=None, *, agent=None):
    business_type = business.get("business_type")
    if business_type == "restaurant":
        settings, registry = restaurant_actions.build_registry(db, business_id, transaction)
    elif (category := scheduled_bookings.CATEGORIES.get(business_type)) is not None:
        settings, registry = scheduled_bookings.build_registry(db, business_id, category, transaction)
    else:
        return None, {}
    disabled = set(agent.intelligence.disabled_tools) if agent else set()
    if not quotas.bookings_allowed(db, business, transaction):
        if business_type == "restaurant":
            disabled.update({"prepare_reservation", "check_reservation_slots"})
        else:
            disabled.update({category.prepare_tool, category.slots_tool})
    return settings, {
        name: replace(tool, choice_tool=None) if tool.choice_tool in disabled else tool
        for name, tool in registry.items() if name not in disabled
    }


def planning_catalog(settings, registry):
    if not isinstance(settings, RestaurantSettings):
        return []
    permitted = {kind for kind, tool in [("menu", "check_menu"), ("deal", "check_deals")] if tool in registry}
    if "prepare_order" in registry:
        permitted.update(("menu", "deal"))
    addons = {"menu:" + item.id: item.addons for item in settings.menu} if "prepare_order" in registry else {}
    return [
        [item.key, item.label, item.search_fields[:100], item.available, addons.get(item.key, [])]
        for item in entries_for(settings) if item.kind in permitted
    ]


def receipt_category(receipt):
    if category := receipt.get("business_type"):
        return category
    if receipt.get("kind") in {"prepare_order", "prepare_reservation"}:
        return "restaurant"
    return None


def request_status(db, ctx, session, reference, kind):
    if not reference:
        return "Share the reference from this chat so I can check the recorded status."
    with telemetry.stage("receipt_lookup"):
        record = (db.collection("businesses").document(ctx.business_id)
                  .collection("website_actions").document(reference).get().to_dict()) or {}
    authorized = (record.get("business_id"), record.get("conversation_id"), record.get("deployment_id"),
                  receipt_category(record)) == (
        ctx.business_id, session["conversation_id"], session["deployment_id"], ctx.business.get("business_type"),
    )
    own_kind = (record.get("kind") == "prepare_order") == (kind == "order")
    authorized = (authorized and record.get("agent_id", session["agent_id"]) == session["agent_id"]
                  and record.get("channel", "website") == session.get("channel", "website"))
    status = record.get("status") if authorized and own_kind else None
    telemetry.intelligence("receipt_lookup", success=bool(status))
    return {
        "received": "The business received your request. Contact them for fulfillment updates.",
        "pending": ("The clinic received your request. It is waiting for clinic confirmation."
                    if record.get("kind") == "prepare_clinic_appointment" else "Awaiting restaurant approval."),
        **{value: f"Current status: {value.replace('_', ' ')}." for value in
           ("checked_in", "seated", "in_progress", "completed", "cancelled", "no_show", "preparing", "ready")},
        "confirmed": "The business has confirmed this request.",
    }.get(status, "I couldn't find that reference in this chat.")


def _contact(draft):
    if draft.contact_number is None:
        return None
    return {"contact_number": draft.contact_number, "notes": draft.notes or ""}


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
    if previous.get("workflow"):
        old = previous["workflow"]
        state["workflow"] = {**old, "phase": "editing", "revision": old["revision"] + 1,
                             "updated_at": datetime.now(timezone.utc)}

    def write(transaction):
        _same_state(ref, previous, transaction)
        transaction.update(ref, {"tool_state": state})

    transactions.run_in_transaction(db, write)
    return state


def clear_draft(db, ref, previous):
    if previous is not None:
        def clear(transaction):
            _same_state(ref, previous, transaction)
            transaction.update(ref, {"tool_state": None, "workflow_result": "cancelled"})
        transactions.run_in_transaction(db, clear)


def _prepare_tool(db, ctx, previous, settings, registry, name, arguments):
    tool = registry.get(name)
    if tool is None:
        telemetry.intelligence("tool_rejected")
        return None, ToolResult("That action isn't available here.", failed=True)
    started = perf_counter()
    try:
        if isinstance(arguments, ContactReply):
            data = {**(arguments.patch or {}), arguments.field: arguments.value}
        else:
            data = json.loads(arguments) if isinstance(arguments, str) else arguments
        if not isinstance(data, dict):
            raise ValueError("Tool input must be an object")
        if tool.commit and not isinstance(arguments, ContactReply):
            data = {**data}
            data.pop("contact_number", None)
            if not previous or previous.get("tool") != name or (previous.get("awaiting_contact") != "notes" and not previous.get("draft", {}).get("contact_number")):
                data.pop("notes", None)
        saved = previous["draft"] if tool.commit and previous and previous.get("tool") == name else {}
        changes = {key: value for key, value in data.items() if value is not None}
        try:
            draft = (tool.update_draft(settings, saved, changes) if tool.update_draft and tool.commit else
                     tool.schema.model_validate({**saved, **changes}))
        except ConflictError as exc:
            return None, ToolResult(exc.message)
        try:
            result = tool.prepare(db, ctx.business_id, settings, draft)
        except ConflictError as exc:
            result = ToolResult(exc.message, failed=True)
        state = {"tool": name, "draft": draft.model_dump(mode="json")} if tool.commit else None
        if tool.commit and result.details is not None:
            contact = _contact(draft)
            if contact is None:
                state["awaiting_contact"] = "contact_number"
                result = ToolResult("What contact number should we use for this request?", missing_fields=("contact_number",))
            else:
                if draft.notes is None:
                    state["awaiting_contact"] = "notes"
                result = ToolResult(_with_contact(result.answer, contact), details={**result.details, **contact})
        if (result.offered and name == "list_clinic_providers" and not (previous or {}).get("draft")
                and registry.get("prepare_clinic_appointment") and registry["prepare_clinic_appointment"].commit):
            state = {"tool": "prepare_clinic_appointment", "draft": {}, "options": result.offered, "option_kind": "provider"}
        if result.offered and name in ("check_menu", "check_deals") and registry.get("prepare_order") and registry["prepare_order"].commit:
            if not previous or previous.get("tool") == "prepare_order" and previous.get("choice_line") is None:
                state = {**(previous or {}), "tool": "prepare_order", "draft": (previous or {}).get("draft", {}),
                         "options": result.offered}
        if result.options and (state is not None or tool.choice_tool):
            choice_line = result.choice_line
            if tool.choice_tool:
                saved = previous if previous and previous.get("tool") == tool.choice_tool else {}
                state = {**saved, "tool": tool.choice_tool, "draft": saved.get("draft", {}), "option_kind": "slot"}
                if name == "check_clinic_appointment_slots" and changes.get("service"):
                    state["draft"] = {**state["draft"], "service": changes["service"]}
                choice_line = saved.get("choice_line")
            state["choice_line"] = choice_line
            state["options"] = [
                {"key": option.key, "label": option.label} | ({} if tool.text_choices else {"id": uuid4().hex})
                for option in result.options
            ]
        if state is not None and name == "prepare_order" and draft.items:
            for line in state["draft"]["items"]:
                if not line.get("addons"):
                    line.pop("addons", None)
        if (state is not None and name == "prepare_order" and result.missing_fields and draft.items
                and state["draft"].get("items") != (previous or {}).get("draft", {}).get("items")):
            catalog = {entry.key: entry for entry in entries_for(settings)}
            if all(line.item in catalog and line.quantity for line in draft.items):
                cart = ", ".join(f"{line.quantity} × {catalog[line.item].label}" for line in draft.items)
                result = replace(result, answer=f"Cart · {cart}\n{result.answer}")
        if state is not None:
            state.setdefault("missing_fields", list(result.missing_fields))
        telemetry.intelligence("tool_prepared", tool=name, success=not result.failed, duration_ms=telemetry.millis(started))
        return state, result
    except ValueError:
        telemetry.intelligence("tool_validation_failed", tool=name, duration_ms=telemetry.millis(started))
        return None, ToolResult("I couldn't use those details. Please check them and try again.", failed=True)
    finally:
        logger.info("widget_tool tool=%s duration_ms=%.1f", name, (perf_counter() - started) * 1000)


def _with_options(result):
    answer = result.answer
    if result.options:
        lines = [f"- {option.label}" + (f" · {option.price}" if option.price else "") for option in result.options]
        answer += "\n\n" + "\n".join(lines)
    return answer


def _safe_prepare(db, ctx, previous, settings, registry, call):
    try:
        with telemetry.stage("tool_preparation"):
            return _prepare_tool(db, ctx, previous, settings, registry, *call)
    except Exception as exc:
        logger.warning("agent_tool_prepare_failed error_type=%s", type(exc).__name__)
        telemetry.intelligence("tool_failed", tool=call[0])
        return None, ToolResult("I couldn't check that right now. Please try again.", failed=True)


def _prepare_plan(db, ctx, previous, settings, registry, calls):
    if sum(bool(registry.get(name) and registry[name].success_label) for name, _ in calls) > 1:
        return None, ToolResult("Which request would you like to handle first? I can prepare one order or booking at a time."), None
    if len(calls) == 1:
        state, result = _safe_prepare(db, ctx, previous, settings, registry, calls[0])
        tool = registry.get(calls[0][0])
        if state and tool and tool.parallel_safe and (previous or {}).get("draft") and previous["tool"] != state["tool"]:
            state = None
        if state is None and result.options:
            result = replace(result, answer=_with_options(result), options=[])
        return state, result, tool

    reads, results = {}, {}
    for index, call in enumerate(calls):
        tool = registry.get(call[0])
        if tool and tool.parallel_safe and not tool.success_label:
            reads[index] = _LOOKUP_POOL.submit(copy_context().run, _safe_prepare, db, ctx, previous, settings, registry, call)
    if reads:
        done, _ = wait(reads.values(), timeout=8)
        for index, future in reads.items():
            if future in done:
                results[index] = future.result()
            else:
                future.cancel()
                telemetry.intelligence("tool_timeout", tool=calls[index][0])
                results[index] = (None, ToolResult("That lookup timed out. Please try again.", failed=True))
    for index, call in enumerate(calls):
        if index not in results:
            results[index] = _safe_prepare(db, ctx, previous, settings, registry, call)

    primary = next((i for i, (name, _) in enumerate(calls) if registry.get(name) and registry[name].success_label), None)
    if primary is None:
        active = (previous or {}).get("tool")
        primary = next((index for index in range(len(calls)) if results[index][0]
                        and (not active or results[index][0]["tool"] == active)), None)
    sections = [_with_options(results[i][1]) for i in range(len(calls)) if i != primary]
    if primary is None:
        return None, ToolResult("\n\n".join(sections)), None
    state, result = results[primary]
    if state is None and result.options:
        result = replace(result, answer=_with_options(result), options=[])
    result = replace(result, answer="\n\n".join([*sections, result.answer]))
    return state, result, registry.get(calls[primary][0])


def preview_plan(db, ctx, previous, settings, registry, calls, context=None):
    state, result, _ = _prepare_plan(db, ctx, previous, settings, registry, calls)
    if state:
        workflow.advance(previous, state, result)
    answer = _with_options(result)
    if result.details is not None:
        answer += "\n\nPreview only. Submit requests through the website widget."
        answer += " You may also add additional details."
    elif state:
        answer = engine.compose(context, previous, state, result, answer)
    return answer, state


def _contact_reply(field, text):
    text = text.strip()
    if field == "contact_number":
        text = "".join(str(number) if (number := decimal(char, None)) is not None else char for char in text)
        phone = re.sub(
            r"^(?:my (?:contact |phone )?number is|phone(?: number)?\s*:|contact(?: number)?\s*:)\s*",
            "", text, flags=re.I,
        )
        if re.fullmatch(r"\+?[0-9(). -]+", phone) and 7 <= sum(c.isdigit() for c in phone) <= 15:
            return ContactReply(field, phone)
    if field == "notes":
        if re.fullmatch(r"(?:done|proceed|continue|let['’]s go|that['’]s all|no|none|no notes|nothing|nothing else|no thanks|no thank you|nahi|nhi|(?:aur )?kuch nahi|نہیں|کچھ نہیں|کوئی نہیں)[.!۔]?", text, flags=re.I):
            return ContactReply(field, "")
    return None


def resolve_follow_up(settings, registry, state, text, choice_id=None, candidate=None):
    state = state or {}
    tool = registry.get(state.get("tool"))
    selected = next((option["key"] for option in state.get("options", []) if option.get("id") == choice_id), None) if choice_id else None
    if choice_id and (not selected or not tool or not tool.follow_up or not tool.commit or tool.text_choices):
        raise ConflictError("This option is no longer available. Ask to see the current choices.",
                            code="widget_choice_expired")
    if not choice_id:
        reply = text.casefold().strip().rstrip(".!۔")
        if candidate and not state.get("draft") and reply in {"order", "proceed", "place the order", "order kar do", "آرڈر"}:
            order = registry.get("prepare_order")
            if order and order.commit:
                return order.name, {"items": candidate}
        if tool and tool.commit and tool.name == "prepare_order" and not state.get("draft") and reply in {"order", "proceed"}:
            choices = state.get("options", [])
            if len(choices) != 1:
                return tool.name, {}
        if tool and tool.commit and state.get("options") and not reply.isdecimal():
            selected = workflow.ordinal(reply, state["options"])
            if not selected and len(state["options"]) == 1 and reply in {"book it", "order", "proceed"}:
                selected = state["options"][0]["key"]
        for candidate in registry.values():
            if candidate.direct_arguments and (arguments := candidate.direct_arguments(text)) is not None:
                return candidate.name, arguments
    if tool and tool.commit and not choice_id:
        if state.get("awaiting_contact") == "notes":
            phone = _contact_reply("contact_number", text)
            if phone:
                return tool.name, phone
        if tool.name == "prepare_clinic_appointment":
            if state.get("workflow", {}).get("expected") == "service":
                service = scheduled_bookings.service_for(settings, reply)
                if service:
                    return tool.name, {"service": service.id}
            if reply in {"the earliest one", "earliest", "earliest available", "first available", "as soon as possible"}:
                if state.get("options") and state.get("option_kind") == "slot":
                    selected = state["options"][0]["key"]
                else:
                    return tool.name, {"earliest": True}
        if tool.name == "prepare_order" and reply in {"review cart", "show my cart", "checkout"}:
            return tool.name, {}
        contact = _contact_reply(state.get("awaiting_contact"), text)
        if contact is not None:
            return tool.name, contact
        if state.get("awaiting_contact") == "contact_number" and re.fullmatch(r"[+().\d -]{1,32}", text):
            return tool.name, {}
    if tool and tool.follow_up and tool.commit:
        arguments = tool.follow_up(settings, state, text, selected)
        if arguments is not None:
            return tool.name, arguments
    return None


def run_plan(db, ctx, ref, previous, settings, registry, calls, language="en", human_contact=None, context=None):
    state, result, tool = _prepare_plan(db, ctx, previous, settings, registry, calls)
    if state is None:
        return localize_action(result.answer, language), None, []
    if (previous and previous.get("draft") and previous["tool"] != state["tool"]):
        if not result.details and not result.missing_fields:
            return localize_action(_with_options(result), language), None, []
        return "Finish your current draft or cancel it before starting another request.", None, []
    proposal = None
    if result.details is not None:
        proposal = {
            "id": uuid4().hex, "summary": result.answer, "details": result.details,
            "expires_at": datetime.now(timezone.utc) + timedelta(minutes=10),
        }
    state["proposal"] = proposal
    metadata = workflow.advance(previous, state, result)
    if proposal and len(proposal["summary"]) > 3850:
        raise ConflictError("This review is too long to display safely. Please shorten the request.")
    if proposal:
        proposal["revision"] = metadata.revision
    if metadata.repeats and not proposal:
        hint = {
            "contact_number": "Send just the contact number with 7 to 15 digits, including the country code.",
            "fulfillment": "Choose a fulfillment method from the available options.",
            "notes": "Reply none to skip additional notes.",
            "date": "Please give a calendar date, such as 2027-03-14.",
            "time": "Please give a local time, such as 6 PM.",
            "guests": "Tell me the number of guests, for example four.",
            "name": "Please give the name for the booking or order.",
            "address": "Include the street and delivery area.",
        }.get(metadata.expected, "Choose an available option or give a different value.")
        if metadata.repeats > 1 and human_contact:
            hint += f" For staff assistance, contact {human_contact}."
        if metadata.expected in ("contact_number", "notes", "name", "date", "time", "guests", "address"):
            lines = result.answer.splitlines()
            result = replace(result, answer="\n".join([*lines[:-1], hint]))
        else:
            result = replace(result, answer=hint + "\n" + result.answer)

    def stage(transaction):
        _same_state(ref, previous, transaction)
        transaction.update(ref, {"tool_state": state})

    transactions.run_in_transaction(db, stage)
    telemetry.intelligence("workflow_saved", workflow=state["tool"], revision=metadata.revision,
                           expected=metadata.expected, phase=metadata.phase, attempts=metadata.repeats)
    if proposal:
        message = (
            "Review the details and send your request to the clinic for confirmation."
            if tool.name == "prepare_clinic_appointment" and result.details.get("approval", True) else "Review the details and confirm to continue."
        )
        message = localize_action(message, language)
        if state.get("awaiting_contact") == "notes":
            message += {"ur": " مزید ہدایات بھی دے سکتے ہیں۔", "ur-Latn": " Koi aur hidayat ho to bata dein."}.get(
                language, " You can also add any additional details.")
        return message, {"id": proposal["id"], "summary": localize_action(proposal["summary"], language)}, []
    if tool.text_choices or result.offered:
        fallback = localize_action(_with_options(result), language)
        return engine.compose(context, previous, state, result, fallback), None, []
    options = [
        {"id": saved["id"], "label": option.label, "price": option.price, "description": option.description}
        for saved, option in zip(state.get("options", []), result.options)
    ]
    return engine.compose(context, previous, state, result, localize_action(result.answer, language)), None, options


def confirm(db, ctx, ref, session, confirmation_id, message, authorize):
    """Recheck operational data and commit the action, receipt, and reply together."""
    started = perf_counter()
    receipt_ref = ref.parent.parent.collection("website_actions").document(confirmation_id)

    def commit(transaction):
        resolved = authorize(transaction)
        business = resolved["business"]
        receipt = receipt_ref.get(transaction=transaction).to_dict()
        if receipt:
            if (receipt.get("agent_id", session["agent_id"]) != session["agent_id"]
                    or receipt.get("channel", "website") != session.get("channel", "website")):
                raise ConflictError("This confirmation is no longer available.")
            if (receipt.get("business_id"), receipt.get("conversation_id"), receipt.get("deployment_id"),
                    receipt_category(receipt)) == (
                        ctx.business_id, ref.id, session["deployment_id"], business.get("business_type"),
                    ):
                telemetry.intelligence("duplicate_confirmation")
                if receipt.get("history") and receipt["status"] != "confirmed":
                    return f"Reference {confirmation_id} · {receipt['status']}"
                if receipt.get("history") and receipt["status"] == "confirmed" and not receipt.get("confirmed_at"):
                    return f"Reference {confirmation_id} · {receipt['summary']} · confirmed"
                if receipt.get("confirmed_at") and receipt.get("kind") == "prepare_clinic_appointment":
                    return _receipt_reply("Clinic appointment confirmed", receipt["summary"], receipt["details"], confirmation_id)
                return receipt["answer"]
            raise ConflictError("This confirmation is no longer available.")
        current = ref.get(transaction=transaction).to_dict()
        if (not current or current.get("status") != "active" or current.get("agent_id") != session["agent_id"]
                or current.get("business_id") != ctx.business_id or current.get("channel") != session.get("channel", "website")
                or (session.get("channel") != "whatsapp" and current.get("deployment_id") != session["deployment_id"])):
            raise ConflictError("This conversation is no longer active.")
        if session.get("channel") == "whatsapp" and (current.get("channel"), current.get("whatsapp_instance")) != (
            "whatsapp", session["deployment_id"],
        ):
            raise ConflictError("This conversation is no longer active.")
        state = current.get("tool_state") or {}
        proposal = state.get("proposal")
        if current.get("last_change_id") == confirmation_id:
            return current["last_change_answer"]
        if (not proposal or proposal["id"] != confirmation_id or proposal["expires_at"] <= datetime.now(timezone.utc)
                or proposal.get("revision") != state.get("workflow", {}).get("revision")):
            raise ConflictError("This confirmation expired or was replaced. Please request updated details.")
        from app.schemas.agent import AgentOut
        agent = AgentOut.model_validate(resolved["agent"])
        settings, registry = get_registry(db, ctx.business_id, business, transaction, agent=agent)
        tool = registry.get(state["tool"])
        if tool is None or tool.commit is None:
            raise ConflictError("This action is no longer available.")
        if proposal.get("change"):
            answer = booking_changes.submit(db, ctx, session, proposal, transaction)
            transaction.update(ref, {"tool_state": None, "last_change_id": confirmation_id,
                                     "last_change_answer": answer})
            conversation_service.persist_chat(db, ctx, session["agent_id"], message, answer, [], ref.id,
                                              loaded_conversation=(ref, current), transaction=transaction)
            return answer
        draft = tool.schema.model_validate(state["draft"])
        contact = _contact(draft)
        if contact is None or any(proposal["details"].get(key) != value for key, value in contact.items()):
            raise ConflictError("Please review your contact number before confirming.")
        original_details = {key: value for key, value in proposal["details"].items() if key not in contact}
        details, summary = tool.commit(db, ctx.business_id, settings, draft, {**proposal, "details": original_details}, transaction)
        label = {"delivery": "Delivery order placed", "dine_in": "Dine-in order placed"}.get(details.get("fulfillment"), tool.success_label)
        auto = tool.name == "prepare_clinic_appointment" and not details.get("approval", True)
        if auto:
            label = "Clinic appointment confirmed"
        language = current.get("reply_language", "en")
        public = confirmation_id[:10]
        if public in current.get("public_references", {}):
            public = confirmation_id
        answer = _receipt_reply(localize_action(label, language), summary, contact, public, "" if auto else tool.success_note)
        answer = localize_action(answer, language)
        transaction.set(receipt_ref, {
            "id": confirmation_id, "kind": tool.name, "version": 2, "revision": 1, "agent_id": session["agent_id"],
            "business_id": ctx.business_id, "conversation_id": ref.id,
            "business_type": business["business_type"],
            "deployment_id": session["deployment_id"], "details": {**details, **contact}, "answer": answer,
            "channel": session.get("channel", "website"),
            "status": "confirmed" if auto else tool.receipt_status, "summary": summary,
            "created_at": datetime.now(timezone.utc),
        })
        reference_field = "last_order_reference" if tool.name == "prepare_order" else "last_booking_reference"
        references = dict(list(current.get("public_references", {}).items())[-49:])
        references[public] = confirmation_id
        transaction.update(ref, {"tool_state": None, reference_field: confirmation_id, "workflow_result": "submitted",
                                 "public_references": references})
        conversation_service.persist_chat(
            db, ctx, session["agent_id"], message, answer, [], ref.id,
            loaded_conversation=(ref, current), transaction=transaction,
        )
        return answer

    try:
        answer = transactions.run_in_transaction(db, commit)
        telemetry.intelligence("action_confirmation_succeeded")
        return answer
    except ConflictError:
        telemetry.intelligence("action_confirmation_rejected")
        raise
    except Exception:
        telemetry.intelligence("action_confirmation_failed")
        raise
    finally:
        logger.info("widget_tool tool=confirm duration_ms=%.1f", (perf_counter() - started) * 1000)
