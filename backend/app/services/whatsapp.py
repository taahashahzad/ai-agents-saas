"""Tenant-scoped WhatsApp connections and idempotent inbound text delivery."""
import hashlib
import hmac
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from time import perf_counter
from types import SimpleNamespace
from uuid import uuid4

from app.services import billing, quotas
from app.core import transactions
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, ServiceUnavailableError
from app.core.security import AuthenticatedUser
from app.schemas.agent import AgentOut, AgentStatus
from app.schemas.business import BusinessRole
from app.services import agent_service, widget_stream
from app.services.evolution_client import EvolutionError
from app.services.guards import require_active_business
from app.services.membership_service import BusinessContext
from app.services.observability import context as telemetry

logger = logging.getLogger(__name__)
INSTANCE_NAME = re.compile(r"wa-[a-f0-9]{32}")
PHONE_JID = re.compile(r"([1-9][0-9]{5,14})(?::[0-9]+)?@s\.whatsapp\.net")
QR = re.compile(r"(?:data:image/png;base64,)?([A-Za-z0-9+/=]{100,150000})")
STATES = {"open": "connected", "connecting": "waiting_for_scan", "close": "disconnected"}


def now():
    return datetime.now(timezone.utc)


def webhook_secret(key, instance):
    return hmac.new(key.encode(), f"whatsapp-webhook:{instance}".encode(), hashlib.sha256).hexdigest()


def _business(db, business_id):
    return db.collection("businesses").document(business_id)


def _integration(db, business_id):
    return _business(db, business_id).collection("integrations").document("whatsapp")


def _instance(db, instance):
    return db.collection("whatsapp_instances").document(instance)


def _digest(*parts):
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()


def _qr(payload):
    if not isinstance(payload, dict):
        return None
    payload = payload.get("qrcode", payload)
    value = payload.get("base64") if isinstance(payload, dict) else None
    match = QR.fullmatch(value) if isinstance(value, str) else None
    return f"data:image/png;base64,{match[1]}" if match else None


def _public(record, enabled=True, *, include_qr=True):
    record = record or {}
    status = record.get("connection_status", "disconnected")
    qr = record.get("qr") if include_qr and record.get("qr_until", now()) > now() else None
    return {"configured": bool(enabled), "exists": bool(record), "agent_id": record.get("agent_id"),
            "connection_status": status, "connected_phone_number": record.get("connected_phone_number"),
            "qr_code": qr if status == "waiting_for_scan" else None}


def _observed(client, instance, record):
    state = client.state(instance)
    status = STATES[state]
    changes = {"connection_status": status, "updated_at": now()}
    if state == "open":
        phone = record.get("connected_phone_number")
        if not phone:
            try:
                phone = client.phone(instance)
            except EvolutionError:
                logger.warning("whatsapp_phone_lookup_failed")
        changes.update(connected_phone_number=phone, qr=None, qr_until=now())
    elif state == "close":
        changes.update(connected_phone_number=None, qr=None, qr_until=now())
    return changes


def status(db, ctx, client):
    ref = _integration(db, ctx.business_id)
    record = ref.get().to_dict()
    if record and billing.enforcing() and not quotas.limits(db, ctx.business.get("owner_id"), None, now())["whatsapp"]:
        return _public(record, client is not None, include_qr=False)
    if not record or not client or ctx.business.get("status") == "archived" or not record.get("active"):
        return _public(record, client is not None, include_qr=ctx.business.get("status") != "archived")
    if record.get("operation_until", now()) > now():
        return _public(record, include_qr=False)
    try:
        observed = _observed(client, record["evolution_instance_name"], record)
    except EvolutionError as exc:
        if exc.status != 404:
            raise ServiceUnavailableError("WhatsApp connection status is temporarily unavailable.") from exc
        observed = {"connection_status": "disconnected", "connected_phone_number": None, "qr": None, "updated_at": now()}
    if record["connection_status"] == "waiting_for_scan" and record.get("qr_until", now()) > now() and observed["connection_status"] == "disconnected" and record.get("qr"):
        return _public(record)

    def reconcile(transaction):
        current = ref.get(transaction=transaction).to_dict()
        business = _business(db, ctx.business_id).get(transaction=transaction).to_dict() or {}
        if business.get("status") != "active":
            return {**current, "qr": None} if current else None
        if not current or current.get("revision") != record.get("revision") or current.get("updated_at") != record.get("updated_at"):
            return current
        if any(current.get(key) != val for key, val in observed.items() if key not in {"updated_at", "qr_until"}):
            transaction.update(ref, observed)
            return {**current, **observed}
        return current

    return _public(transactions.run_in_transaction(db, reconcile))


