"""Clinic appointments backed by doctor-specific schedules."""
from dataclasses import dataclass
from dataclasses import replace
from datetime import date, datetime, time, timedelta, timezone
from itertools import islice
from zoneinfo import ZoneInfo

from app.core import transactions
from app.core.errors import ConflictError, NotFoundError
from app.schemas.booking import BookingDraft, BookingSettings, DirectorySearch, SlotFilter
from app.services.agent_tools import ToolOption, ToolResult, WidgetTool
from app.services.clinic_schedule import find_slot, local_now as _local_now, slots_in_week, week_dates


@dataclass(frozen=True)
class BookingCategory:
    id: str
    label: str
    resource_label: str
    directory_tool: str
    slots_tool: str
    prepare_tool: str


CATEGORIES = {
    "clinic": BookingCategory(
        "clinic", "clinic appointment", "doctor", "list_clinic_providers",
        "check_clinic_appointment_slots", "prepare_clinic_appointment",
    ),
}


def settings_ref(db, business_id, category):
    return db.collection("businesses").document(business_id).collection("operations").document(category)


def get_settings(db, business_id, category, transaction=None):
    snapshot = settings_ref(db, business_id, category).get(transaction=transaction)
    return BookingSettings.model_validate(snapshot.to_dict() or {})


def _usage_ref(db, business_id, category, key):
    return settings_ref(db, business_id, category).parent.document(f"{category}-slot-{key}")


def _day_ref(db, business_id, category, resource_id, date):
    return settings_ref(db, business_id, category).parent.document(f"{category}-day-{resource_id}:{date}")


def _manual_ref(db, business_id, resource_id, date):
    return settings_ref(db, business_id, "clinic").parent.document(f"clinic-manual-{resource_id}:{date}")


def _pending_ref(db, business_id, resource_id, date):
    return settings_ref(db, business_id, "clinic").parent.document(f"clinic-pending-{resource_id}:{date}")


def _overlaps(intervals, start, duration):
    return any(start < end and int(other_start) < start + duration for other_start, end in intervals.items())


def _records(db, refs):
    unique_refs = {ref.path: ref for ref in refs}
    return {snap.reference.path: snap.to_dict() or {} for snap in db.get_all(list(unique_refs.values()))}


def service_for(settings, query):
    if not query:
        return None
    matches = [s for s in settings.services if s.available and query.casefold() in (s.id, s.name.casefold())]
    return matches[0] if len(matches) == 1 else None


def providers(settings, filters):
    service = service_for(settings, filters.service)
    resources = _matching_resources(settings, filters.resource)
    if not settings.services and not filters.service:
        return resources
    if not service:
        return []
    return [r.model_copy(update={"duration_minutes": service.duration_minutes,
                                 "buffer_minutes": service.buffer_minutes + r.buffer_minutes})
            for r in resources if r.id in service.providers]


def _matching_resources(settings, query):
    if not query or query.casefold() in {"any", "any available", "any doctor"}:
        return settings.resources
    query = query.casefold()
    exact = [resource for resource in settings.resources if resource.id == query or resource.name.casefold() == query]
    return exact or [
        resource for resource in settings.resources
        if query in f"{resource.name} {resource.description}".casefold()
    ]


def _directory(settings, query, category):
    resources = _matching_resources(settings, query)
    catalog = [f"- {s.name} · {s.duration_minutes} min · {s.description}" +
               (f" · {s.currency} {s.price_minor / 100:.2f}" if s.price_minor is not None else "")
               for s in settings.services if s.available and (not query or query.casefold() in s.name.casefold())]
    if not resources and not catalog:
        return ToolResult(f"I couldn't find a matching {category.resource_label}.")
    return ToolResult("\n".join(catalog + [
        f"- {resource.name}" + (f" · {resource.description}" if resource.description else "")
        for resource in resources
    ]), offered=[{"key": r.id, "label": r.name} for r in resources[:20]])


