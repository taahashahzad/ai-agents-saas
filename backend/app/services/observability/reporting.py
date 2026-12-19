"""Read models for the platform dashboard. Date windows are inclusive UTC calendar days."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from math import ceil
from time import monotonic

from google.cloud.firestore import Client
from google.cloud.firestore_v1.base_query import FieldFilter

from app.core.errors import BadRequestError, NotFoundError
from .store import DAILY, LATENCY_BOUNDS, TRACES, USAGE, FEEDBACK

_MAX_ROLLUPS = 32_000
SETTINGS = "platform_observability_settings"
EVALUATIONS = "platform_rag_evaluations"


@dataclass(frozen=True)
class Window:
    start: date
    end: date

    @classmethod
    def build(cls, start=None, end=None):
        today = datetime.now(UTC).date()
        end = end or today
        start = start or end - timedelta(days=6)
        if start > end or (end - start).days >= 90 or end > today:
            raise BadRequestError("Choose a valid UTC date range of at most 90 days.", code="invalid_admin_range")
        return cls(start, end)

    def bounds(self):
        return datetime.combine(self.start, datetime.min.time(), UTC), (
            datetime.combine(self.end, datetime.min.time(), UTC) + timedelta(days=1)
        )

    def days(self):
        return (self.start + timedelta(days=i) for i in range((self.end - self.start).days + 1))


def _where(query, field, value, op="=="):
    return query.where(filter=FieldFilter(field, op, value))


def _range(query, field, window):
    start, end = window.bounds()
    return _where(_where(query, field, start, ">="), field, end, "<")


def _count(query):
    return query.count().get()[0][0].value


def _admin_limit(message):
    raise BadRequestError(message, code="admin_report_too_large")


@lru_cache(maxsize=24)
def _daily(db, window, scope, business, interval):
    query = _range(_where(db.collection(DAILY), "scope", scope), "day", window)
    if business:
        query = _where(query, "business_id", business)
    rows = [snap.to_dict() for snap in query.limit(_MAX_ROLLUPS + 1).stream()]
    if len(rows) > _MAX_ROLLUPS:
        _admin_limit("This report has too many rollup rows. Choose a shorter date range or a business.")
    return rows


def daily(db, window, scope, business=None):
    if isinstance(db, Client):
        return _daily(db, window, scope, business, int(monotonic() / 15))
    return _daily.__wrapped__(db, window, scope, business, None)


def _ratio(numerator, denominator):
    return round(numerator / denominator, 3) if denominator else None


def _cost(c, namespace="", count_name="priced_calls"):
    if not c[count_name]:
        return None
    return c[namespace + "cost_nanos"] / 1_000_000_000


def _percentile(c, metric, p):
    n = c[metric + "_count"]
    if not n:
        return None
    target = ceil(n * p)
    count = 0
    for index, bound in enumerate(LATENCY_BOUNDS):
        count += c[f"{metric}_bucket_{index}"]
        if count >= target:
            return bound
    return None


def _average(c, name):
    return _ratio(c[name + "_sum"], c[name + "_count"])


def summary(metrics, *, last_activity=0):
    c = Counter(metrics)
    requests = c["ai_requests"]
    first_token = _average(c, "first_token_ms")
    return {
        "traces": c["traces"], "failed_traces": c["failed_traces"],
        "requests": requests, "successes": requests - c["failed_requests"], "failures": c["failed_requests"],
        "provider_calls": c["provider_calls"], "provider_failures": c["provider_failures"],
        "generation_usage_calls": c["generation_usage_calls"], "embedding_usage_calls": c["embedding_usage_calls"],
        "usage_missing": c["usage_missing"], "unpriced_calls": c["unpriced_calls"],
        "input_tokens": c["input_tokens"], "output_tokens": c["output_tokens"],
        "embedding_tokens": c["embedding_tokens"], "cached_input_tokens": (
            c["cached_input_tokens"] if c["cached_metadata_calls"] else None),
        "total_tokens": c["total_tokens"],
        "estimated_cost_usd": _cost(c, "estimated_"),
        "embedding_cost_usd": _cost(c, "embedding_", "priced_embedding_calls"),
        "generation_cost_usd": _cost(c, "generation_", "priced_generation_calls"),
        "cost_per_request_usd": (c["ai_cost_nanos"] / (1_000_000_000 * requests)
                                 if c["ai_priced_calls"] and requests else None),
        "average_latency_ms": _average(c, "latency_ms"),
        "median_latency_ms": _percentile(c, "latency_ms", .5),
        "p95_latency_ms": _percentile(c, "latency_ms", .95),
        "average_first_token_ms": first_token,
        "average_embedding_ms": _average(c, "embedding_ms"),
        "average_generation_ms": _average(c, "generation_ms"),
        "average_retrieval_ms": _average(c, "retrieval_ms"),
        "median_retrieval_ms": _percentile(c, "retrieval_ms", .5),
        "p95_retrieval_ms": _percentile(c, "retrieval_ms", .95),
        "error_rate": c["failed_requests"] / requests if requests else None,
        "retrievals": c["retrievals"], "completed_retrievals": c["retrievals_completed"],
        "retrieval_failures": c["retrieval_failures"], "empty_retrievals": c["empty_retrievals"],
        "empty_retrieval_rate": _ratio(c["empty_retrievals"], c["retrievals_completed"]),
        "average_chunks": _ratio(c["chunks"], c["retrievals_completed"]),
        "intelligence": {
            "classified_turns": c["intelligence_intent"],
            "completed_turns": c["intelligence_turn_completed"],
            "turn_completion_rate": _ratio(c["intelligence_turn_completed"], c["conversation_turn_requests"]),
            "grounding_fallback_rate": _ratio(c["intelligence_grounding_fallback"], c["intelligence_intent"]),
            "grounding_fallbacks": c["intelligence_grounding_fallback"],
            "successful_tool_preparations": c["intelligence_tool_success"],
            "failed_tool_preparations": (
                c["intelligence_tool_failure"] + c["intelligence_tool_validation_failed"]
                + c["intelligence_tool_failed"] + c["intelligence_tool_timeout"] + c["intelligence_tool_rejected"]
            ),
            "pending_confirmations": c["intelligence_pending_confirmation"],
            "duplicate_confirmations": c["intelligence_duplicate_confirmation"],
            "intents": {key.removeprefix("intent_"): value for key, value in c.items() if key.startswith("intent_")},
        },
        "similarity_distribution": [
            {"from": round(-1 + idx * .2, 1), "to": round(-1 + (idx + 1) * .2, 1),
             "count": c[f"similarity_bucket_{idx}"]} for idx in range(10)
        ],
        "last_activity": datetime.fromtimestamp(last_activity / 1000, UTC) if last_activity else None,
    }


def _sum(rows):
    total = Counter()
    for row in rows:
        total.update(row["metrics"])
    return total


def _group(rows, key=lambda row: row["key"]):
    groups = defaultdict(Counter)
    last = Counter()
    for row in rows:
        identifier = key(row)
        groups[identifier].update(row["metrics"])
        last[identifier] = max(last[identifier], row.get("last_activity_epoch", 0))
    return groups, last


def _timeline(rows, window):
    groups, _ = _group(rows, lambda row: row["day"].date())
    return [{"date": day, **summary(groups[day])} for day in window.days()]


def monthly(rows):
    groups, _ = _group(rows, lambda row: row["day"].strftime("%Y-%m"))
    return [{"month": month, **summary(groups[month])} for month in sorted(groups)]


def grouped(db, window, scope, business=None):
    groups, last = _group(daily(db, window, scope, business),
                          lambda row: (row.get("business_id"), row["key"]) if scope == "agent" else row["key"])
    items = []
    for key, counts in groups.items():
        item = {"key": key[1], "business_id": key[0]} if scope == "agent" else {"key": key}
        items.append({**item, **summary(counts, last_activity=last[key])})
    return sorted(items, key=lambda row: (-row["provider_calls"], -row["requests"], row["key"]))


def series(db, window, business=None, agent=None):
    scope = "agent" if agent else ("business" if business else "platform")
    rows = daily(db, window, scope, business)
    if agent:
        rows = [row for row in rows if row["key"] == agent]
    total = _sum(rows)
    last = max((row.get("last_activity_epoch", 0) for row in rows), default=0)
    return {"totals": summary(total, last_activity=last), "daily": _timeline(rows, window),
            "monthly": monthly(rows), "start": window.start, "end": window.end,
            "has_telemetry": bool(rows)}


@lru_cache(maxsize=8)
def _inventory(db, name, interval):
    if name == "businesses":
        query = db.collection(name)
        if isinstance(db, Client):
            query = query.select(("name", "owner_id", "status", "business_type", "created_at"))
        return [{**_business(snap.to_dict()), "id": snap.id} for snap in query.stream()]
    if name == "agents":
        query = db.collection_group("agents")
        if isinstance(db, Client):
            query = query.select(("name", "status", "agent_type", "created_at"))
        return [{"id": snap.id, "business_id": snap.reference.parent.parent.id,
                 **_agent(snap.to_dict())} for snap in query.stream()]
    raise ValueError("Unknown inventory.")


def inventory(db, name):
    if isinstance(db, Client):
        return _inventory(db, name, int(monotonic() / 45))
    return _inventory.__wrapped__(db, name, None)


def _business(data):
    return {key: data.get(key) for key in ("name", "owner_id", "status", "business_type", "created_at")}


def _agent(data):
    return {key: data.get(key) for key in ("name", "status", "agent_type", "created_at")}


def get_business(db, business):
    ref = db.collection("businesses").document(business)
    snap = ref.get()
    if not snap.exists:
        raise NotFoundError("Business not found.", code="admin_business_missing")
    return ref, {"id": business, **_business(snap.to_dict())}


def business_counts(db, window):
    ref = db.collection("businesses")
    businesses = inventory(db, "businesses")
    active = {row["id"] for row in businesses if row["status"] == "active"}
    active_agents = {row["business_id"] for row in inventory(db, "agents") if row["status"] == "active"}
    return {
        "businesses": len(businesses), "active_businesses": len(active),
        "archived_businesses": sum(b["status"] == "archived" for b in businesses),
        "created_businesses": _count(_range(ref, "created_at", window)), "users": _count(db.collection("users")),
        "memberships": _count(db.collection_group("members")),
        "businesses_with_active_agents": len(active & active_agents),
    }


def _page(rows, page, limit):
    offset = (page - 1) * limit
    return {"items": rows[offset:offset + limit], "page": page, "limit": limit, "total": len(rows)}


def _matches(value, *fields):
    return any(value in str(field or "").casefold() for field in fields)


def _sort(rows, field, ascending=False):
    # Stable tie order and consistent placement when telemetry is missing.
    known = [row for row in rows if row.get(field) is not None]
    unknown = [row for row in rows if row.get(field) is None]
    return sorted(known, key=lambda row: row[field], reverse=not ascending) + unknown


def _person(uid, profile):
    return {"uid": uid, "name": profile.get("display_name"), "email": profile.get("email")}


def businesses(db, window, page, limit, search, status, order):
    rows = inventory(db, "businesses")
    usage = {row["key"]: row for row in grouped(db, window, "business")}
    agents = Counter(row["business_id"] for row in inventory(db, "agents"))
    filtered = [
        {**usage.get(row["id"], summary({})), **row, "agent_count": agents[row["id"]]}
        for row in rows
        if (not status or status == row["status"]) and _matches(search.casefold(), row["id"], row["name"])
    ]
    result = _page(_sort(filtered, order, ascending=order == "name"), page, limit)
    people = {snap.id: snap.to_dict() for snap in db.get_all([
        db.collection("users").document(uid)
        for uid in {row["owner_id"] for row in result["items"] if row["owner_id"]}
    ]) if snap.exists} if result["items"] else {}
    for row in result["items"]:
        ref = db.collection("businesses").document(row["id"])
        row["owner"] = _person(row["owner_id"], people.get(row["owner_id"], {}))
        row["conversation_count"] = _count(ref.collection("conversations"))
    return result


def business_detail(db, business, page=1, limit=25):
    ref, data = get_business(db, business)
    members_query = ref.collection("members").order_by("__name__")
    members = []
    # Firestore offset is limited to a single business's membership drill-down.
    if isinstance(db, Client):
        member_snaps = members_query.offset((page - 1) * limit).limit(limit).stream()
    else:
        member_snaps = list(members_query.stream())[(page - 1) * limit:page * limit]
    for snap in member_snaps:
        row = snap.to_dict()
        members.append({"uid": snap.id, **{key: row.get(key) for key in ("role", "email", "joined_at")}})
    owner_snap = db.collection("users").document(data["owner_id"]).get() if data["owner_id"] else None
    owner = _person(data["owner_id"], owner_snap.to_dict() if owner_snap and owner_snap.exists else {})
    return {**data, "owner": owner,
            "members": {"items": members, "page": page, "limit": limit, "total": _count(members_query)},
            "agent_count": _count(ref.collection("agents")),
            "conversation_count": _count(ref.collection("conversations"))}


def agent_table(db, window, business, page, limit, search, status, order):
    if business:
        ref, data = get_business(db, business)
        candidates = [{"id": snap.id, "business_id": business, **_agent(snap.to_dict())}
                      for snap in ref.collection("agents").stream()]
        names = {business: data["name"]}
    else:
        candidates = inventory(db, "agents")
        names = {row["id"]: row["name"] for row in inventory(db, "businesses")}
    usage = {(row["business_id"], row["key"]): row for row in grouped(db, window, "agent", business)}
    rows = [
        {**usage.get((row["business_id"], row["id"]), summary({})), **row,
         "business_name": names.get(row["business_id"])}
        for row in candidates
        if (not status or row["status"] == status)
        and _matches(search.casefold(), row["id"], row["name"], names.get(row["business_id"]))
    ]
    result = _page(_sort(rows, order, ascending=order == "name"), page, limit)
    for row in result["items"]:
        ref = db.collection("businesses").document(row["business_id"]).collection("conversations")
        row["conversation_count"] = _count(_where(ref, "agent_id", row["id"]))
    return result


def _optional_rows(db, collection, window, business, agent=None):
    query = _range(db.collection(collection), "occurred_at", window)
    if business:
        query = _where(query, "business_id", business)
    rows = [snap.to_dict() for snap in query.limit(2001).stream()]
    if len(rows) > 2000:
        _admin_limit("Choose a shorter date range to see feedback or evaluations.")
    return [row for row in rows if not agent or row.get("agent_id") == agent]


def _feedback(db, window, business, agent=None):
    feedback = Counter(row.get("rating") for row in _optional_rows(db, FEEDBACK, window, business, agent))
    return {"up": feedback["up"], "down": feedback["down"]}


def rag_report(db, window, business=None):
    response = series(db, window, business)
    groups, _ = _group(daily(db, window, "source", business), lambda row: (row["business_id"], row["key"]))
    error_groups, _ = _group(daily(db, window, "error", business))
    evaluation_fields = ("recall_at_k", "precision_at_k", "ndcg_at_k", "answer_correctness",
                         "groundedness", "retrieval_relevance")
    evaluations = _optional_rows(db, EVALUATIONS, window, business)
    response.update({
        "sources": [{"key": key, "business_id": tenant, "hits": counter["hits"]}
                    for (tenant, key), counter in sorted(groups.items(),
                        key=lambda item: (-item[1]["hits"], item[0][1]))[:100]],
        "indexing_failures": sum(counts["errors"] for key, counts in error_groups.items()
                                 if key.startswith("document_indexing:")),
        "by_business": [row for row in grouped(db, window, "business", business) if row["retrievals"]],
        "by_agent": [row for row in grouped(db, window, "agent", business) if row["retrievals"]],
        "feedback": _feedback(db, window, business),
        "evaluation": {name: _ratio(sum(values), len(values)) for name in evaluation_fields
                       if (values := [row[name] for row in evaluations if type(row.get(name)) in (float, int)
                                      and 0 <= row[name] <= 1])},
        "evaluation_count": len(evaluations),
    })
    return response


def business_analytics(db, business, window):
    get_business(db, business)
    result = rag_report(db, window, business)
    conversations, _ = _group(daily(db, window, "conversation", business))
    total = _sum(daily(db, window, "business", business))
    result["observed_conversations"] = len(conversations)
    result["cost_per_conversation_usd"] = (
        total["conversation_cost_nanos"] / (1_000_000_000 * len(conversations))
        if total["conversation_priced_calls"] and conversations else None)
    result["agents"] = grouped(db, window, "agent", business)
    result["top_agent"] = max((row for row in result["agents"] if row["requests"]),
                              key=lambda row: row["requests"], default=None)
    return result


def request_page(db, window, business, limit, cursor, flag=None):
    ref = db.collection(TRACES)
    query = _range(ref, "occurred_at", window).order_by("occurred_at", direction="DESCENDING").order_by(
        "__name__", direction="DESCENDING")
    if business:
        query = _where(query, "business_id", business)
    if flag:
        query = _where(query, flag, True)
    if cursor:
        snap = ref.document(cursor).get()
        data = snap.to_dict() if snap.exists else {}
        start, end = window.bounds()
        if (not data or not start <= data["occurred_at"] < end or (business and data["business_id"] != business)
                or (flag and not data.get(flag))):
            raise BadRequestError("The request cursor does not match these filters.", code="invalid_admin_cursor")
        query = query.start_after(snap)
    snaps = list(query.limit(limit + 1).stream())
    exposed = ("request_id", "business_id", "agent_id", "conversation_id", "deployment_id",
               "channel", "occurred_at", "success", "http_status", "latency_ms", "errors", "has_rag",
               "provider_call_count")
    items = []
    for snap in snaps[:limit]:
        row = snap.to_dict()
        items.append({**{key: row.get(key) for key in exposed}, "totals": summary(row["totals"])})
    return {"items": items, "next_cursor": snaps[limit - 1].id if len(snaps) > limit else None}


def request_detail(db, request_id, business, usage_page=1, limit=50):
    snap = db.collection(TRACES).document(request_id).get()
    data = snap.to_dict() if snap.exists else None
    if not data or (business and data.get("business_id") != business):
        raise NotFoundError("Request trace not found.", code="admin_request_missing")
    usage = _where(db.collection(USAGE), "request_id", request_id).order_by("sequence")
    if isinstance(db, Client):
        ops = usage.offset((usage_page - 1) * limit).limit(limit).stream()
    else:
        ops = list(usage.stream())[(usage_page - 1) * limit:usage_page * limit]
    feedback = _where(db.collection(FEEDBACK), "request_id", request_id).stream()
    data["totals"] = summary(data["totals"])
    count = Counter(row.to_dict().get("rating") for row in feedback
                    if row.to_dict().get("business_id") == data["business_id"])
    return {**data, "usage": {"items": [row.to_dict() for row in ops], "page": usage_page, "limit": limit,
                              "total": data["provider_call_count"]},
            "feedback": {"up": count["up"], "down": count["down"]}}


def errors(db, window, business=None):
    rows = daily(db, window, "error", business)
    groups, _ = _group(rows, lambda row: (row.get("business_id"), row["key"]))
    agents, _ = _group(daily(db, window, "agent_error", business),
                       lambda row: (row["business_id"], row["key"]))

    def unpack(group, agent=False):
        output = []
        for (business_id, key), values in group.items():
            agent_id, error = key.split(":", 1) if agent else (None, key)
            kind, operation = error.split(":", 1)
            output.append({"business_id": business_id, "agent_id": agent_id, "category": kind,
                           "operation": operation, "count": values["errors"]})
        return sorted(output, key=lambda row: (-row["count"], row["category"]))

    trend, _ = _group(rows, lambda row: row["day"].date())
    return {"groups": unpack(groups), "by_agent": unpack(agents, agent=True),
            "daily": [{"date": day, "errors": trend[day]["errors"]} for day in window.days()]}
