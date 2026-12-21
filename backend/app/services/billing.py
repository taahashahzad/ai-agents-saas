"""Owner-scoped Polar sandbox subscriptions. No production endpoint or live token fallback."""
import json
import os
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urlsplit
from uuid import uuid4

import httpx
from google.cloud.firestore_v1.base_query import FieldFilter

from app.core import transactions
from app.core.errors import BadGatewayError, ConflictError, ServiceUnavailableError

API = "https://sandbox-api.polar.sh/v1"
ACCOUNTS = "polar_sandbox_accounts"
FIELDS = ("replies", "agents", "businesses", "members", "storage_mb", "websites", "whatsapp", "voice_minutes")


def _plan(usd, pkr, *limits):
    return {"prices": {"usd": usd, "pkr": pkr}, "limits": dict(zip(FIELDS, limits, strict=True))}


PLANS = {
    "free": _plan([0, 0], [0, 0], 50, 1, 1, 1, 5, 1, 0, 0),
    "starter": _plan([15, 150], [2999, 29990], 1000, 2, 1, 2, 50, 2, 1, 30),
    "pro": _plan([39, 390], [7999, 79990], 5000, 5, 3, 5, 250, 5, 2, 150),
    "business": _plan([99, 990], [19999, 199990], 15000, 15, 10, 15, 1024, 15, 5, 500),
}
PRODUCT_KEYS = {
    f"{plan}_{interval}_{currency}": (plan, interval, currency, prices[index] * 100)
    for plan, details in PLANS.items() if plan != "free"
    for currency, prices in details["prices"].items()
    for index, interval in enumerate(("month", "year"))
}


def products():
    try:
        mapping = json.loads(os.getenv("POLAR_SANDBOX_PRODUCTS") or "{}")
        if (isinstance(mapping, dict) and mapping.keys() <= PRODUCT_KEYS.keys()
                and all(isinstance(v, str) and v.strip() for v in mapping.values())
                and len(set(mapping.values())) == len(mapping)):
            return mapping
    except ValueError:
        pass
    raise ServiceUnavailableError("Check the Polar sandbox product mapping.")


def configured():
    return all(os.getenv("POLAR_SANDBOX_" + key, "").strip() for key in ("TOKEN", "WEBHOOK_SECRET", "ORIGIN"))


def origin():
    value = os.getenv("POLAR_SANDBOX_ORIGIN", "").strip().rstrip("/")
    url = urlsplit(value)
    if not configured() or not url.hostname or url.path or url.query or url.fragment or url.username or not (
        url.scheme == "https" or (url.scheme == "http" and url.hostname in {"localhost", "127.0.0.1"})
    ):
        raise ServiceUnavailableError("Polar sandbox is not configured.")
    return value + "/billing"


def polar(method, path, body=None, *, missing_ok=False):
    token = os.environ["POLAR_SANDBOX_TOKEN"].strip()
    try:
        response = httpx.request(method, API + path, headers={"Authorization": "Bearer " + token},
                                 json=body, timeout=8)
        if missing_ok and response.status_code == 404:
            return None
        response.raise_for_status()
        data = response.json()
        if isinstance(data, dict):
            return data
    except (httpx.HTTPError, ValueError):
        pass
    raise BadGatewayError("Polar sandbox request failed. Check the integration or try again.")


def now():
    return datetime.now(timezone.utc)


def account(db, uid):
    return db.collection(ACCOUNTS).document(uid)


def sync(db, uid):
    """Read current state instead of applying potentially stale or repeated webhook payloads."""
    origin()
    started = now()
    state = polar("GET", "/customers/external/" + quote(uid, safe="") + "/state", missing_ok=True)
    if state is not None and (state.get("external_id") != uid or not isinstance(state.get("active_subscriptions"), list)):
        raise BadGatewayError("Could not match the Polar customer.")
    subscriptions = state["active_subscriptions"] if state else []
    summary = {"plan": "free", "customer": bool(state), "checked_at": started}
    mapping = {v: PRODUCT_KEYS[k] for k, v in products().items()}
    if subscriptions:
        if len(subscriptions) != 1 or subscriptions[0].get("product_id") not in mapping:
            raise ConflictError("Review duplicate or unmapped subscriptions in Polar before continuing.")
        sub = subscriptions[0]
        plan, interval, currency, amount = mapping[sub["product_id"]]
        if (sub.get("recurring_interval"), sub.get("currency"), sub.get("amount")) != (interval, currency, amount):
            raise ConflictError("The Polar subscription does not match the configured price.")
        if sub.get("status") not in ("active", "trialing"):
            raise ConflictError("Check your subscription status in Polar.")
        summary.update(plan=plan, interval=interval, currency=currency, status=sub["status"],
                       period_end=sub.get("current_period_end"), cancel_pending=sub.get("cancel_at_period_end", False))

    ref = account(db, uid)

    def save(tx):
        previous = ref.get(transaction=tx).to_dict() or {}
        if previous.get("checked_at") and previous["checked_at"] > started:
            return previous
        tx.set(ref, summary)
        return summary
    return transactions.run_in_transaction(db, save)


