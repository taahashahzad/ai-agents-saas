"""Contact fields shared by visitor orders and bookings."""
import re
from typing import Annotated

from pydantic import BaseModel, StringConstraints, field_validator


class RequestContact(BaseModel):
    contact_number: Annotated[str, StringConstraints(strip_whitespace=True, max_length=32)] | None = None
    notes: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None

    @field_validator("contact_number")
    @classmethod
    def valid_contact_number(cls, value):
        if value is not None and (
            not re.fullmatch(r"\+?[0-9(). -]+", value)
            or not 7 <= sum(character.isdigit() for character in value) <= 15
        ):
            raise ValueError("Enter a contact number with 7 to 15 digits.")
        return value
