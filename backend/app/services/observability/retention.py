"""Bounded cleanup for the top-level collections previously managed by Firestore TTL."""
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
import logging

from google.api_core.exceptions import FailedPrecondition, GoogleAPICallError, NotFound
from google.cloud.firestore_v1.base_query import FieldFilter

logger = logging.getLogger(__name__)

EXPIRING_COLLECTIONS = (
    "platform_request_traces",
    "platform_usage_events",
    "platform_telemetry_daily",
    "admin_audit_logs",
    "platform_request_feedback",
    "platform_rag_evaluations",
    "website_chat_sessions",
    "website_widget_rate_limits",
    "website_voice_turns",
)


@dataclass(frozen=True)
class CleanupLimits:
    batch_size: int = 200
    max_deletions: int = 2000

    def __post_init__(self):
        if not 1 <= self.batch_size <= 500:
            raise ValueError("TELEMETRY_CLEANUP_BATCH_SIZE must be between 1 and 500.")
        if not 1 <= self.max_deletions <= 20_000:
            raise ValueError("TELEMETRY_CLEANUP_MAX_DELETIONS must be between 1 and 20000.")


@dataclass
class CleanupStats:
    examined: int = 0
    deleted: int = 0
    skipped: int = 0
    failed: int = 0
    query_errors: int = 0


def _expired(value, cutoff):
    return isinstance(value, datetime) and value.utcoffset() is not None and value < cutoff


def _delete_page(db, collection, rows, stats):
    if not rows:
        return
    batch = db.batch()
    for row in rows:
        batch.delete(row.reference, option=db.write_option(last_update_time=row.update_time))
    try:
        batch.commit(timeout=20)
    except (FailedPrecondition, NotFound):
        # An updated or concurrently deleted record must not block its neighbors.
        # A Firestore batch is atomic, so each half can safely retry the original versions.
        if len(rows) == 1:
            stats.skipped += 1
        else:
            mid = len(rows) // 2
            _delete_page(db, collection, rows[:mid], stats)
            _delete_page(db, collection, rows[mid:], stats)
    except GoogleAPICallError as exc:
        stats.failed += len(rows)
        logger.warning("retention_delete_failed collection=%s count=%d error_type=%s",
                       collection, len(rows), type(exc).__name__)
    else:
        stats.deleted += len(rows)


def cleanup_expired(db, limits=CleanupLimits(), *, now=None) -> dict[str, CleanupStats]:
    cutoff = now if now is not None else datetime.now(timezone.utc)
    if cutoff.utcoffset() is None:
        raise ValueError("Cleanup cutoff must be timezone-aware.")
    cutoff = cutoff.astimezone(timezone.utc)

    results = {collection: CleanupStats() for collection in EXPIRING_COLLECTIONS}
    queue = deque((collection, None) for collection in EXPIRING_COLLECTIONS)
    remaining = limits.max_deletions
    # Share the read budget across collections before returning to the largest backlog.
    page_size = min(limits.batch_size, max(1, remaining // len(queue)))
    while queue and remaining:
        collection, cursor = queue.popleft()
        stats = results[collection]
        limit = min(remaining, page_size)
        query = (db.collection(collection).where(filter=FieldFilter("expires_at", "<", cutoff))
                 .order_by("expires_at").select(("expires_at",)))
        if cursor is not None:
            query = query.start_after(cursor)
        try:
            page = list(query.limit(limit).stream(timeout=20))
        except GoogleAPICallError as exc:
            stats.query_errors += 1
            logger.warning("retention_query_failed collection=%s error_type=%s", collection, type(exc).__name__)
            continue

        stats.examined += len(page)
        remaining -= len(page)
        eligible = [row for row in page if row.update_time is not None
                    and _expired((row.to_dict() or {}).get("expires_at"), cutoff)]
        stats.skipped += len(page) - len(eligible)
        failed_before = stats.failed
        _delete_page(db, collection, eligible, stats)
        if len(page) == limit and stats.failed == failed_before:
            queue.append((collection, page[-1]))

    return results
