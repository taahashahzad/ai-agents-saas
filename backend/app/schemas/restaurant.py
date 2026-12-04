"""Tenant-owned operational settings and validated restaurant tool arguments."""
from datetime import date as CalendarDate, time as LocalTime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from app.schemas.request_contact import RequestContact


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


class RestaurantSettings(StrictModel):
    orders_enabled: bool = False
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
        if self.reservations_enabled and not self.slots:
            raise ValueError("Add reservation slots before enabling reservations.")
        return self


class MenuSearch(StrictModel):
    query: Name | None = None


class OrderLine(StrictModel):
    item: Name
    quantity: int | None = Field(default=None, strict=True, ge=1, le=99)


class OrderDraft(StrictModel, RequestContact):
    items: list[OrderLine] | None = Field(default=None, min_length=1, max_length=20)


class ReservationDraft(StrictModel, RequestContact):
    name: Name | None = None
    date: CalendarDate | None = None
    time: LocalTime | None = None
    guests: int | None = Field(default=None, strict=True, ge=1, le=1000)

    @field_validator("time")
    @classmethod
    def local_minute(cls, value: LocalTime | None) -> LocalTime | None:
        return ReservationSlot.local_minute(value) if value is not None else None


class SlotSearch(StrictModel):
    date: CalendarDate | None = None
    time: LocalTime | None = None
    guests: int | None = Field(default=None, strict=True, ge=1, le=1000)

    @field_validator("time")
    @classmethod
    def local_minute(cls, value: LocalTime | None) -> LocalTime | None:
        return ReservationSlot.local_minute(value) if value is not None else None
