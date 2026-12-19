"""Dry-run by default. Add missing occupancy rows for legacy table bookings only."""
import argparse
from datetime import date, time
from app.core import transactions
from app.core.firebase import get_firestore
from app.services.restaurant_actions import day_ref, get_settings
from app.services.membership_service import BUSINESS_ID_RE


def backfill(db, bid, apply=False):
    if not BUSINESS_ID_RE.fullmatch(bid):
        raise ValueError("Invalid business ID")
    business = db.collection("businesses").document(bid)
    if (business.get().to_dict() or {}).get("business_type") != "restaurant":
        raise ValueError("Select a restaurant.")
    def migrate(tx, ref):
        record = ref.get(transaction=tx).to_dict() or {}
        if (record.get("business_id") != bid or record.get("kind") != "prepare_reservation"
                or record.get("status") not in ("pending", "confirmed", "checked_in", "seated")):
            return 0
        details = record["details"]
        day = date.fromisoformat(details["date"])
        ledger_ref = day_ref(db, bid, day)
        rows = ledger_ref.get(transaction=tx).to_dict() or {}
        if ref.id in rows:
            return 0
        clock = time.fromisoformat(details["time"])
        start = clock.hour * 60 + clock.minute
        settings = get_settings(db, bid, tx)
        length = details.get("duration_minutes", settings.duration_minutes) + details.get("buffer_minutes", settings.buffer_minutes)
        rows[ref.id] = {"start": start, "end": start + length, "tables": details.get("tables", []),
                        "guests": details["guests"]}
        if apply:
            tx.set(ledger_ref, rows)
        return 1
    return sum(transactions.run_in_transaction(db, lambda tx: migrate(tx, snap.reference))
               for snap in business.collection("website_actions").stream())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("business_id")
    parser.add_argument("--apply", action="store_true")
    options = parser.parse_args()
    count = backfill(get_firestore(), options.business_id, options.apply)
    print("Added" if options.apply else "Would add", count, "reservation intervals")
