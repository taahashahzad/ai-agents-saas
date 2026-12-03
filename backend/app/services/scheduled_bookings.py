"""Clinic appointment and school admissions bookings backed by tenant schedules."""
from dataclasses import dataclass
from datetime import datetime
from itertools import islice
from zoneinfo import ZoneInfo

from app.core.errors import ConflictError
from app.schemas.booking import BookingDraft, BookingSettings, DirectorySearch, SlotFilter
from app.services.agent_tools import ToolOption, ToolResult, WidgetTool


@dataclass(frozen=True)
class BookingCategory:
    id: str
    label: str
    resource_label: str
    directory_tool: str
    slots_tool: str
    prepare_tool: str
    availability_intent: str
    booking_intent: str


CATEGORIES = {
    "clinic": BookingCategory(
        "clinic", "clinic appointment", "provider", "list_clinic_providers",
        "check_clinic_appointment_slots", "prepare_clinic_appointment",
        r"\b(?:appointment availability|appointment slots|available appointments|when is (?:dr\.?|doctor))\b",
        r"\b(?:book|schedule|make|need|want)\b[^.!?]*\bappointment\b",
    ),
    "school": BookingCategory(
        "school", "admissions visit", "visit type", "list_school_visit_types",
        "check_school_visit_slots", "prepare_school_visit",
        r"\b(?:visit availability|visit slots|tour availability|available (?:visits|tours))\b",
        r"\b(?:book|schedule|arrange|need|want)\b[^.!?]*\b(?:visit|tour|admissions meeting)\b",
    ),
}


def settings_ref(db, business_id, category):
    return db.collection("businesses").document(business_id).collection("operations").document(category)


def get_settings(db, business_id, category, transaction=None):
    snapshot = settings_ref(db, business_id, category).get(transaction=transaction)
    return BookingSettings.model_validate(snapshot.to_dict() or {})


def _usage_ref(db, business_id, category, key):
    return settings_ref(db, business_id, category).parent.document(f"{category}-slot-{key}")


def _local_now(settings):
    return datetime.now(ZoneInfo(settings.timezone)).replace(tzinfo=None)


def _matching_resources(settings, query):
    if not query:
        return settings.resources
    query = query.casefold()
    exact = [resource for resource in settings.resources if resource.id == query or resource.name.casefold() == query]
    return exact or [
        resource for resource in settings.resources
        if query in f"{resource.name} {resource.description}".casefold()
    ]


def _directory(settings, query, category):
    resources = _matching_resources(settings, query)
    if not resources:
        return ToolResult(f"I couldn't find a matching {category.resource_label}.")
    return ToolResult("\n".join(
        f"- {resource.name}" + (f" · {resource.description}" if resource.description else "")
        for resource in resources
    ))


def _available_slots(db, business_id, settings, filters, category):
    if not settings.enabled:
        return
    resources = {resource.id: resource for resource in _matching_resources(settings, filters.resource)}
    now = _local_now(settings)
    candidates = sorted(
        (slot for slot in settings.slots if slot.resource_id in resources
         and (filters.date is None or slot.date == filters.date)
         and (filters.time is None or slot.time == filters.time)
         and datetime.combine(slot.date, slot.time) > now),
        key=lambda slot: (slot.date, slot.time, slot.resource_id),
    )
    for start in range(0, len(candidates), 20):
        batch = candidates[start:start + 20]
        refs = [_usage_ref(db, business_id, category.id, slot.key) for slot in batch]
        counts = {snap.reference.path: (snap.to_dict() or {}).get("bookings", 0) for snap in db.get_all(refs)}
        for slot, ref in zip(batch, refs):
            if counts.get(ref.path, 0) < slot.capacity:
                yield slot, resources[slot.resource_id]


def _offer_slots(db, business_id, settings, filters, category, *, alternative=False):
    if not settings.enabled:
        return ToolResult(f"Online {category.label} booking is turned off.")
    slots = list(islice(_available_slots(db, business_id, settings, filters, category), 8))
    if not slots and alternative and (filters.date or filters.time):
        nearby = SlotFilter(resource=filters.resource, date=filters.date)
        slots = list(islice(_available_slots(db, business_id, settings, nearby, category), 8))
        if not slots and filters.date:
            nearby.date = None
            slots = list(islice(_available_slots(db, business_id, settings, nearby, category), 8))
    if not slots:
        return ToolResult(f"I couldn't find a matching {category.label} time. What other dates work for you?")
    return ToolResult(
        f"Choose a {category.label} time ({settings.timezone}).",
        options=[ToolOption(slot.key, f"{resource.name} · {slot.date} at {slot.time:%H:%M}", "", resource.description)
                 for slot, resource in slots],
    )


