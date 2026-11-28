from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.schemas.conversation import ChatMessage
from app.schemas.website_deployment import WidgetPosition


class PublicWidgetInitIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    site_origin: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=500)]


class PublicWidgetConfig(BaseModel):
    deployment_id: str
    title: str
    welcome_message: str
    primary_color: str
    position: WidgetPosition
    language: str


class PublicWidgetSessionOut(BaseModel):
    session_token: str
    expires_in_seconds: int
    config: PublicWidgetConfig


class PublicWidgetChatIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_token: Annotated[str, StringConstraints(strip_whitespace=True, min_length=32, max_length=128)]
    site_origin: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=500)]
    message: ChatMessage


class PublicWidgetSource(BaseModel):
    title: str | None = None
    document_name: str | None = None
    excerpt: str


class PublicWidgetChatOut(BaseModel):
    answer: str
    sources: list[PublicWidgetSource] = Field(default_factory=list)
