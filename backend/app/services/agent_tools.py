"""A small registry of explicitly approved, read-only business agent tools."""
from dataclasses import dataclass, field
from typing import Callable

from pydantic import BaseModel, Field

from app.core.errors import ForbiddenError
from app.core.permissions import Permission, has_permission
from app.services.membership_service import BusinessContext
from app.services.agent_intelligence import Intent
from app.services.rag_service import RagService, RagSource


class SearchKnowledgeInput(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(default=5, ge=1, le=20)


@dataclass(frozen=True)
class RegisteredAgentTool:
    name: str
    description: str
    input_schema: type[BaseModel]
    required_permission: Permission
    execute: Callable[[BaseModel], list[RagSource]]

    def invoke(self, ctx: BusinessContext, values: dict) -> list[RagSource]:
        if not has_permission(ctx.role, self.required_permission):
            raise ForbiddenError("This agent tool is not permitted for this business user.")
        payload = self.input_schema.model_validate(values)
        return self.execute(payload)


@dataclass(frozen=True)
class ToolOption:
    key: str
    label: str
    price: str
    description: str = ""


@dataclass(frozen=True)
class ToolResult:
    answer: str
    details: dict | None = None
    options: list[ToolOption] = field(default_factory=list)
    choice_line: int | None = None
    missing_fields: tuple[str, ...] = ()
    failed: bool = False
    offered: list[dict] = field(default_factory=list)


@dataclass(frozen=True)
class WidgetTool:
    name: str
    description: str
    schema: type[BaseModel]
    prepare: Callable
    commit: Callable | None = None
    success_label: str = ""
    receipt_status: str = "confirmed"
    choice_tool: str | None = None
    follow_up: Callable | None = None
    success_note: str = ""
    intent: Intent = "custom"
    parallel_safe: bool = False
    direct_arguments: Callable[[str], dict | None] | None = None
    update_draft: Callable[[object, dict, dict], BaseModel] | None = None
    text_choices: bool = False

    def definition(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name,
            "description": self.description,
            "parameters": self.schema.model_json_schema(),
        }}


def build_agent_tool_registry(
    ctx: BusinessContext,
    rag: RagService,
    allowed_sources: list[tuple[str, str]] | None = None,
) -> dict[str, RegisteredAgentTool]:
    search = RegisteredAgentTool(
        name="search_business_knowledge",
        description="Search only the verified business's indexed knowledge for relevant excerpts.",
        input_schema=SearchKnowledgeInput,
        required_permission=Permission.KNOWLEDGE_VIEW,
        execute=lambda payload: rag.retrieve_sources(
            ctx.business_id,
            payload.question,
            payload.top_k,
            allowed_sources,
        ),
    )
    return {search.name: search}
