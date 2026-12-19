"""Effective-dated provider prices in USD per million tokens."""
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from functools import lru_cache
import json
import os
import re


@dataclass(frozen=True)
class Rate:
    model: str
    effective: date
    input: Decimal | None = None
    output: Decimal | None = None
    cached: Decimal | None = None
    embedding: Decimal | None = None
    provider: str = "openai"


def _rates(raw: str) -> tuple[Rate, ...]:
    records = json.loads(raw)
    if not isinstance(records, list):
        raise ValueError("Provider rate versions must be a list.")
    configured = []
    for row in records:
        if not isinstance(row, dict) or not isinstance(row.get("effective"), str):
            raise ValueError("Each provider rate needs an effective date.")
        for field in ("model", "provider"):
            value = row.get(field, "openai" if field == "provider" else "")
            if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", value):
                raise ValueError("Invalid provider model or provider name.")
        fields = {**row, "effective": date.fromisoformat(row["effective"])}
        for name in ("input", "output", "cached", "embedding"):
            if name in fields and fields[name] is not None:
                value = Decimal(str(fields[name]))
                if not value.is_finite() or not 0 <= value <= 100_000:
                    raise ValueError("Invalid provider rate.")
                fields[name] = value
        configured.append(Rate(**fields))
    return tuple(configured)


_BASELINE = _rates('''[
    {"model":"gpt-4o-mini","effective":"2026-12-01","input":"0.15","output":"0.60","cached":"0.075"},
    {"model":"gpt-4o-mini-2024-07-18","effective":"2026-12-01","input":"0.15","output":"0.60","cached":"0.075"},
    {"model":"text-embedding-3-small","effective":"2026-12-01","embedding":"0.02"},
    {"model":"text-embedding-3-large","effective":"2026-12-01","embedding":"0.13"}
]''')


@lru_cache(maxsize=1)
def catalog() -> tuple[Rate, ...]:
    # Configured entries replace a baseline entry with the same provider/model/date.
    rates = _BASELINE + _rates(os.getenv("TELEMETRY_PRICING_JSON") or "[]")
    return tuple({(rate.provider, rate.model, rate.effective): rate for rate in rates}.values())


def estimate(usage: dict, day: date, rates: tuple[Rate, ...] | None = None) -> tuple[int | None, dict | None]:
    if usage["operation"].startswith("voice_"):
        return None, None  # Audio and text modalities require distinct prices.
    active = max(
        (rate for rate in (catalog() if rates is None else rates)
         if (rate.provider, rate.model) == (usage["provider"], usage["model"]) and rate.effective <= day),
        key=lambda rate: rate.effective, default=None,
    )
    if active is None:
        return None, None
    snapshot = {key: str(value) if value is not None else None for key, value in asdict(active).items()}
    input_tokens, output = usage["input_tokens"], usage["output_tokens"]
    cached = usage["cached_input_tokens"]
    if input_tokens is None:
        return None, snapshot
    if usage["operation"].endswith("_embedding"):
        cost = input_tokens * active.embedding if active.embedding is not None else None
    elif output is None or active.input is None or active.output is None:
        cost = None
    elif cached and active.cached is None:
        cost = None
    else:
        cached = cached or 0
        cost = (input_tokens - cached) * active.input + output * active.output
        if cached:
            cost += cached * active.cached
    # Integer nano-USD retains precision while allowing atomic Firestore increments.
    return (int(round(cost * 1000)) if cost is not None else None), snapshot