def _available_slots(db, business_id, settings, filters, category):
    if not settings.enabled:
        return
    resources = {resource.id: resource for resource in providers(settings, filters)}
    now = _local_now(settings)
    candidates = sorted(
        (slot for slot in slots_in_week(settings, resources.values(), now.date(), filters.date)
         if (filters.time is None or slot.time == filters.time)
         and datetime.combine(slot.date, slot.time) > now),
        key=lambda slot: (slot.date, slot.time, slot.resource_id),
    )
    for start in range(0, len(candidates), 20):
        batch = candidates[start:start + 20]
        refs = [_usage_ref(db, business_id, category.id, slot.key) for slot in batch]
        days = [_day_ref(db, business_id, category.id, slot.resource_id, slot.date) for slot in batch]
        manual = [_manual_ref(db, business_id, slot.resource_id, slot.date) for slot in batch]
        records = _records(db, [*refs, *days, *manual])
        for slot, ref, day, blocked in zip(batch, refs, days, manual):
            resource = resources[slot.resource_id]
            if (not records.get(ref.path, {}).get("bookings")
                    and not _overlaps(records.get(day.path, {}), slot.start_minute, resource.slot_length)
                    and not _overlaps(records.get(blocked.path, {}), slot.start_minute, resource.slot_length)):
                yield slot, resource


def _offer_slots(db, business_id, settings, filters, category, *, alternative=False):
    if not settings.enabled:
        return ToolResult(f"Online {category.label} booking is turned off.")
    if settings.services and not service_for(settings, filters.service):
        names = [s.name for s in settings.services if s.available]
        return ToolResult("Which service would you like? " + ", ".join(names) if names else "No services are available.",
                          missing_fields=("service",))
    slots = list(islice(_available_slots(db, business_id, settings, filters, category), 8))
    if not slots and alternative and (filters.date or filters.time or filters.resource):
        nearby = SlotFilter(resource=filters.resource, date=filters.date, service=filters.service)
        slots = list(islice(_available_slots(db, business_id, settings, nearby, category), 8))
        if not slots and filters.resource:
            any_provider = SlotFilter(date=filters.date, time=filters.time, service=filters.service)
            slots = list(islice(_available_slots(db, business_id, settings, any_provider, category), 8))
        if not slots and filters.date:
            nearby.date = None
            slots = list(islice(_available_slots(db, business_id, settings, nearby, category), 8))
    if not slots:
        return ToolResult(f"I couldn't find a matching {category.label} time. What other dates work for you?")
    return ToolResult(
        f"Choose a {category.label} time ({settings.timezone}).",
        options=[ToolOption(slot.key, f"{resource.name} · {slot.date} at {slot.time:%H:%M}", "",
                            resource.description)
                 for slot, resource in slots],
    )


def _describe(settings, draft, resource, slot):
    details = {"name": draft.name, "resource_id": resource.id, "resource_name": resource.name,
               "date": slot.date.isoformat(), "time": f"{slot.time:%H:%M}", "timezone": settings.timezone,
               "duration_minutes": resource.duration_minutes}
    summary = f"{draft.name} · {resource.name} · {slot.date} at {slot.time:%H:%M} ({settings.timezone})"
    if resource.duration_minutes:
        summary += f" · {resource.duration_minutes} minutes"
    service = service_for(settings, draft.service)
    if service:
        details.update(service=service.id, service_name=service.name, price_minor=service.price_minor,
                       currency=service.currency, approval=service.approval, instructions=service.instructions)
        summary += f" · {service.name}"
        if service.price_minor is not None:
            summary += f" · {service.currency} {service.price_minor / 100:.2f}"
        if service.instructions:
            summary += f"\n{service.instructions}"
        summary += "\nRequires clinic approval." if service.approval else "\nConfirmed upon submission."
    if resource.location:
        summary += f" · {resource.location}"
        details["location"] = resource.location
    if resource.buffer_minutes:
        details["buffer_minutes"] = resource.buffer_minutes
    return details, summary


def _prepare(db, business_id, settings, draft, category):
    if settings.services:
        service = service_for(settings, draft.service)
        if not service:
            return _offer_slots(db, business_id, settings, draft, category)
        draft.service = service.id
    if draft.earliest and settings.enabled:
        match = next(_available_slots(db, business_id, settings, draft, category), None)
        if match:
            slot, provider = match
            draft.date, draft.time, draft.resource = slot.date, slot.time, provider.id
            draft.earliest = False
    if not settings.enabled or draft.date is None or draft.time is None:
        missing = tuple(field for field in ("date", "time", "name") if getattr(draft, field) is None)
        return replace(_offer_slots(db, business_id, settings, draft, category, alternative=True), missing_fields=missing)
    slots = list(islice(_available_slots(db, business_id, settings, draft, category), 2))
    if len(slots) != 1:
        return _offer_slots(db, business_id, settings, draft, category, alternative=True)
    slot, resource = slots[0]
    draft.resource = resource.id
    if not draft.name:
        return ToolResult(f"What name should I put on the {category.label}?", missing_fields=("name",))
    details, summary = _describe(settings, draft, resource, slot)
    return ToolResult(summary, details=details)