def manage(db, ctx, client, operation, agent_id=None):
    require_active_business(ctx)
    if agent_id and agent_service.get_agent(db, ctx, agent_id).status != AgentStatus.active:
        raise ConflictError("Choose an active agent for WhatsApp.")
    ref = _integration(db, ctx.business_id)
    revision = uuid4().hex

    def begin(transaction):
        current = ref.get(transaction=transaction).to_dict()
        business = _business(db, ctx.business_id).get(transaction=transaction).to_dict() or {}
        if business.get("status") != "active":
            raise ConflictError("Archived businesses cannot be modified.", code="business_archived")
        if not current and operation != "connect":
            raise NotFoundError("WhatsApp integration not found.")
        if current and current.get("operation_until", now()) > now():
            raise ConflictError("Another WhatsApp connection change is in progress.")
        instance = current["evolution_instance_name"] if current else f"wa-{uuid4().hex}"
        record = {**(current or {}), "provider": "evolution", "business_id": ctx.business_id,
                  "agent_id": agent_id or current["agent_id"], "evolution_instance_name": instance,
                  "created_at": current["created_at"] if current else now(), "updated_at": now(),
                  "revision": revision, "operation_until": now() + timedelta(minutes=2),
                  "active": False, "connection_status": "disconnected", "qr": None, "connected_phone_number": None}
        if operation == "connect":
            # The inventory already counts the saved integration on a reconnect.
            quotas.guard(db, transaction, business.get("owner_id"), "whatsapp", amount=0 if current else 1)
        transaction.set(ref, record)
        if not current:
            transaction.set(_instance(db, instance), {"business_id": ctx.business_id, "provider": "evolution"})
        return record

    record = transactions.run_in_transaction(db, begin)
    instance = record["evolution_instance_name"]
    changes = {}
    failure = None
    try:
        if operation == "delete":
            client.delete(instance)
        elif operation == "disconnect":
            if client.state(instance) != "close":
                client.logout(instance)
        else:
            try:
                remote_state = client.state(instance)
            except EvolutionError as exc:
                if exc.status != 404:
                    raise
                client.create(instance)
                remote_state = "close"
            client.webhook(instance, webhook_secret(client.key, instance))
            if remote_state == "open":
                changes = _observed(client, instance, record)
            else:
                qr = _qr(client.connect(instance))
                changes = {"connection_status": "waiting_for_scan", "qr": qr, "qr_until": now() + timedelta(seconds=45)}
            changes["active"] = True
    except EvolutionError as exc:
        if not (exc.status == 404 and operation in {"disconnect", "delete"}):
            failure = exc
            logger.warning("whatsapp_provider_failed operation=%s provider_status=%s", operation, exc.status)

    def finish(transaction):
        current = ref.get(transaction=transaction).to_dict()
        if not current or current.get("revision") != revision:
            raise ConflictError("WhatsApp connection changed. Refresh and try again.")
        if operation == "delete" and not failure:
            transaction.delete(ref)
            transaction.delete(_instance(db, instance))
            return None
        patch = {**changes, "operation_until": now(), "updated_at": now()}
        transaction.update(ref, patch)
        return {**current, **patch}

    result = transactions.run_in_transaction(db, finish)
    if failure:
        raise ServiceUnavailableError("Evolution API could not complete the connection change. Try again.")
    return _public(result)


