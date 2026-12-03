"""Delete expired telemetry and widget records within the per-run Firestore budget."""
import argparse
from dataclasses import fields
import logging
import os

from app.core.firebase import get_firestore
from app.services.observability.retention import CleanupLimits, CleanupStats, cleanup_expired

logger = logging.getLogger(__name__)


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        limits = CleanupLimits(
            batch_size=int(os.getenv("TELEMETRY_CLEANUP_BATCH_SIZE", "200")),
            max_deletions=int(os.getenv("TELEMETRY_CLEANUP_MAX_DELETIONS", "2000")),
        )
    except ValueError:
        logger.error("Invalid cleanup limits. Set TELEMETRY_CLEANUP_BATCH_SIZE to 1–500 "
                     "and TELEMETRY_CLEANUP_MAX_DELETIONS to 1–20000.")
        return 2

    try:
        results = cleanup_expired(get_firestore(), limits)
    except Exception as exc:
        logger.error("Cleanup could not complete (error_type=%s).", type(exc).__name__)
        return 1
    totals = CleanupStats()
    for collection, result in results.items():
        logger.info("%s examined=%d deleted=%d skipped=%d failed=%d query_errors=%d", collection,
                    result.examined, result.deleted, result.skipped, result.failed, result.query_errors)
        for field in fields(totals):
            setattr(totals, field.name, getattr(totals, field.name) + getattr(result, field.name))
    logger.info("Cleanup total examined=%d deleted=%d skipped=%d failed=%d query_errors=%d cap=%d",
                totals.examined, totals.deleted, totals.skipped, totals.failed, totals.query_errors, limits.max_deletions)
    return int(bool(totals.failed or totals.query_errors))


if __name__ == "__main__":
    raise SystemExit(main())
