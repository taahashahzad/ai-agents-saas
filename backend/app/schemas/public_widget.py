from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.schemas.conversation import ChatMessage
from app.schemas.website_deployment import WidgetBranding, WidgetPosition


class PublicWidgetInitIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    site_origin: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=500)]


WidgetSessionToken = Annotated[str, StringConstraints(strip_whitespace=True, min_length=32, max_length=128)]
WidgetActionId = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]


class PublicWidgetConfig(WidgetBranding):
    deployment_id: str
    title: str
    welcome_message: str
    primary_color: str
    position: WidgetPosition
    language: str
    business_name: str = ""
    voice_input_enabled: bool = False
    voice_max_duration_seconds: int = 60
    voice_max_bytes: int = 5 * 1024 * 1024


class PublicWidgetSessionOut(BaseModel):
    session_token: str
    expires_in_seconds: int
    config: PublicWidgetConfig


class PublicWidgetSessionIn(PublicWidgetInitIn):
    model_config = ConfigDict(extra="forbid")
    session_token: WidgetSessionToken


class PublicWidgetChatIn(PublicWidgetSessionIn):
    message: ChatMessage


class PublicWidgetStreamIn(PublicWidgetChatIn):
    confirmation_id: WidgetActionId | None = None
    choice_id: WidgetActionId | None = None
    voice_message_id: WidgetActionId | None = None

    @model_validator(mode="after")
    def one_action(self):
        if sum(item is not None for item in (self.choice_id, self.confirmation_id, self.voice_message_id)) > 1:
            raise ValueError("Send one chat action at a time.")
        return self


class PublicWidgetSource(BaseModel):
    title: str | None = None
    document_name: str | None = None
    excerpt: str


class PublicWidgetChatOut(BaseModel):
    answer: str
    sources: list[PublicWidgetSource] = Field(default_factory=list)
