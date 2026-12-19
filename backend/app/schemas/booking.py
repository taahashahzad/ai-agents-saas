"""Validated clinic scheduling settings and tool input."""
from collections import defaultdict
from datetime import date as CalendarDate, time as LocalTime
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import model_serializer, BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from app.schemas.request_contact import RequestContact

BookingName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
ResourceId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")]


class BookingModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _minute(value: LocalTime) -> int:
    return value.hour * 60 + value.minute


def _local_time(value: LocalTime | None) -> LocalTime | None:
    if value is not None and (value.tzinfo or value.second or value.microsecond):
        raise ValueError("Use local times with minute precision.")
    return value


class ClinicHours(BookingModel):
    weekday: int = Field(strict=True, ge=0, le=6)  # Monday is 0.
    start: LocalTime
    end: LocalTime

    @field_validator("start", "end")
    @classmethod
    def local_time(cls, value: LocalTime) -> LocalTime:
        return _local_time(value)

    @property
    def minutes(self) -> int:
        return _minute(self.end) - _minute(self.start)


class Service(BookingModel):
    id: ResourceId
    name: BookingName
    description: str = Field(default="", max_length=400)
    instructions: str = Field(default="", max_length=400)
    providers: list[ResourceId] = Field(min_length=1, max_length=100)
    duration_minutes: int = Field(ge=1, le=480)
    buffer_minutes: int = Field(default=0, ge=0, le=120)
    price_minor: int | None = Field(default=None, ge=0, le=100000000)
    currency: str = Field(default="PKR", pattern="^[A-Z]{3}$")
    available: bool = True
    approval: bool = True


class BookingResource(BookingModel):
    location: str = Field(default="", max_length=100)
    leave: list[CalendarDate] = Field(default_factory=list, max_length=366)
    breaks: list[ClinicHours] = Field(default_factory=list, max_length=42)
    buffer_minutes: int = Field(default=0, ge=0, le=120)
    id: ResourceId
    name: BookingName
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""
    duration_minutes: int | None = Field(default=None, strict=True, ge=1, le=480)
    weekly_hours: list[ClinicHours] = Field(default_factory=list, max_length=7)

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        for field in ("location", "leave", "breaks", "buffer_minutes"):
            if not data.get(field):
                data.pop(field, None)
        return data

    @model_validator(mode="after")
    def hours_fit_duration(self):
        if any(h.minutes <= 0 for h in self.breaks):
            raise ValueError("Breaks must have a positive duration.")
        if len({hours.weekday for hours in self.weekly_hours}) != len(self.weekly_hours):
            raise ValueError("Set one availability range per day.")
        if self.weekly_hours and (
            self.duration_minutes is None or any(hours.minutes < self.duration_minutes for hours in self.weekly_hours)
        ):
            raise ValueError("Each day's clinic hours must fit at least one appointment.")
        return self

    @property
    def slot_length(self):
        return (self.duration_minutes or 1) + self.buffer_minutes


class SlotFilter(BookingModel):
    service: BookingName | None = None
    earliest: bool = False
    resource: BookingName | None = None
    date: CalendarDate | None = None
    time: LocalTime | None = None

    @field_validator("time")
    @classmethod
    def local_minute(cls, value: LocalTime | None) -> LocalTime | None:
        return _local_time(value)


class BookingSlot(BookingModel):
    resource_id: ResourceId
    date: CalendarDate
    time: LocalTime
    capacity: int = Field(default=1, strict=True, ge=1, le=1)

    @property
    def start_minute(self):
        return _minute(self.time)

    @field_validator("time")
    @classmethod
    def local_minute(cls, value: LocalTime) -> LocalTime:
        return _local_time(value)

    @property
    def key(self):
        return f"{self.resource_id}:{self.date}T{self.time:%H:%M}"


class BookingSettings(BookingModel):
    services: list[Service] = Field(default_factory=list, max_length=60)
    holidays: list[CalendarDate] = Field(default_factory=list, max_length=366)
    enabled: bool = False
    timezone: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)] = "UTC"
    resources: list[BookingResource] = Field(default_factory=list)
    slots: list[BookingSlot] = Field(default_factory=list)

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError("Use an IANA timezone such as Asia/Karachi.") from exc
        return value

    @model_validator(mode="after")
    def valid_schedule(self):
        resources = {resource.id: resource for resource in self.resources}
        if len({s.id for s in self.services}) != len(self.services) or any(
                not set(s.providers) <= resources.keys() for s in self.services):
            raise ValueError("Services need unique IDs and existing providers.")
        if len(resources) != len(self.resources):
            raise ValueError("Resource IDs must be unique.")
        if any(slot.resource_id not in resources for slot in self.slots):
            raise ValueError("Assign each slot to an existing resource.")
        schedules = defaultdict(list)
        for slot in self.slots:
            if not resources[slot.resource_id].weekly_hours:
                schedules[slot.resource_id, slot.date].append(slot.start_minute)
        for (resource_id, _), starts in schedules.items():
            resource = resources[resource_id]
            starts.sort()
            if starts[-1] + resource.slot_length > 1440:
                raise ValueError(f"{resource.name}'s appointments must end by midnight.")
            if any(first + resource.slot_length > second for first, second in zip(starts, starts[1:])):
                raise ValueError(f"{resource.name}'s appointment times overlap.")
        if self.enabled and not (self.slots or any(resource.weekly_hours for resource in self.resources)):
            raise ValueError("Set clinic hours before enabling website bookings.")
        return self


class ClinicSlotUpdate(BookingModel):
    date: CalendarDate
    time: LocalTime
    booked: bool = Field(strict=True)

    @field_validator("time")
    @classmethod
    def local_minute(cls, value: LocalTime) -> LocalTime:
        return _local_time(value)


class BookingDraft(SlotFilter, RequestContact):
    name: BookingName | None = None


class DirectorySearch(BookingModel):
    query: BookingName | None = None
