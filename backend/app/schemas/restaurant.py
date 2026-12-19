"""Tenant-owned operational settings and validated restaurant tool arguments."""
from datetime import date as CalendarDate, time as LocalTime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from app.schemas.request_contact import RequestContact
from app.schemas.booking import ClinicHours


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
ItemId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")]
OptionalLabel = Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=250)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MenuAttribute(StrictModel):
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    value: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class MenuItem(StrictModel):
    id: ItemId
    name: Name
    price_minor: int = Field(strict=True, ge=0, le=100000000)
    available: bool = True
    addons: list[ItemId] = Field(default_factory=list, max_length=12)
    aliases: list[Name] = Field(default_factory=list, max_length=12)
    category: OptionalLabel = ""
    size: OptionalLabel = ""
    description: Description = ""
    attributes: list[MenuAttribute] = Field(default_factory=list, max_length=6)


class DealItem(StrictModel):
    item_id: ItemId
    quantity: int = Field(default=1, strict=True, ge=1, le=99)


class MenuDeal(StrictModel):
    id: ItemId
    name: Name
    description: Description = ""
    price_minor: int = Field(strict=True, ge=0, le=100000000)
    available: bool = True
    items: list[DealItem] = Field(min_length=1, max_length=12)


class ReservationSlot(StrictModel):
    date: CalendarDate
    time: LocalTime
    seats: int = Field(strict=True, ge=1, le=1000)

    @field_validator("time")
    @classmethod
    def local_minute(cls, value: LocalTime) -> LocalTime:
        if value.tzinfo or value.second or value.microsecond:
            raise ValueError("Use local, minute-precision times.")
        return value

    @property
    def key(self) -> str:
        return f"{self.date.isoformat()}T{self.time:%H:%M}"


class Table(StrictModel):
    id: ItemId
    name: Name
    seats: int = Field(strict=True, ge=1, le=1000)
    area: Literal["indoor", "outdoor"] = "indoor"
    location: Name = "Main"


class RestaurantSettings(StrictModel):
    dine_in_enabled: bool = False
    scheduling_enabled: bool = False
    preparation_minutes: int = Field(default=0, ge=0, le=1440)
    minimum_minor: int = Field(default=0, ge=0, le=100000000)
    tax_bps: int = Field(default=0, ge=0, le=10000)
    discount_bps: int = Field(default=0, ge=0, le=10000)
    delivery_zones: list[Name] = Field(default_factory=list, max_length=100)
    weekly_hours: list[ClinicHours] = Field(default_factory=list, max_length=7)
    blocked_dates: list[CalendarDate] = Field(default_factory=list, max_length=366)
    closures: list[ClinicHours] = Field(default_factory=list, max_length=40)
    tables: list[Table] = Field(default_factory=list, max_length=100)
    combinations: list[list[ItemId]] = Field(default_factory=list, max_length=100)
    duration_minutes: int = Field(default=60, ge=1, le=720)
    interval_minutes: int = Field(default=30, ge=5, le=240)
    buffer_minutes: int = Field(default=0, ge=0, le=120)
    advance_minutes: int = Field(default=0, ge=0, le=10080)
    advance_days: int = Field(default=365, ge=1, le=730)
    max_party: int = Field(default=1000, ge=1, le=1000)
    manual_approval: bool = False
    cancellation_hours: int = Field(default=0, ge=0, le=720)
    orders_enabled: bool = False
    delivery_enabled: bool = False
    delivery_fee_minor: int = Field(default=0, strict=True, ge=0, le=100000000)
    reservations_enabled: bool = False
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    currency_decimals: Literal[0, 2, 3] = 2
    timezone: str = Field(default="UTC", max_length=100)
    menu: list[MenuItem] = Field(default_factory=list, max_length=100)
    deals: list[MenuDeal] = Field(default_factory=list, max_length=30)
    slots: list[ReservationSlot] = Field(default_factory=list, max_length=300)

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError("Use an IANA timezone such as Asia/Karachi.") from exc
        return value

    @model_validator(mode="after")
    def unique_keys(self):
        menu_ids = {item.id for item in self.menu}
        if len(menu_ids) != len(self.menu):
            raise ValueError("Menu IDs must be unique.")
        for item in self.menu:
            if (item.id in item.addons or not set(item.addons) <= menu_ids or len(item.addons) != len(set(item.addons))):
                raise ValueError("Choose distinct existing add-ons for each menu item.")
        if len({deal.id for deal in self.deals}) != len(self.deals):
            raise ValueError("Deal IDs must be unique.")
        for deal in self.deals:
            item_ids = {line.item_id for line in deal.items}
            if not item_ids <= menu_ids:
                raise ValueError(f"Choose existing menu items for {deal.name}.")
            if len(item_ids) != len(deal.items):
                raise ValueError(f"Use one line per menu item in {deal.name}.")
        if len({slot.key for slot in self.slots}) != len(self.slots):
            raise ValueError("Reservation date and time pairs must be unique.")
        if self.orders_enabled and not self.menu:
            raise ValueError("Add menu items before enabling orders.")
        tables = {table.id: table for table in self.tables}
        if len(tables) != len(self.tables):
            raise ValueError("Table IDs must be unique.")
        for group in self.combinations:
            if (not 2 <= len(group) <= 10 or len(set(group)) != len(group) or not set(group) <= tables.keys()
                    or len({tables[key].location for key in group}) != 1):
                raise ValueError("Combine distinct tables at a single location.")
        if (len({h.weekday for h in self.weekly_hours}) != len(self.weekly_hours)
                or any(h.minutes <= 0 for h in self.weekly_hours + self.closures)):
            raise ValueError("Set a valid opening range per weekday.")
        if self.reservations_enabled and not self.slots and not (self.tables and self.weekly_hours):
            raise ValueError("Add reservation slots before enabling reservations.")
        return self