def _commit(db, business_id, settings, draft, proposal, transaction, category):
    resource = next((item for item in providers(settings, draft) if item.id == draft.resource), None)
    now = _local_now(settings)
    slot = find_slot(settings, resource, draft.date, draft.time, now.date()) if resource else None
    if not settings.enabled or not slot or datetime.combine(slot.date, slot.time) <= now:
        raise ConflictError("That time is no longer available. Please choose another time.")
    details, summary = _describe(settings, draft, resource, slot)
    if details != proposal["details"]:
        raise ConflictError("The booking details changed. Please choose a time again.")
    ref = _usage_ref(db, business_id, category.id, slot.key)
    day_ref = _day_ref(db, business_id, category.id, slot.resource_id, slot.date)
    count = (ref.get(transaction=transaction).to_dict() or {}).get("bookings", 0)
    intervals = day_ref.get(transaction=transaction).to_dict() or {}
    manual = _manual_ref(db, business_id, slot.resource_id, slot.date).get(transaction=transaction).to_dict() or {}
    pending_ref = _pending_ref(db, business_id, slot.resource_id, slot.date)
    pending = pending_ref.get(transaction=transaction).to_dict() or {}
    if (count or _overlaps(intervals, slot.start_minute, resource.slot_length)
            or _overlaps(manual, slot.start_minute, resource.slot_length)):
        raise ConflictError("That time is no longer available. Please choose another time.")
    start = str(slot.start_minute)
    intervals[start] = slot.start_minute + resource.slot_length
    if details.get("approval", True):
        pending[start] = proposal["id"]
    transaction.set(day_ref, intervals)
    transaction.set(pending_ref, pending)
    transaction.set(ref, {"bookings": 1})
    return details, summary


def _clear_pending(ref, pending, start, transaction):
    pending.pop(start)
    if pending:
        transaction.set(ref, pending)
    else:
        transaction.delete(ref)


def confirm_appointment_request(db, business_id, action_id, revision=None, actor="clinic"):
    ref = settings_ref(db, business_id, "clinic").parent.parent.collection("website_actions").document(action_id)

    def confirm(transaction):
        request = ref.get(transaction=transaction).to_dict()
        if (not request or request.get("business_id") != business_id
                or request.get("kind") != "prepare_clinic_appointment"):
            raise NotFoundError("Clinic appointment request not found.")
        if request.get("status") == "confirmed":
            return
        if revision is not None and revision != request.get("revision", 0):
            raise ConflictError("This request changed. Please review the latest details.")
        if request.get("status") != "pending":
            raise ConflictError("This appointment request is no longer pending.")
        details = request["details"]
        settings = get_settings(db, business_id, "clinic", transaction)
        filters = SlotFilter(resource=details["resource_id"], service=details.get("service"))
        resource = next((entry for entry in providers(settings, filters) if entry.id == details["resource_id"]), None)
        local_date, local_time = date.fromisoformat(details["date"]), time.fromisoformat(details["time"])
        now = _local_now(settings)
        slot = find_slot(settings, resource, local_date, local_time, now.date()) if resource else None
        if (not slot or datetime.combine(local_date, local_time) <= now
                or details.get("buffer_minutes", 0) != resource.buffer_minutes
                or details["timezone"] != settings.timezone or details.get("duration_minutes") != resource.duration_minutes):
            raise ConflictError("The requested time is no longer on the current schedule. Contact the visitor to arrange another time.")
        pending_ref = _pending_ref(db, business_id, resource.id, local_date)
        pending = pending_ref.get(transaction=transaction).to_dict() or {}
        start = str(slot.start_minute)
        if pending.get(start) != action_id:
            raise ConflictError("This request no longer holds the appointment time.")
        _clear_pending(pending_ref, pending, start, transaction)
        now = datetime.now(timezone.utc)
        event = {"at": now, "by": actor, "status": "confirmed"}
        transaction.set(ref.collection("events").document(str(request.get("revision", 0) + 1)), event)
        transaction.update(ref, {"status": "confirmed", "confirmed_at": now, "revision": request.get("revision", 0) + 1,
                                 "history": [*request.get("history", []), event][-100:]})

    transactions.run_in_transaction(db, confirm)