def usage(db, uid):
    owned = db.collection("businesses").where(filter=FieldFilter("owner_id", "==", uid))
    counts = {"businesses": 0, "agents": 0, "websites": 0}
    members = {uid}
    for business in owned.stream():
        if business.to_dict().get("status") == "archived":
            continue
        counts["businesses"] += 1
        counts["agents"] += sum(1 for _ in business.reference.collection("agents").stream())
        members.update(m.id for m in business.reference.collection("members").stream())
        sites = db.collection("website_deployments").where(filter=FieldFilter("business_id", "==", business.id))
        counts["websites"] += sum(1 for _ in sites.stream())
    return {**counts, "members": len(members)}


def hosted_url(value):
    url = urlsplit(value or "")
    if url.scheme != "https" or url.hostname not in {"sandbox.polar.sh", "polar.sh"} or url.username:
        raise BadGatewayError("Polar did not return a valid hosted URL.")
    return {"url": value}


def checkout(db, user, key):
    back = origin()
    product = products().get(key)
    if not product:
        raise ServiceUnavailableError("This sandbox price has not been configured.")
    if sync(db, user.uid)["plan"] != "free":
        raise ConflictError("Manage your existing subscription in the customer portal.")
    ref = db.collection("polar_sandbox_checkouts").document(user.uid)
    nonce = uuid4().hex

    def reserve(tx):
        old = ref.get(transaction=tx).to_dict() or {}
        if old.get("until") and old["until"] > now():
            if old.get("key") == key and old.get("checkout_id"):
                return old["checkout_id"]
            raise ConflictError("A checkout is already in progress. Finish it or wait for it to expire.")
        tx.set(ref, {"key": key, "nonce": nonce, "until": now() + timedelta(seconds=60)})
        return None

    existing = transactions.run_in_transaction(db, reserve)
    _, _, currency, amount = PRODUCT_KEYS[key]
    if existing:
        session = polar("GET", "/checkouts/" + quote(existing, safe=""))
        if session.get("status") != "open":
            raise ConflictError("Checkout is no longer open. Refresh your billing status.")
    else:
        session = polar("POST", "/checkouts/", {
            "products": [product], "currency": currency, "external_customer_id": user.uid,
            "customer_email": user.email, "allow_discount_codes": True, "allow_trial": False,
            "success_url": back + "?checkout=success", "return_url": back,
        })
    if (session.get("product_id"), session.get("amount"), session.get("currency"),
            session.get("external_customer_id")) != (product, amount, currency, user.uid):
        raise BadGatewayError("Polar checkout does not match the selected product, price or customer.")
    if existing and not session.get("allow_discount_codes"):
        # Sessions created before coupon support retain their original settings.
        session = polar("PATCH", "/checkouts/" + quote(existing, safe=""), {"allow_discount_codes": True})
        if not session.get("allow_discount_codes"):
            raise BadGatewayError("Polar could not enable discount codes for this checkout.")
    result = hosted_url(session.get("url"))
    if not existing:
        try:
            until = datetime.fromisoformat(session["expires_at"].replace("Z", "+00:00"))
            checkout_id = session["id"]
        except (KeyError, ValueError, AttributeError):
            raise BadGatewayError("Invalid Polar checkout response.") from None

        def finish(tx):
            if (ref.get(transaction=tx).to_dict() or {}).get("nonce") != nonce:
                raise ConflictError("Checkout changed. Refresh your billing status.")
            tx.set(ref, {"key": key, "checkout_id": checkout_id, "until": until})
        transactions.run_in_transaction(db, finish)
    return result