class MenuSearch(StrictModel):
    query: Name | None = None
    sort_by: Literal["lowest_price"] | None = None
    reply_language: Literal["en", "ur", "ur-Latn"] = "en"
    quantity: Annotated[int, Field(strict=True, ge=1, le=99)] | None = None


class OrderLine(StrictModel):
    addons: list[ItemId] = Field(default_factory=list, max_length=12)
    item: Name
    quantity: int | None = Field(default=None, strict=True, ge=1, le=99)


class OrderDraft(StrictModel, RequestContact):
    requested_date: CalendarDate | None = None
    requested_time: LocalTime | None = None
    fulfillment: Literal["pickup", "delivery", "dine_in"] | None = None
    name: Name | None = None
    address: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=250)] | None = None
    items: list[OrderLine] | None = Field(default=None, min_length=1, max_length=20)


class OrderEdit(StrictModel):
    addons: list[ItemId] | None = Field(default=None, max_length=12)
    operation: Literal["add", "remove", "replace", "set_quantity"]
    item: Name
    replacement: Name | None = None
    quantity: Annotated[int, Field(strict=True, ge=1, le=99)] | None = None
    split_quantity: Annotated[int, Field(strict=True, ge=1, le=99)] | None = None

    @model_validator(mode="after")
    def validate_operation(self):
        if (self.operation == "replace") != (self.replacement is not None):
            raise ValueError("Supply a replacement item only when replacing an item.")
        if self.operation == "set_quantity" and self.quantity is None:
            raise ValueError("Supply the new quantity.")
        if self.operation == "remove" and self.quantity is not None:
            raise ValueError("Remove an item or set its new quantity.")
        if self.split_quantity is not None and (self.operation != "replace" or self.quantity is not None):
            raise ValueError("Use split_quantity only to replace some units of an item.")
        return self


class OrderInput(OrderDraft):
    edits: list[OrderEdit] | None = Field(default=None, min_length=1, max_length=8)

    @model_validator(mode="after")
    def validate_edits(self):
        if self.items is not None and self.edits is not None:
            raise ValueError("Supply either a full item list or changes to the existing order.")
        return self


class ReservationDraft(StrictModel, RequestContact):
    period: Literal["morning", "afternoon", "evening"] | None = None
    area: Literal["indoor", "outdoor"] | None = None
    location: Name | None = None
    name: Name | None = None
    date: CalendarDate | None = None
    time: LocalTime | None = None
    guests: int | None = Field(default=None, strict=True, ge=1, le=1000)

    @field_validator("time")
    @classmethod
    def local_minute(cls, value: LocalTime | None) -> LocalTime | None:
        return ReservationSlot.local_minute(value) if value is not None else None


class SlotSearch(StrictModel):
    period: Literal["morning", "afternoon", "evening"] | None = None
    area: Literal["indoor", "outdoor"] | None = None
    location: Name | None = None
    date: CalendarDate | None = None
    time: LocalTime | None = None
    guests: int | None = Field(default=None, strict=True, ge=1, le=1000)

    @field_validator("time")
    @classmethod
    def local_minute(cls, value: LocalTime | None) -> LocalTime | None:
        return ReservationSlot.local_minute(value) if value is not None else None