def release_appointment(db, business_id, details, transaction, pending_id=None):
    resource_id, date, time = (details[key] for key in ("resource_id", "date", "time"))
    ref = _usage_ref(db, business_id, "clinic", f"{resource_id}:{date}T{time}")
    day_ref = _day_ref(db, business_id, "clinic", resource_id, date)
    intervals = day_ref.get(transaction=transaction).to_dict() or {}
    hour, minute = map(int, time.split(":"))
    start = str(hour * 60 + minute)
    if pending_id is not None:
        pending_ref = _pending_ref(db, business_id, resource_id, date)
        pending = pending_ref.get(transaction=transaction).to_dict() or {}
        if pending.get(start) != pending_id:
            return
        _clear_pending(pending_ref, pending, start, transaction)
    intervals.pop(start, None)
    transaction.set(day_ref, intervals)
    transaction.delete(ref)


def _doctor(settings, resource_id):
    resource = next((entry for entry in settings.resources if entry.id == resource_id), None)
    if resource is None:
        raise NotFoundError("Doctor not found.")
    return resource


def _clock(minute):
    return f"{minute // 60:02d}:{minute % 60:02d}"


def doctor_schedule(db, business_id, resource_id):
    settings = get_settings(db, business_id, "clinic")
    resource = _doctor(settings, resource_id)
    now = _local_now(settings)
    dates = week_dates(now.date())
    confirmed_refs = {date: _day_ref(db, business_id, "clinic", resource_id, date) for date in dates}
    manual_refs = {date: _manual_ref(db, business_id, resource_id, date) for date in dates}
    pending_refs = {date: _pending_ref(db, business_id, resource_id, date) for date in dates}
    legacy_slots = [slot for slot in settings.slots if slot.resource_id == resource_id and slot.date in dates]
    legacy_refs = {slot.key: _usage_ref(db, business_id, "clinic", slot.key) for slot in legacy_slots}
    records = _records(db, [*confirmed_refs.values(), *manual_refs.values(), *pending_refs.values(), *legacy_refs.values()])
    pending = {date: records.get(ref.path, {}) for date, ref in pending_refs.items()}
    occupied = {date: records.get(ref.path, {}) for date, ref in confirmed_refs.items()}
    for slot in legacy_slots:
        if records.get(legacy_refs[slot.key].path, {}).get("bookings"):
            occupied[slot.date].setdefault(str(slot.start_minute), slot.start_minute + resource.slot_length)
    confirmed = {date: {start: end for start, end in times.items() if start not in pending[date]}
                 for date, times in occupied.items()}

    by_date = {date: {} for date in dates}
    for slot in slots_in_week(settings, (resource,), now.date()):
        start = slot.start_minute
        manual = records.get(manual_refs[slot.date].path, {})
        request_id = pending[slot.date].get(str(start))
        if request_id:
            status = "pending"
        elif _overlaps(confirmed[slot.date], start, resource.slot_length):
            status = "booked"
        elif str(start) in manual:
            status = "manual"
        elif _overlaps(manual, start, resource.slot_length) or _overlaps(occupied[slot.date], start, resource.slot_length):
            status = "blocked"
        else:
            status = "past" if datetime.combine(slot.date, slot.time) <= now else "available"
        by_date[slot.date][start] = {
            "time": _clock(start), "end": _clock(start + resource.slot_length) if resource.duration_minutes else None,
            "status": status,
        }
        if request_id:
            by_date[slot.date][start]["request_id"] = request_id
    for date, requests in pending.items():
        for start, request_id in requests.items():
            end = occupied[date].get(start)
            by_date[date].setdefault(int(start), {
                "time": _clock(int(start)), "end": _clock(end) if end is not None else None,
                "status": "pending", "request_id": request_id,
            })
    for date, ref in manual_refs.items():
        for start, end in records.get(ref.path, {}).items():
            by_date[date].setdefault(int(start), {"time": _clock(int(start)), "end": _clock(end), "status": "manual"})
    next_day = now.date() + timedelta(days=1)
    return {
        "timezone": settings.timezone,
        "refresh_at": datetime.combine(next_day, time.min, ZoneInfo(settings.timezone)),
        "days": [{"date": date, "slots": [slots[start] for start in sorted(slots)]} for date, slots in by_date.items()],
    }


