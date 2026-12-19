"""Receipt lifecycle, atomic staff bookings and customer changes."""
from datetime import date, time, datetime, timezone
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field
from app.core import transactions
from app.core.errors import ConflictError, NotFoundError
from app.schemas.restaurant import ReservationDraft
from app.schemas.booking import BookingDraft
from app.services import restaurant_actions as restaurant, scheduled_bookings as clinic
from app.services.clinic_schedule import find_slot

ORDER = "prepare_order"
TABLE = "prepare_reservation"
APPOINTMENT = "prepare_clinic_appointment"


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    status: Literal["confirmed", "preparing", "ready", "checked_in", "in_progress", "seated",
                    "completed", "cancelled", "no_show"] | None = None
    note: str | None = Field(default=None, min_length=1, max_length=500)
    day: date | None = None
    at: time | None = None


class Manual(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern="^[a-f0-9]{32}$")
    booking: ReservationDraft | BookingDraft


def transitions(record):
    kind = record["kind"]
    if kind == ORDER:
        steps = {"received": ["preparing", "cancelled"], "preparing": ["ready", "cancelled"],
                 "ready": ["completed", "cancelled"]}
    else:
        active = "seated" if kind == TABLE else "in_progress"
        steps = {"pending": ["confirmed", "cancelled"], "confirmed": ["checked_in", "no_show", "cancelled"],
                 "checked_in": [active, "cancelled"], active: ["completed"]}
    return steps.get(record["status"], [])


class Capacity:
    """Stage release and acquisition in one read set, including same-day moves."""
    def __init__(self, transaction):
        self.transaction = transaction
        self.rows = {}

    def read(self, ref):
        if ref.path not in self.rows:
            self.rows[ref.path] = (ref, ref.get(transaction=self.transaction).to_dict() or {})
        return self.rows[ref.path][1]

    def flush(self):
        for ref, data in self.rows.values():
            if data:
                self.transaction.set(ref, data)
            else:
                self.transaction.delete(ref)

    def release(self, db, bid, record):
        details = record["details"]
        if record["kind"] == ORDER:
            return
        day, clock = details["date"], details["time"][:5]
        if record["kind"] == TABLE:
            self.read(restaurant.day_ref(db, bid, day)).pop(record["id"], None)
            usage = self.read(restaurant.slot_usage_ref(db, bid, f"{day}T{clock}"))
            usage["guests"] = max(0, usage.get("guests", 0) - details["guests"])
        else:
            key = details["resource_id"]
            start = str(int(clock[:2]) * 60 + int(clock[3:]))
            pending = self.read(clinic._pending_ref(db, bid, key, day))
            if record["status"] == "pending" and pending.get(start) != record["id"]:
                raise ConflictError("This appointment no longer owns that time.")
            pending.pop(start, None)
            self.read(clinic._day_ref(db, bid, "clinic", key, day)).pop(start, None)
            self.read(clinic._usage_ref(db, bid, "clinic", f"{key}:{day}T{clock}")).clear()

    def book(self, db, bid, key, draft, *, staff=False):
        day, clock = draft.date, draft.time
        if not (day and clock and draft.name and draft.contact_number):
            raise ConflictError("Provide a name, contact number, date and time.")
        contact = {"contact_number": draft.contact_number, "notes": draft.notes or ""}
        if isinstance(draft, ReservationDraft):
            settings = restaurant.get_settings(db, bid, self.transaction)
            if not draft.guests or not (settings.reservations_enabled or staff):
                raise ConflictError("Check the guest count and reservation settings.")
            ledger = self.read(restaurant.day_ref(db, bid, day))
            usage = self.read(restaurant.slot_usage_ref(db, bid, f"{day}T{clock:%H:%M}"))
            row, _ = restaurant.allocate(settings, draft, datetime.combine(day, clock),
                                         restaurant.times(settings, day).get(clock), ledger, usage.get("guests", 0),
                                         restaurant._local_now(settings))
            ledger[key] = row
            usage["guests"] = usage.get("guests", 0) + draft.guests
            details = restaurant.reservation_details(settings, draft, row)
            summary = restaurant.describe_reservation(settings, draft)
            pending = settings.manual_approval
        else:
            settings = clinic.get_settings(db, bid, "clinic", self.transaction)
            resource = next((r for r in clinic.providers(settings, draft) if r.id == draft.resource), None)
            now = clinic._local_now(settings)
            slot = find_slot(settings, resource, day, clock, now.date()) if resource else None
            if not slot or datetime.combine(day, clock) <= now or not (settings.enabled or staff):
                raise ConflictError("Select an available provider, service and time.")
            details, summary = clinic._describe(settings, draft, resource, slot)
            intervals = self.read(clinic._day_ref(db, bid, "clinic", resource.id, day))
            usage = self.read(clinic._usage_ref(db, bid, "clinic", slot.key))
            blocked = clinic._manual_ref(db, bid, resource.id, day).get(transaction=self.transaction).to_dict() or {}
            if usage.get("bookings") or any(clinic._overlaps(rows, slot.start_minute, resource.slot_length)
                                             for rows in (blocked, intervals)):
                raise ConflictError("That time is no longer available.")
            intervals[str(slot.start_minute)] = slot.start_minute + resource.slot_length
            usage["bookings"] = 1
            pending = details.get("approval", True)
            if pending:
                self.read(clinic._pending_ref(db, bid, resource.id, day))[str(slot.start_minute)] = key
        return {"details": {**details, **contact}, "summary": summary,
                "status": "pending" if pending else "confirmed"}


