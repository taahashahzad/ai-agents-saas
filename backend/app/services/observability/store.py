"""Atomic trace and daily rollup writes, kept off the response path."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import logging
from threading import BoundedSemaphore, Lock

from google.api_core.exceptions import AlreadyExists
from google.cloud.firestore import Increment, Maximum, SERVER_TIMESTAMP

from .pricing import estimate

logger = logging.getLogger(__name__)
TRACES = "platform_request_traces"
USAGE = "platform_usage_events"
DAILY = "platform_telemetry_daily"
FEEDBACK = "platform_request_feedback"
LATENCY_BOUNDS = (10, 25, 50, 100, 200, 350, 500, 750, 1000, 1500, 2000, 3000, 5000,
                  7500, 10000, 15000, 20000, 30000, 45000, 60000, 90000, 120000, 240000, 480000)
AI_CHANNELS = {"agent_chat", "widget_chat", "widget_stream", "widget_voice_chat", "rag_query"}
_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="platform-telemetry")
_pending = BoundedSemaphore(256)
_writer_health = Counter()
_health_lock = Lock()


def _health(key, amount=1):
    with _health_lock:
        _writer_health[key] += amount


def writer_health():
    with _health_lock:
        return {key: _writer_health[key] for key in ("pending", "failed", "dropped")}


def _duration(counter, name, value, distribution=False):
    if value is None:
        return
    counter[name + "_count"] += 1
    counter[name + "_sum"] += value
    if distribution:
        bucket = next((i for i, bound in enumerate(LATENCY_BOUNDS) if value <= bound), len(LATENCY_BOUNDS))
        counter[f"{name}_bucket_{bucket}"] += 1


def usage_counts(op):
    counts = Counter(provider_calls=1, provider_failures=int(not op["success"]),
                     usage_missing=int(not op["usage_available"]), unpriced_calls=int(
                         op["usage_available"] and op["estimated_cost_nanos"] is None))
    embedding = op["operation"].endswith("_embedding")
    if op["total_tokens"] is not None:
        counts["total_tokens"] = op["total_tokens"]
    elif op["usage_available"]:
        counts["total_tokens"] = op["input_tokens"] + (op["output_tokens"] or 0)
    if embedding:
        counts["embedding_usage_calls"] = int(op["usage_available"])
        counts["embedding_tokens"] = op["input_tokens"] or 0
        _duration(counts, "embedding_ms", op["duration_ms"])
    else:
        counts["generation_usage_calls"] = int(op["usage_available"])
        counts.update({"input_tokens": op["input_tokens"] or 0, "output_tokens": op["output_tokens"] or 0,
                       "cached_input_tokens": op["cached_input_tokens"] or 0,
                       "cached_metadata_calls": int(op["cached_input_tokens"] is not None)})
        _duration(counts, "generation_ms", op["duration_ms"])
        _duration(counts, "first_token_ms", op["first_token_ms"])
    if op["estimated_cost_nanos"] is not None:
        counts["priced_calls"] += 1
        counts["priced_embedding_calls" if embedding else "priced_generation_calls"] += 1
        counts["estimated_cost_nanos"] += op["estimated_cost_nanos"]
        counts["embedding_cost_nanos" if embedding else "generation_cost_nanos"] += op["estimated_cost_nanos"]
    return counts


def _trace_counts(trace, latency):
    counts = Counter(traces=1, failed_traces=int(trace.failed))
    if trace.channel in AI_CHANNELS:
        counts.update(ai_requests=1, failed_requests=int(trace.failed))
        _duration(counts, "latency_ms", latency, distribution=True)
    if trace.channel in {"agent_chat", "widget_chat", "widget_stream", "widget_voice_chat"}:
        counts["conversation_turn_requests"] += 1
    for event in trace.intelligence:
        decision = event["decision"]
        counts["intelligence_" + decision] += 1
        if decision == "intent":
            for intent in event["intents"]:
                counts["intent_" + intent] += 1
        if decision == "workflow_transition":
            counts["workflow_" + event["phase"]] += 1
            if event.get("repeated"):
                counts["workflow_repeated_question"] += 1
        if decision == "tool_prepared":
            _duration(counts, "tool_ms", event.get("duration_ms", 0))
            counts["intelligence_tool_success" if event["success"] else "intelligence_tool_failure"] += 1
        if decision == "turn_completed" and event.get("pending_confirmation"):
            counts["intelligence_pending_confirmation"] += 1
    for result in trace.retrievals:
        counts["retrievals"] += 1
        counts["retrieval_failures"] += int(not result["complete"])
        _duration(counts, "retrieval_ms", result["retrieval_ms"], distribution=True)
        if result["complete"]:
            counts["retrievals_completed"] += 1
            counts["chunks"] += result["chunk_count"]
            counts["empty_retrievals"] += int(result["empty"])
        for hit in result["hits"]:
            if hit["score"] is not None:
                score_bucket = max(0, min(9, int((hit["score"] + 1) * 5)))
                counts[f"similarity_bucket_{score_bucket}"] += 1
    return counts


def _hash(*parts):
    return sha256(repr(parts).encode()).hexdigest()[:40]


def _rollups(trace, tally, operations):
    business = trace.identity["business_id"]
    agent = trace.identity["agent_id"]
    scopes = defaultdict(Counter)
    scopes[("platform", None, "all")].update(tally)
    if business:
        scopes[("business", business, business)].update(tally)
    if business and agent:
        scopes[("agent", business, agent)].update(tally)
    if business and trace.identity["conversation_id"]:
        scopes[("conversation", business, trace.identity["conversation_id"])].update({"seen": 1})
    for op in operations:
        counts = usage_counts(op)
        scopes[("model", business, op["model"])].update(counts)
        scopes[("operation", business, op["operation"])].update(counts)
    for error in trace.errors:
        key = error["category"] + ":" + error["operation"]
        scopes[("error", business, key)].update({"errors": 1})
        if agent:
            scopes[("agent_error", business, agent + ":" + key)].update({"errors": 1})
    for result in trace.retrievals:
        for hit in result["hits"]:
            source = hit["document_id"] or hit["knowledge_entry_id"]
            if source:
                key = ("document:" if hit["document_id"] else "knowledge:") + source
                scopes[("source", business, key)].update({"hits": 1})
    return scopes


def persist(db, trace, latency, retention_days):
    day = trace.occurred_at.date()
    expires_at = trace.occurred_at + timedelta(days=retention_days)
    stamp = {"timestamp": SERVER_TIMESTAMP, "occurred_at": trace.occurred_at, "expires_at": expires_at}
    tally = _trace_counts(trace, latency)
    operations = []
    for index, original in enumerate(trace.operations):
        op = original.copy()
        try:
            op["estimated_cost_nanos"], op["pricing"] = estimate(op, day)
        except (ValueError, TypeError, ArithmeticError):
            logger.error("platform_pricing_configuration_invalid")
            op["estimated_cost_nanos"], op["pricing"] = None, None
        tally.update(usage_counts(op))
        operations.append({
            **op, **trace.identity, **stamp, "request_id": trace.id, "sequence": index,
            "usage_id": f"{trace.id}-{index:06d}",
        })
    if trace.channel in AI_CHANNELS:
        tally["ai_cost_nanos"] = tally["estimated_cost_nanos"]
        tally["ai_priced_calls"] = tally["priced_calls"]
    if trace.identity["conversation_id"]:
        tally["conversation_cost_nanos"] = tally["estimated_cost_nanos"]
        tally["conversation_priced_calls"] = tally["priced_calls"]
    scopes = _rollups(trace, tally, operations)
    trace_ref = db.collection(TRACES).document(trace.id)
    batch = db.batch()
    batch.create(trace_ref, {
        **trace.identity, **stamp, "request_id": trace.id, "channel": trace.channel,
        "success": not trace.failed, "http_status": trace.http_status, "latency_ms": latency,
        "has_rag": bool(trace.retrievals), "has_errors": bool(trace.errors),
        "stages": sorted(trace.stages, key=lambda stage: stage["offset_ms"]),
        "errors": trace.errors, "retrievals": trace.retrievals,
        "intelligence": trace.intelligence,
        "context_tokens": trace.context_tokens, "context_supplied": trace.context_supplied,
        "answer_used_context": None, "provider_call_count": len(operations), "totals": dict(tally),
    })
    for (scope, business, key), metrics in scopes.items():
        shard_count = {"platform": 12, "conversation": 1, "source": 2}.get(scope, 4)
        shard = int(trace.id[:4], 16) % shard_count
        ref = db.collection(DAILY).document(_hash(day.isoformat(), scope, business, key, shard))
        batch.set(ref, {
            "scope": scope, "business_id": business, "key": key,
            "day": datetime.combine(day, datetime.min.time(), UTC),
            "timestamp": SERVER_TIMESTAMP,
            "last_activity_epoch": Maximum(int(trace.occurred_at.timestamp() * 1000)),
            "expires_at": datetime.combine(day, datetime.min.time(), UTC) + timedelta(days=retention_days + 1),
            "metrics": {metric: Increment(value) for metric, value in metrics.items() if value},
        }, merge=True)
    # Normal turns commit raw operations and the rollup exactly once in the same batch.
    # Large document jobs split raw writes into replay-safe deterministic IDs first.
    if len(operations) + len(scopes) >= 450:
        if trace_ref.get().exists:
            return
        for offset in range(0, len(operations), 350):
            raw = db.batch()
            for op in operations[offset:offset + 350]:
                raw.set(db.collection(USAGE).document(op["usage_id"]), op)
            raw.commit(timeout=8)
    else:
        for op in operations:
            batch.create(db.collection(USAGE).document(op["usage_id"]), op)
    try:
        batch.commit(timeout=8)
    except AlreadyExists:
        pass


def dispatch(trace, latency, settings, db_factory):
    def write():
        try:
            persist(trace.db if trace.db is not None else db_factory(), trace, latency,
                    settings.telemetry_retention_days)
        except Exception as exc:
            _health("failed")
            logger.warning("platform_telemetry_write_failed request_id=%s error_type=%s", trace.id, type(exc).__name__)

    if settings.app_env == "test":
        write()
    elif _pending.acquire(blocking=False):
        _health("pending")
        def run():
            try:
                write()
            finally:
                _health("pending", -1)
                _pending.release()
        try:
            _pool.submit(run)
        except RuntimeError:
            _health("pending", -1)
            _health("dropped")
            _pending.release()
            logger.warning("platform_telemetry_writer_unavailable")
    else:
        _health("dropped")
        logger.warning("platform_telemetry_queue_full request_id=%s", trace.id)
