"""Account quotas. Capacity changes serialize per owner, usage is reserved before provider work."""
from datetime import datetime, timedelta
from uuid import uuid4

from google.cloud.firestore_v1.base_query import FieldFilter

from app.core import transactions
from app.core.errors import ForbiddenError, ServiceUnavailableError
from app.services import billing


def current_plan(data, at):
    end = data.get("period_end")
    if end and datetime.fromisoformat(end.replace("Z", "+00:00")) <= at:
        return "free"
    return data.get("plan", "free")


def limits(db, uid, tx, at):
    if not uid:
        raise ServiceUnavailableError("Business owner unavailable.")
    data = billing.account(db, uid).get(transaction=tx).to_dict() or {}
    return billing.PLANS[current_plan(data, at)]["limits"]


def bookings_allowed(db, business, tx=None):
    if not billing.enforcing():
        return True
    uid = business.get("owner_id")
    if not uid:
        return False
    data = billing.account(db, uid).get(transaction=tx).to_dict() or {}
    return current_plan(data, billing.now()) != "free"


def inventory(db, uid, tx=None, only=None):
    owned = db.collection("businesses").where(filter=FieldFilter("owner_id", "==", uid))
    counts = dict.fromkeys(("businesses", "agents", "websites", "storage_mb", "whatsapp"), 0)
    members = {uid}
    for business in owned.stream(transaction=tx):
        if business.to_dict().get("status") == "archived":
            continue
        counts["businesses"] += 1
        children = business.reference.collection
        if only in (None, "agents"):
            counts["agents"] += sum(1 for _ in children("agents").stream(transaction=tx))
        if only in (None, "members"):
            members.update(m.id for m in children("members").stream(transaction=tx))
        if only in (None, "websites"):
            sites = db.collection("website_deployments").where(filter=FieldFilter("business_id", "==", business.id))
            counts["websites"] += sum(1 for _ in sites.stream(transaction=tx))
        if only in (None, "storage_mb"):
            for snap in children("documents").stream(transaction=tx):
                doc = snap.to_dict()
                if not doc.get("is_deleted"):
                    counts["storage_mb"] += doc.get("file_size", 0) / 1048576
        if only in (None, "whatsapp"):
            counts["whatsapp"] += int(children("integrations").document("whatsapp").get(transaction=tx).exists)
    return {**counts, "members": len(members)}, members


def denied(field):
    label = field.replace("_", " ")
    raise ForbiddenError(f"Plan limit reached for {label}. Contact the business owner.", code="plan_limit")


def guard(db, tx, uid, field, amount=1, member=None):
    if not billing.enforcing():
        return
    maximum = limits(db, uid, tx, billing.now())[field]
    lock = billing.collection(db, "capacity").document(uid)
    lock.get(transaction=tx)
    counts, members = inventory(db, uid, tx, field)
    if member in members:
        return
    if counts[field] + amount > maximum:
        denied(field)
    tx.set(lock, {"updated_at": billing.now()})


def write(db, uid, field, callback, amount=1):
    if not billing.enforcing():
        batch = db.batch()
        callback(batch)
        batch.commit()
        return

    def commit(tx):
        guard(db, tx, uid, field, amount)
        callback(tx)
    transactions.run_in_transaction(db, commit)


def create(db, ctx, field, ref, data, amount=1):
    if not billing.enforcing():
        ref.create(data)
        return
    write(db, ctx.business.get("owner_id"), field, lambda tx: tx.create(ref, data), amount)


def monthly(db, uid, at):
    return billing.account(db, uid).collection("months").document(at.strftime("%Y-%m"))


def report(db, uid):
    at = billing.now()
    usage, _ = inventory(db, uid)
    month = monthly(db, uid, at).get().to_dict() or {}
    usage.update(replies=month.get("replies", 0), voice_minutes=round(month.get("voice_seconds", 0) / 60, 2))
    reset = (at.replace(day=1) + timedelta(days=32)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return {"usage": usage, "resets_at": reset, "metering": billing.metering()}


def reserve(db, business, seconds=None, whatsapp=False):
    if not billing.metering():
        return None
    uid = business.get("owner_id")
    if not uid:
        raise ServiceUnavailableError("Business owner unavailable.")
    at = billing.now()
    ref = monthly(db, uid, at)
    key = uuid4().hex
    field = "replies" if seconds is None else "voice_seconds"
    units = 1 if seconds is None else seconds

    def claim(tx):
        data = ref.get(transaction=tx).to_dict() or {}
        pending = {k: v for k, v in data.get("pending", {}).items() if v["until"] > at}
        if billing.enforcing():
            plan = limits(db, uid, tx, at)
            if whatsapp and not plan["whatsapp"]:
                denied("whatsapp")
            maximum = plan["replies"] if seconds is None else plan["voice_minutes"] * 60
            held = sum(v["units"] for v in pending.values() if v["field"] == field)
            if data.get(field, 0) + held + units > maximum:
                denied("replies" if seconds is None else "voice minutes")
        pending[key] = {"until": at + timedelta(minutes=15), "field": field, "units": units}
        tx.set(ref, {**data, "pending": pending})

    transactions.run_in_transaction(db, claim)
    return db, ref, key


def finish(ticket, success):
    if not ticket:
        return
    db, ref, key = ticket

    def settle(tx):
        data = ref.get(transaction=tx).to_dict() or {}
        item = data.get("pending", {}).pop(key, None)
        if item:
            if success:
                field = item["field"]
                data[field] = data.get(field, 0) + item["units"]
            tx.set(ref, data)
    transactions.run_in_transaction(db, settle)


def revenue(db):
    """List-price run rate of synced subscriptions, never combine currencies."""
    at = billing.now()
    rows = {}
    for doc in billing.collection(db, "accounts").stream():
        data = doc.to_dict()
        plan = current_plan(data, at)
        if plan == "free" or data.get("status") != "active":
            continue
        currency = data["currency"]
        row = rows.setdefault(currency, {"active": 0, "canceling": 0, "annual_minor": 0, "plans": {}})
        row["active"] += 1
        row["plans"][plan] = row["plans"].get(plan, 0) + 1
        if data.get("cancel_pending"):
            row["canceling"] += 1
            continue
        annual = data["interval"] == "year"
        amount = data.get("amount", billing.PLANS[plan]["prices"][currency][int(annual)] * 100)
        row["annual_minor"] += amount * (1 if annual else 12)
    return {"mode": billing.mode(), "currencies": rows}
