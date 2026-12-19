"""Generate a rolling week of clinic slots from local weekly hours."""
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from app.schemas.booking import BookingSlot


def local_now(settings):
    return datetime.now(ZoneInfo(settings.timezone)).replace(tzinfo=None)


def week_dates(today):
    return tuple(today + timedelta(days=offset) for offset in range(7))


def slots_in_week(settings, resources, today, requested_date=None):
    resources = {resource.id: resource for resource in resources}
    for slot in _candidates(settings, resources.values(), today, requested_date):
        provider = resources[slot.resource_id]
        if slot.date in settings.holidays or slot.date in provider.leave:
            continue
        start = slot.start_minute
        if start + provider.slot_length > 1440 or any(
            period.weekday == slot.date.weekday() and start < period.end.hour * 60 + period.end.minute
            and period.start.hour * 60 + period.start.minute < start + provider.slot_length
            for period in provider.breaks
        ):
            continue
        yield slot


def _candidates(settings, resources, today, requested_date=None):
    days = week_dates(today)
    if requested_date is not None:
        days = (requested_date,) if requested_date in days else ()
    if not days:
        return
    legacy_ids = {resource.id for resource in resources if not resource.weekly_hours}
    yield from (slot for slot in settings.slots if slot.resource_id in legacy_ids and slot.date in days)

    zone = ZoneInfo(settings.timezone)
    for resource in resources:
        hours_by_day = {hours.weekday: hours for hours in resource.weekly_hours}
        for day in days:
            hours = hours_by_day.get(day.weekday())
            if hours is None:
                continue
            start = hours.start.hour * 60 + hours.start.minute
            for minute in range(start, start + hours.minutes - resource.slot_length + 1, resource.slot_length):
                local_time = time(*divmod(minute, 60))
                start_at = datetime.combine(day, local_time, zone)
                end_at = start_at + timedelta(minutes=resource.slot_length)
                # A clock change can skip or repeat local times. Offer only
                # intervals that have the configured duration in elapsed time.
                utc_start = start_at.astimezone(timezone.utc)
                if (utc_start.astimezone(zone).time() != local_time
                        or end_at.astimezone(timezone.utc) - utc_start != timedelta(minutes=resource.slot_length)):
                    continue
                yield BookingSlot(resource_id=resource.id, date=day, time=local_time)


def find_slot(settings, resource, date, time, today):
    return next((slot for slot in slots_in_week(settings, (resource,), today, date) if slot.time == time), None)
