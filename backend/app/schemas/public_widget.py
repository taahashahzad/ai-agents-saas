from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.conversation import ChatMessage
from app.schemas.website_deployment import WidgetBranding, WidgetPosition


class PublicWidgetInitIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    site_origin: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=500)]


class PublicWidgetConfig(WidgetBranding):
    deployment_id: str
    title: str
    welcome_message: str
    primary_color: str
    position: WidgetPosition
    language: str
    business_name: str = ""


class PublicWidgetSessionOut(BaseModel):
    session_token: str
    expires_in_seconds: int
    config: PublicWidgetConfig


class PublicWidgetChatIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_token: Annotated[str, StringConstraints(strip_whitespace=True, min_length=32, max_length=128)]
    site_origin: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=500)]
    message: ChatMessage


class PublicWidgetStreamIn(PublicWidgetChatIn):
    confirmation_id: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")] | None = None
    choice_id: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")] | None = None

    @model_validator(mode="after")
    def one_action(self):
        if self.choice_id and self.confirmation_id:
            raise ValueError("Choose an option or confirm a request, one at a time.")
        return self


class PublicWidgetSource(BaseModel):
    title: str | None = None
    document_name: str | None = None
    excerpt: str


class PublicWidgetChatOut(BaseModel):
    answer: str
    sources: list[PublicWidgetSource] = Field(default_factory=list)