def _describe(settings, draft, resource, slot):
    details = {"name": draft.name, "resource_id": resource.id, "resource_name": resource.name,
               "date": slot.date.isoformat(), "time": f"{slot.time:%H:%M}", "timezone": settings.timezone}
    summary = f"{draft.name} · {resource.name} · {slot.date} at {slot.time:%H:%M} ({settings.timezone})"
    return details, summary


def _prepare(db, business_id, settings, draft, category):
    if not settings.enabled or draft.date is None or draft.time is None:
        return _offer_slots(db, business_id, settings, draft, category, alternative=True)
    slots = list(islice(_available_slots(db, business_id, settings, draft, category), 2))
    if len(slots) != 1:
        return _offer_slots(db, business_id, settings, draft, category, alternative=True)
    slot, resource = slots[0]
    draft.resource = resource.id
    if not draft.name:
        return ToolResult(f"What name should I put on the {category.label}?")
    details, summary = _describe(settings, draft, resource, slot)
    return ToolResult(summary, details=details)


def _commit(db, business_id, settings, draft, proposal, transaction, category):
    resource = next((item for item in settings.resources if item.id == draft.resource), None)
    slot = next((item for item in settings.slots if (item.resource_id, item.date, item.time)
                 == (draft.resource, draft.date, draft.time)), None)
    if not settings.enabled or not resource or not slot or datetime.combine(slot.date, slot.time) <= _local_now(settings):
        raise ConflictError("That time is no longer available. Please choose another time.")
    details, summary = _describe(settings, draft, resource, slot)
    if details != proposal["details"]:
        raise ConflictError("The booking details changed. Please choose a time again.")
    ref = _usage_ref(db, business_id, category.id, slot.key)
    count = (ref.get(transaction=transaction).to_dict() or {}).get("bookings", 0)
    if count >= slot.capacity:
        raise ConflictError("That time is no longer available. Please choose another time.")
    transaction.set(ref, {"bookings": count + 1})
    return details, summary


def _select_slot(settings, state, text, selected_key=None):
    offered = state.get("options", [])
    if not selected_key:
        matches = [option["key"] for option in offered if option["label"].casefold() == text.strip().casefold()]
        if len(matches) != 1:
            return None
        selected_key = matches[0]
    slot = next((item for item in settings.slots if item.key == selected_key), None)
    if not slot:
        raise ConflictError("That time is no longer available. Please request the current schedule.",
                            code="widget_choice_expired")
    # The shared draft merge retains the name already supplied by the visitor.
    return {"resource": slot.resource_id, "date": slot.date.isoformat(), "time": f"{slot.time:%H:%M}"}


def build_registry(db, business_id, category, transaction=None):
    settings = get_settings(db, business_id, category.id, transaction)
    if not settings.resources:
        return settings, {}
    clock = f"The local date is {_local_now(settings).date()} in {settings.timezone}."
    tools = [
        WidgetTool(
            category.directory_tool, f"Look up configured {category.resource_label} names and descriptions.",
            DirectorySearch, lambda db, business_id, settings, args: _directory(settings, args.query, category),
        ),
        WidgetTool(
            category.slots_tool, f"Show available {category.label} times. {clock} Omit unknown filters.",
            SlotFilter, lambda db, business_id, settings, args: _offer_slots(db, business_id, settings, args, category),
            explicit_intent=category.availability_intent, choice_tool=category.prepare_tool,
        ),
        WidgetTool(
            category.prepare_tool,
            f"Prepare a {category.label}. {clock} Use only the visitor's chosen time, "
            f"{category.resource_label}, and booking name. Omit unknown fields and let the tool offer times "
            "or ask for a name. Never ask for medical details, student records, or other sensitive information.",
            BookingDraft,
            lambda db, business_id, settings, draft: _prepare(db, business_id, settings, draft, category),
            (lambda db, business_id, settings, draft, proposal, txn:
             _commit(db, business_id, settings, draft, proposal, txn, category)) if settings.enabled else None,
            f"{category.label.capitalize()} confirmed",
            explicit_intent=category.booking_intent, follow_up=_select_slot,
        ),
    ]
    return settings, {tool.name: tool for tool in tools}