def reference(db, bid, key):
    return db.collection("businesses").document(bid).collection("website_actions").document(key)


def create(db, ctx, category, payload):
    draft = payload.booking
    if isinstance(draft, ReservationDraft) != (category == "restaurant"):
        raise ConflictError("Select the correct booking type.")
    ref = reference(db, ctx.business_id, payload.id)

    def write(tx):
        existing = ref.get(transaction=tx).to_dict()
        if existing:
            if existing.get("created_by") == ctx.user.uid and existing.get("channel") == "staff":
                return
            raise ConflictError("This reference is already in use.")
        capacity = Capacity(tx)
        booking = capacity.book(db, ctx.business_id, payload.id, draft, staff=True)
        capacity.flush()
        tx.set(ref, {**booking, "version": 2, "revision": 1, "business_id": ctx.business_id,
                     "kind": TABLE if category == "restaurant" else APPOINTMENT, "business_type": category,
                     "id": payload.id, "channel": "staff", "created_by": ctx.user.uid,
                     "created_at": datetime.now(timezone.utc)})
    transactions.run_in_transaction(db, write)


def check_record(record, bid, category, change):
    actual = (record or {}).get("business_type") or ("restaurant" if (record or {}).get("kind") in (ORDER, TABLE) else None)
    if not record or record.get("business_id") != bid or actual != category:
        raise NotFoundError("Request not found.")
    if change.revision != record.get("revision", 0):
        raise ConflictError("This request changed. Refresh before continuing.")
    if change.status and change.status not in transitions(record):
        raise ConflictError("That status change is unavailable.")
    if bool(change.day) != bool(change.at) or (change.day and change.status):
        raise ConflictError("Provide a date and time separately from status updates.")


def change_record(db, bid, category, record, change, tx, actor, *, preview=False, expected=None, customer=False):
    check_record(record, bid, category, change)
    key = record["id"]
    capacity = Capacity(tx)
    details = record["details"]
    updates = {}
    if change.day:
        if record["kind"] == ORDER or record["status"] not in ("confirmed", "pending"):
            raise ConflictError("Only open bookings can be moved.")
        fields = {k: details.get(k) for k in ("name", "contact_number", "notes")}
        fields.update(date=change.day, time=change.at)
        if change.at.tzinfo or change.at.second or change.at.microsecond:
            raise ConflictError("Use local time to the nearest minute.")
        draft = (ReservationDraft(**fields, guests=details["guests"], area=details.get("area"), location=details.get("location"))
                 if record["kind"] == TABLE else
                 BookingDraft(**fields, resource=details["resource_id"], service=details.get("service")))
        capacity.release(db, bid, record)
        updates = capacity.book(db, bid, key, draft, staff=not customer)
        updates["confirmed_at"] = None
    elif change.status:
        if change.status in ("cancelled", "no_show"):
            capacity.release(db, bid, record)
        if change.status == "confirmed" and record["kind"] == APPOINTMENT:
            raise ConflictError("Use the clinic approval action.")
        updates["status"] = change.status
    if preview:
        return updates
    if expected is not None and updates != expected:
        raise ConflictError("The booking changed. Request a fresh review.")
    if not updates and not change.note:
        raise ConflictError("Provide a status, note or new booking time.")
    now = datetime.now(timezone.utc)
    history = list(record.get("history", []))
    event = {"at": now, "by": actor, "status": updates.get("status", record["status"])}
    if change.note:
        event["note"] = change.note
    if change.day:
        event["previous"] = details["date"] + " " + details["time"]
    history.append(event)
    capacity.flush()
    ref = reference(db, bid, key)
    tx.update(ref, {**updates, "revision": change.revision + 1, "history": history[-100:], "updated_at": now})
    tx.set(ref.collection("events").document(str(change.revision + 1)), {k: v for k, v in event.items() if k != "note"})
    return updates


def manage(db, ctx, category, key, change):
    def write(tx):
        record = reference(db, ctx.business_id, key).get(transaction=tx).to_dict()
        change_record(db, ctx.business_id, category, record, change, tx, ctx.user.uid)
    transactions.run_in_transaction(db, write)
