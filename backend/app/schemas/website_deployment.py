from datetime import datetime
from enum import Enum
import re
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator


class DeploymentStatus(str, Enum):
    active = "active"
    inactive = "inactive"


class WidgetPosition(str, Enum):
    bottom_right = "bottom_right"
    bottom_left = "bottom_left"


HexColor = Annotated[str, StringConstraints(pattern=r"^#[0-9A-Fa-f]{6}$")]
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
ImageURL = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2048)]


def validate_image_url(value: str | None) -> str | None:
    if value:
        url = urlsplit(value)
        if url.scheme != "https" or not url.hostname or url.username or url.password:
            raise ValueError("Use an HTTPS image URL.")
    return value


class WidgetBranding(BaseModel):
    secondary_color: HexColor = "#0F766E"
    business_logo_url: ImageURL = ""
    agent_avatar_url: ImageURL = ""
    theme: Literal["light", "dark"] = "light"
    suggested_questions: list[Question] = Field(default_factory=list, max_length=6)

    _image = field_validator("business_logo_url", "agent_avatar_url")(validate_image_url)


def normalize_domain(value: str) -> str:
    value = value.strip().lower().rstrip(".")
    if "://" in value:
        raise ValueError("Enter a domain only, without a scheme or path.")
    parsed = urlsplit("//" + value)
    if parsed.hostname is None or parsed.port is not None or parsed.path or parsed.query or parsed.fragment:
        raise ValueError("Enter a valid domain name without a port or path.")
    try:
        host = parsed.hostname.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ValueError("Enter a valid domain name.") from exc
    if host == "localhost" or re.fullmatch(r"(?:\d{1,3}\.){3}\d{1,3}", host):
        raise ValueError("Use a public website domain.")
    if len(host) > 253 or not all(
        re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
        for label in host.split(".")
    ):
        raise ValueError("Enter a valid domain name.")
    return host


class WebsiteDeploymentCreate(WidgetBranding):
    model_config = ConfigDict(extra="forbid")

    agent_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
    allowed_domains: list[Annotated[str, StringConstraints(min_length=1, max_length=253)]] = Field(min_length=1, max_length=20)
    widget_title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] = "Chat with us"
    welcome_message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] = "Hello! How can I help?"
    primary_color: str = Field(default="#4F46E5", pattern=r"^#[0-9A-Fa-f]{6}$")
    widget_position: WidgetPosition = WidgetPosition.bottom_right
    language: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=60)] = "English"

    @field_validator("allowed_domains")
    @classmethod
    def normalize_domains(cls, values: list[str]) -> list[str]:
        normalized = list(dict.fromkeys(normalize_domain(value) for value in values))
        if not normalized:
            raise ValueError("At least one allowed domain is required.")
        return normalized


class WebsiteDeploymentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)] | None = None
    allowed_domains: list[Annotated[str, StringConstraints(min_length=1, max_length=253)]] | None = Field(default=None, min_length=1, max_length=20)
    widget_title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] | None = None
    welcome_message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] | None = None
    primary_color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    widget_position: WidgetPosition | None = None
    language: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=60)] | None = None
    secondary_color: HexColor | None = None
    business_logo_url: ImageURL | None = None
    agent_avatar_url: ImageURL | None = None
    theme: Literal["light", "dark"] | None = None
    suggested_questions: list[Question] | None = Field(default=None, max_length=6)

    _image = field_validator("business_logo_url", "agent_avatar_url")(validate_image_url)

    @field_validator("allowed_domains")
    @classmethod
    def normalize_domains(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        normalized = list(dict.fromkeys(normalize_domain(value) for value in values))
        if not normalized:
            raise ValueError("At least one allowed domain is required.")
        return normalized

    @model_validator(mode="after")
    def require_changes(self):
        if not self.model_fields_set or any(getattr(self, field) is None for field in self.model_fields_set):
            raise ValueError("Provide at least one non-null deployment setting.")
        return self


class WebsiteDeploymentStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: DeploymentStatus


class WebsiteDeploymentOut(WidgetBranding):
    deployment_id: str
    business_id: str
    agent_id: str
    status: DeploymentStatus
    allowed_domains: list[str]
    widget_title: str
    welcome_message: str
    primary_color: str
    widget_position: WidgetPosition
    language: str
    created_at: datetime
    updated_at: datetime