def set_doctor_slot(db, business_id, resource_id, payload):
    def update(transaction):
        settings = get_settings(db, business_id, "clinic", transaction)
        resource = _doctor(settings, resource_id)
        today = _local_now(settings).date()
        if payload.date not in week_dates(today):
            raise ConflictError("This time is outside the current booking week. Refresh the schedule.")
        manual_ref = _manual_ref(db, business_id, resource_id, payload.date)
        manual = manual_ref.get(transaction=transaction).to_dict() or {}
        start_key = str(payload.time.hour * 60 + payload.time.minute)
        if not payload.booked:
            if start_key in manual:
                manual.pop(start_key)
                transaction.set(manual_ref, manual)
            return
        slot = find_slot(settings, resource, payload.date, payload.time, today)
        if slot is None:
            raise ConflictError("This time is no longer on the doctor's schedule.")
        if start_key in manual:
            return
        ref = _usage_ref(db, business_id, "clinic", slot.key)
        day_ref = _day_ref(db, business_id, "clinic", resource_id, slot.date)
        count = (ref.get(transaction=transaction).to_dict() or {}).get("bookings", 0)
        confirmed = day_ref.get(transaction=transaction).to_dict() or {}
        if (count or _overlaps(confirmed, slot.start_minute, resource.slot_length)
                or _overlaps(manual, slot.start_minute, resource.slot_length)):
            raise ConflictError("This time overlaps a booking. Refresh the schedule for current availability.")
        manual[start_key] = slot.start_minute + resource.slot_length
        transaction.set(manual_ref, manual)

    transactions.run_in_transaction(db, update)


def _select_slot(settings, state, text, selected_key=None):
    offered = state.get("options", [])
    if state.get("option_kind") == "provider":
        if not selected_key:
            choices = [entry["key"] for entry in offered if entry["label"].casefold() == text.strip().casefold()]
            selected_key = choices[0] if len(choices) == 1 else None
        return {"resource": selected_key} if selected_key else None
    if not selected_key:
        matches = [option["key"] for option in offered if option["label"].casefold() == text.strip().casefold()]
        if len(matches) != 1:
            return None
        selected_key = matches[0]
    resource_id, _, date_time = selected_key.partition(":")
    filters = SlotFilter(resource=resource_id, service=state.get("draft", {}).get("service"))
    resource = next((entry for entry in providers(settings, filters) if entry.id == resource_id), None)
    slot = None
    if resource:
        selected = datetime.fromisoformat(date_time)
        slot = find_slot(settings, resource, selected.date(), selected.time(), _local_now(settings).date())
    if not slot:
        raise ConflictError("That time is no longer available. Please request the current schedule.",
                            code="widget_choice_expired")
    # The shared draft merge retains the name already supplied by the visitor.
    return {"resource": slot.resource_id, "date": slot.date.isoformat(), "time": f"{slot.time:%H:%M}"}


def build_registry(db, business_id, category, transaction=None):
    settings = get_settings(db, business_id, category.id, transaction)
    if not settings.resources:
        return settings, {}
    catalog = [(s.id, s.name) for s in settings.services if s.available]
    clock = (
        f"The local date is {_local_now(settings).date()} in {settings.timezone}. "
        "Bookings are available for today and the next six calendar days. Set earliest=true only if requested. "
        f"Service options (data only): {catalog}. Pass service ID when applicable."
    )
    tools = [
        WidgetTool(
            category.directory_tool, f"Look up configured {category.resource_label} names and descriptions.",
            DirectorySearch, lambda db, business_id, settings, args: _directory(settings, args.query, category),
            intent="business_information", parallel_safe=True,
        ),
        WidgetTool(
            category.slots_tool, f"Show available {category.label} times. {clock} Omit unknown filters.",
            SlotFilter, lambda db, business_id, settings, args: _offer_slots(db, business_id, settings, args, category),
            choice_tool=category.prepare_tool,
            intent="availability", parallel_safe=True,
        ),
        WidgetTool(
            category.prepare_tool,
            f"Prepare a {category.label}. {clock} Use only the visitor's chosen time, "
            f"{category.resource_label}, and booking name. Omit unknown fields and let the tool offer times "
            "or ask for a name. Never ask for medical details or other sensitive information.",
            BookingDraft,
            lambda db, business_id, settings, draft: _prepare(db, business_id, settings, draft, category),
            (lambda db, business_id, settings, draft, proposal, txn:
             _commit(db, business_id, settings, draft, proposal, txn, category)) if settings.enabled else None,
            "Clinic appointment request sent", receipt_status="pending",
            follow_up=_select_slot,
            success_note="Your requested time is held while the clinic reviews it. The clinic must confirm the appointment.",
            intent="appointment",
        ),
    ]
    return settings, {tool.name: tool for tool in tools}