def _mapping(db, instance, transaction=None):
    index = _instance(db, instance).get(transaction=transaction).to_dict() or {}
    business_id = index.get("business_id")
    if not business_id:
        return None
    record = _integration(db, business_id).get(transaction=transaction).to_dict()
    if record and record.get("business_id") == business_id and record.get("evolution_instance_name") == instance:
        return record
    return None


def _authorize(db, instance, agent_id=None, transaction=None):
    record = _mapping(db, instance, transaction)
    if not record or not record.get("active") or record.get("connection_status") != "connected":
        raise NotFoundError("WhatsApp connection is unavailable.")
    if agent_id and record.get("agent_id") != agent_id:
        raise NotFoundError("WhatsApp connection changed.")
    business_id = record["business_id"]
    business_ref = _business(db, business_id)
    business = business_ref.get(transaction=transaction).to_dict() or {}
    agent = business_ref.collection("agents").document(record["agent_id"]).get(transaction=transaction).to_dict() or {}
    if (business.get("status") != "active" or agent.get("status") != "active"
            or agent.get("business_id") != business_id or agent.get("agent_id") != record["agent_id"]):
        raise NotFoundError("WhatsApp agent is unavailable.")
    return {"record": record, "business": business, "agent": agent}


def verify_webhook(key, instance, supplied):
    if not (key and INSTANCE_NAME.fullmatch(instance) and isinstance(supplied, str) and len(supplied) == 64
            and supplied.isascii() and hmac.compare_digest(webhook_secret(key, instance), supplied)):
        raise ForbiddenError("The WhatsApp webhook could not be verified.")


def _update_from_webhook(db, client, instance, event, data):
    record = _mapping(db, instance)
    if not record or not record.get("active"):
        return
    business = _business(db, record["business_id"]).get().to_dict() or {}
    if business.get("status") != "active":
        return
    if event == "qrcode.updated":
        qr = _qr(data)
        if not qr or record.get("connection_status") == "connected":
            return
        changes = {"qr": qr, "qr_until": now() + timedelta(seconds=45), "connection_status": "waiting_for_scan"}
    else:
        try:
            changes = _observed(client, instance, record)
        except EvolutionError as exc:
            if exc.status != 404:
                raise ServiceUnavailableError("WhatsApp connection check is temporarily unavailable.") from exc
            changes = {"connection_status": "disconnected", "qr": None, "connected_phone_number": None}
    ref = _integration(db, record["business_id"])

    def update(transaction):
        current = ref.get(transaction=transaction).to_dict() or {}
        if current.get("revision") == record["revision"] and current.get("updated_at") == record["updated_at"]:
            transaction.update(ref, {**changes, "updated_at": now()})

    transactions.run_in_transaction(db, update)


def _customer_text(data):
    key = data.get("key")
    message = data.get("message")
    if not isinstance(key, dict) or key.get("fromMe") is not False or not isinstance(message, dict):
        return None
    jid = key.get("remoteJid")
    if not isinstance(jid, str):
        return None
    if jid.endswith("@lid"):
        jid = key.get("remoteJidAlt")
    match = PHONE_JID.fullmatch(jid) if isinstance(jid, str) else None
    external_id = key.get("id")
    if not match or not isinstance(external_id, str) or not 1 <= len(external_id) <= 200 or "\0" in external_id:
        return None
    extended = message.get("extendedTextMessage")
    text = message.get("conversation") or (extended.get("text") if isinstance(extended, dict) else None)
    if not isinstance(text, str) or not 1 <= len(text.strip()) <= 4000:
        return None
    context = extended.get("contextInfo") if isinstance(extended, dict) else None
    quoted = context.get("stanzaId") if isinstance(context, dict) else None
    stamp = data.get("messageTimestamp")
    timestamp = int(stamp) if isinstance(stamp, (int, str)) and str(stamp).isdigit() and len(str(stamp)) <= 13 else 0
    if timestamp > 10**11:
        timestamp //= 1000
    if timestamp > now().timestamp() + 300:
        timestamp = 0
    return match[1], external_id, text.strip(), quoted if isinstance(quoted, str) else None, timestamp


