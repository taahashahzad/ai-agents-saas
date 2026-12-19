"""Server-owned workflow metadata. Draft fields remain in the tool's typed schema."""
from datetime import datetime, timezone
import os
import re
from typing import Literal
from pydantic import BaseModel, Field

from app.services.observability import context as telemetry


def budget(name, default, lower, upper):
    return max(lower, min(upper, int(os.getenv("AGENT_" + name, default))))


class Workflow(BaseModel):
    version: Literal[1] = 1
    revision: int = Field(ge=1)
    phase: Literal["browsing", "collecting", "editing", "review", "retry", "submitted", "cancelled", "expired"]
    created_at: datetime
    updated_at: datetime
    expected: str = ""
    question: str = ""
    repeats: int = 0
    last_operation: str = ""
    purpose: str = ""


def advance(previous, state, result):
    prior = previous or {}
    old = prior.get("workflow", {})
    now = datetime.now(timezone.utc)
    missing = state.get("missing_fields") or []
    expected = missing[0] if missing else ""
    if old:
        Workflow.model_validate(old)
    if result.failed:
        phase = "retry"
    elif state.get("proposal"):
        phase = "review"
    elif not state.get("draft"):
        phase = "browsing"
    else:
        phase = "collecting" if expected else "editing"
    repeated = (bool(expected) and old.get("expected") == expected and prior.get("draft") == state.get("draft")
                and prior.get("options") == state.get("options"))
    meta = Workflow(last_operation=state["tool"] if not result.failed else old.get("last_operation", ""),
                    purpose="review" if phase == "review" else expected or phase, phase=phase, revision=old.get("revision", 0) + 1, updated_at=now,
                    created_at=old.get("created_at", now), expected=expected,
                    question=result.answer.splitlines()[-1][:240] if expected and result.answer else "",
                    repeats=old.get("repeats", 0) + 1 if repeated else 0)
    state["workflow"] = meta.model_dump()
    if not prior.get("draft") and state.get("draft"):
        telemetry.intelligence("workflow_started")
    telemetry.intelligence("workflow_transition", phase=phase, repeated=repeated)
    return meta


def explicit_order(text):
    message = text.strip().casefold().rstrip(".!۔")
    if re.search(r"[?؟]|\b(?:if|maybe|price|cost|how much|could|would it|available|qeemat|agar|don't|not|cancel|status|track)\b", message):
        return False
    return bool(re.match(r"^(?:please )?(?:i (?:want|need|would like) to order|order|give me|i'll take|place an order for)\b", message)
                or re.search(r"(?:de dein|de do|order kar(?:na hai| do)|دے دیں|آرڈر کر دیں)$", message))


def ordinal(text, choices):
    match = re.fullmatch(r"(?:the |same as the |book the )?(first|second|third|fourth|fifth|doosra|dusra|دوسرا|[1-9])(?: one| item| doctor| slot)?", text)
    if match:
        number = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5,
                  "doosra": 2, "dusra": 2, "دوسرا": 2}.get(match[1], 0)
        index = number or int(match[1])
        if index <= len(choices):
            return choices[index - 1]["key"]
