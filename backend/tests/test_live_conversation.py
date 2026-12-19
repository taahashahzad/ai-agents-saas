"""Opt-in small paid synthetic evaluation. All persistence and transport are test doubles."""
import json
import os
import time
from types import SimpleNamespace

import pytest

from tests.test_whatsapp import evolution, connect, open_connection, hook, message, create_agent
from tests.test_widget_stream import settings_for


@pytest.mark.skipif(os.getenv("RUN_CONVERSATION_EVAL") != "1", reason="requires explicit paid evaluation")
@pytest.mark.parametrize("model", ["gpt-4o-mini", "gpt-4.1"])
def test_live_planner(client, make_business, evolution, fake_db, model, monkeypatch):
    from app.core.config import get_settings
    from openai import OpenAI
    provider, rag = evolution
    service = OpenAI(api_key=get_settings().openai_api_key, max_retries=0, timeout=15)
    rag.settings.openai_chat_model = model
    monkeypatch.setenv("OPENAI_PLANNER_MODEL", model)
    monkeypatch.setenv("OPENAI_RESPONSE_MODEL", model)
    business = make_business()
    instance = connect(client, provider, business, create_agent(client, business["id"]).json())
    open_connection(client, provider, instance)
    settings_for(client, business, orders_enabled=True, delivery_enabled=True,
                 currency="PKR", currency_decimals=0,
                 menu=[{"id":"fajita","name":"Fajita Pizza","size":"Small","price_minor":700},
                       {"id":"tikka","name":"Chicken Tikka Pizza","size":"Large","price_minor":1160}])
    counts = [0, 0, 0]
    failures = []
    def create(**kwargs):
        counts[0] += 1
        try:
            response = service.chat.completions.create(**kwargs)
        except Exception as exc:
            failures.append((type(exc).__name__, getattr(exc, "status_code", None)))
            raise
        def observe(chunk):
            if chunk.usage:
                counts[1] += chunk.usage.prompt_tokens
                counts[2] += chunk.usage.completion_tokens
            return chunk
        if not kwargs.get("stream"):
            return observe(response)
        class Stream:
            def __enter__(self):
                return (observe(chunk) for chunk in response)
            def __exit__(self, *_):
                response.close()
        return Stream()
    rag.openai = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    turns = ["Hlo", "I want to order 2 small fajita.", "Delivery please", "Umair.", "House 3 Burewala.",
             "Use my WhatsApp number", "Done", "Yes, please confirm"]
    started = time.perf_counter()
    replies = []
    for index, text in enumerate(turns):
        assert hook(client, provider, instance, message(str(index), text)).status_code == 204
        if failures:
            pytest.fail(str(failures))
        replies.append(provider.sent[-1][2].replace("923001234567", "[phone]"))
    rows = [r for p, r in fake_db.docs.items() if "/website_actions/" in p]
    details = rows[0]["details"] if rows else {}
    print(json.dumps(dict(model=model, calls_input_output=counts, seconds=round(time.perf_counter()-started, 2),
                          replies=replies, loops=sum("checking prices" in r for r in replies),
                          completed=len(rows), fields=[details.get(k) for k in ("name","address","total_minor")])))
    assert len(rows) == 1 and details["total_minor"] == 1400
    assert details["name"] == "Umair" and details["address"] == "House 3 Burewala"
    assert not any("checking prices" in reply for reply in replies)
    assert "PKR" in replies[5] and "PKR" not in replies[6]