def _text_reply(event):
    if event.get("type") == "error":
        return event["message"]
    reply = event["answer"]
    if event.get("confirmation"):
        summary = f"\n\n{event['confirmation']['summary']}\n\nReply YES to confirm."
        reply = reply[:max(0, 4096 - len(summary))] + summary
    elif event.get("options"):
        reply += "\n\n" + "\n".join(f"- {item['label']}" for item in event["options"][:8])
    return reply.replace("**", "*")[:4096]


def _deliver(db, client, instance, entry, rag_factory):
    phone, external_id, message, quoted, timestamp = entry
    try:
        binding = _authorize(db, instance)
    except NotFoundError:
        return
    record = binding["record"]
    if phone == record.get("connected_phone_number"):
        return
    agent = AgentOut.model_validate(binding["agent"])
    business_id = record["business_id"]
    conversation_id = _digest(instance, agent.agent_id, phone)[:32]
    conversation_ref = _business(db, business_id).collection("conversations").document(conversation_id)
    event_ref = _instance(db, instance).collection("messages").document(_digest(phone, external_id))
    lease = uuid4().hex

    def claim(transaction):
        fresh = _authorize(db, instance, agent.agent_id, transaction)
        if fresh["record"].get("revision") != record.get("revision"):
            raise NotFoundError("WhatsApp connection changed.")
        event = event_ref.get(transaction=transaction).to_dict() or {}
        conversation = conversation_ref.get(transaction=transaction).to_dict()
        if event and event.get("phase") != "ready":
            return None
        if conversation and (conversation.get("channel"), conversation.get("agent_id"), conversation.get("whatsapp_number")) != (
            "whatsapp", agent.agent_id, phone,
        ):
            raise NotFoundError("WhatsApp conversation unavailable.")
        if conversation and conversation.get("whatsapp_lease_until", now()) > now():
            raise ServiceUnavailableError("Another message for this chat is being processed.")
        lock = {"whatsapp_lease": lease, "whatsapp_lease_until": now() + timedelta(minutes=3)}
        previous = conversation or {}
        stale = timestamp and timestamp < previous.get("whatsapp_last_timestamp", 0)
        if timestamp and not stale:
            lock["whatsapp_last_timestamp"] = timestamp
        outdated = bool(quoted and quoted != previous.get("whatsapp_prompt_id"))
        if quoted:
            telemetry.intelligence("quoted_reply", current=not outdated)
        if conversation:
            transaction.update(conversation_ref, lock)
        else:
            transaction.set(conversation_ref, {**lock, "conversation_id": conversation_id, "business_id": business_id,
                "agent_id": agent.agent_id, "status": "active", "channel": "whatsapp", "whatsapp_instance": instance,
                "whatsapp_number": phone, "created_at": now(), "updated_at": now()})
        transaction.set(event_ref, {**event, "phase": "sending" if event else "processing", "lease": lease, "reply": None,
                                    "created_at": event.get("created_at", now()), "updated_at": now()})
        return (event.get("billable", True), event.get("reply"), stale or outdated, event.get("review_id"))

    try:
        claimed = transactions.run_in_transaction(db, claim)
    except NotFoundError:
        return
    if not claimed:
        return

    def authorize(transaction=None):
        fresh = _authorize(db, instance, agent.agent_id, transaction)
        if fresh["record"].get("revision") != record.get("revision"):
            raise NotFoundError("WhatsApp connection changed.")
        return fresh

    review_id = claimed[3]
    billable = claimed[0] and not (claimed[1] is None and claimed[2])

    def settle(phase, *, reply=None, provider_id=None, release=True):
        def change(transaction):
            saved = event_ref.get(transaction=transaction).to_dict() or {}
            conversation = conversation_ref.get(transaction=transaction).to_dict() or {}
            if saved.get("lease") != lease or conversation.get("whatsapp_lease") != lease:
                raise ConflictError("WhatsApp delivery ownership changed.")
            transaction.update(event_ref, {"phase": phase, "reply": reply, "billable": billable, "review_id": review_id, "provider_message_id": provider_id, "updated_at": now()})
            if release:
                update = {"whatsapp_lease_until": now()}
                if phase == "sent" and not claimed[2]:
                    update["whatsapp_prompt_id"] = provider_id
                    if review_id:
                        update["whatsapp_review_id"] = review_id
                transaction.update(conversation_ref, update)
        transactions.run_in_transaction(db, change)

    try:
        ticket = quotas.reserve(db, binding["business"], whatsapp=True) if billable else None
    except ForbiddenError:
        settle("failed")
        return
    delivered = False
    try:
        reply = claimed[1]
        if reply is None and claimed[2]:
            reply = "That reply refers to an earlier message. Please reply to the latest question."
        if reply is None:
            ctx = BusinessContext(AuthenticatedUser(uid=f"whatsapp-{conversation_id}", email=None),
                                  business_id, binding["business"], BusinessRole.member)
            session = {"agent_id": agent.agent_id, "conversation_id": conversation_id,
                       "deployment_id": instance, "channel": "whatsapp"}
            payload = SimpleNamespace(message=message, choice_id=None, voice_message_id=None, confirmation_id=None)
            telemetry.bind(db=db, business_id=business_id, agent_id=agent.agent_id, conversation_id=conversation_id)
            try:
                end = None
                for line in widget_stream.stream_turn(db, payload, ctx, session, agent, rag_factory, perf_counter(),
                                                      authorize=authorize, render_history=_text_reply):
                    end = json.loads(line)
                if not end or end.get("type") not in {"done", "error"}:
                    settle("failed")
                    return
                if end["type"] == "error":
                    billable = False
                    quotas.finish(ticket, False)
                    ticket = None
                review_id = (end.get("confirmation") or {}).get("id")
                reply = _text_reply(end)
                settle("sending", release=False)
            except Exception:
                settle("failed")
                logger.warning("whatsapp_agent_turn_failed")
                return
        try:
            authorize()
            provider_id = client.send_text(instance, phone, reply)
        except NotFoundError:
            settle("failed")
        except EvolutionError as exc:
            logger.warning("whatsapp_outbound_failed provider_status=%s retryable=%s", exc.status, exc.retryable)
            if exc.retryable:
                settle("ready", reply=reply)
                raise ServiceUnavailableError("WhatsApp delivery is temporarily unavailable.") from exc
            settle("unverified")
        else:
            delivered = True
            settle("sent", provider_id=provider_id)
            logger.info("whatsapp_outbound_confirmed")
    finally:
        quotas.finish(ticket, delivered)


def receive(db, client, instance, payload, rag_factory):
    if payload.get("instance") != instance:
        raise ForbiddenError("The WhatsApp webhook could not be verified.")
    event = str(payload.get("event", "")).lower().replace("_", ".").replace("-", ".")
    data = payload.get("data")
    if event in {"qrcode.updated", "connection.update"} and isinstance(data, dict):
        return _update_from_webhook(db, client, instance, event, data)
    if event != "messages.upsert" or payload.get("type") == "append":
        return
    entries = [entry for row in (data if isinstance(data, list) else [data])
               if isinstance(row, dict) and row.get("type") != "append" and (entry := _customer_text(row))]
    if all(entry[-1] for entry in entries):
        entries.sort(key=lambda entry: entry[-1])
    for entry in entries:
        _deliver(db, client, instance, entry, rag_factory)
