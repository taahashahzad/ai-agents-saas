"""Validated clinic and school scheduling settings and tool input."""
from datetime import date as CalendarDate, time as LocalTime
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

BookingName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
ResourceId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")]


class BookingModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BookingResource(BookingModel):
    id: ResourceId
    name: BookingName
    description: Annotated[str, StringConstraints(strip_whitespace=True, max_length=160)] = ""


class SlotFilter(BookingModel):
    resource: BookingName | None = None
    date: CalendarDate | None = None
    time: LocalTime | None = None

    @field_validator("time")
    @classmethod
    def local_minute(cls, value: LocalTime | None) -> LocalTime | None:
        if value is not None and (value.tzinfo or value.second or value.microsecond):
            raise ValueError("Use local times with minute precision.")
        return value


class BookingSlot(BookingModel):
    resource_id: ResourceId
    date: CalendarDate
    time: LocalTime
    capacity: int = Field(default=1, strict=True, ge=1, le=100)

    @field_validator("time")
    @classmethod
    def local_minute(cls, value: LocalTime) -> LocalTime:
        return SlotFilter.local_minute(value)

    @property
    def key(self):
        return f"{self.resource_id}:{self.date}T{self.time:%H:%M}"


class BookingSettings(BookingModel):
    enabled: bool = False
    timezone: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)] = "UTC"
    resources: list[BookingResource] = Field(default_factory=list, max_length=50)
    slots: list[BookingSlot] = Field(default_factory=list, max_length=300)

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
        resources = {resource.id for resource in self.resources}
        if len(resources) != len(self.resources):
            raise ValueError("Resource IDs must be unique.")
        if any(slot.resource_id not in resources for slot in self.slots):
            raise ValueError("Assign each slot to an existing resource.")
        if len({slot.key for slot in self.slots}) != len(self.slots):
            raise ValueError("Each resource can have only one slot at a given date and time.")
        if self.enabled and not self.slots:
            raise ValueError("Add a slot before enabling website bookings.")
        return self


class BookingDraft(SlotFilter):
    name: BookingName | None = None


class DirectorySearch(BookingModel):
    query: BookingName | None = None
