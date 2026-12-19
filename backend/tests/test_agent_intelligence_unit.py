from types import SimpleNamespace

from app.schemas.agent import AgentIntelligence
from app.schemas.rag import RagSource
from app.services.agent_intelligence import (
    RouteRequest, bounded_history, bounded_sources, grounded_text, load_memory,
    retrieval_question, route_answer, shortcut, update_memory,
)


def agent(enabled=False, revision=""):
    return SimpleNamespace(language="English", greeting="Hello there!", memory_revision=revision,
                           intelligence=AgentIntelligence(memory_enabled=enabled, human_contact="+92 300 1234567"))


def source(text, business="local", score=.9):
    return RagSource(source_type="knowledge", business_id=business, chunk_id="chunk-1", chunk_index=0,
                     excerpt=text, score=score, knowledge_entry_id="hours")


def test_greeting_and_cancellation_shortcuts_are_narrow():
    assert shortcut("Hello!", agent(), {}, has_draft=False).intent == "greeting"
    assert shortcut("السلام علیکم", agent(), {}, has_draft=False).intent == "greeting"
    assert shortcut("Hello, I need to book", agent(), {}, has_draft=False) is None
    assert shortcut("Cancel", agent(), {}, has_draft=True).clear_draft
    assert shortcut("Cancel", agent(), {}, has_draft=False) is None


def test_short_followups_use_a_bounded_retrieval_anchor():
    history = [{"role": "user", "content": "When does the clinic open?"},
               {"role": "assistant", "content": "9 AM"}]
    result = retrieval_question("And on Sundays?", history)
    assert "clinic open" in result and "And on Sundays?" in result and "9 AM" not in result
    assert retrieval_question("What is the address?", history) == "What is the address?"
    assert sum(len(row["content"]) for row in bounded_history(
        [{"role": "user", "content": "x" * 1600}] * 20)) == 18000


def test_only_allowed_current_conversation_preferences_are_loaded():
    owner = agent(True, "v1")
    saved = update_memory(owner, {}, language="ur", style="brief")
    assert load_memory(owner, {"conversation_memory": {**saved, "phone": "private"}}) == {
        "language": "ur", "style": "brief",
    }
    assert load_memory(owner, {}) == {}
    assert load_memory(agent(False, "v1"), {"conversation_memory": saved}) == {}
    assert load_memory(agent(True, "v2"), {"conversation_memory": saved}) == {}
    assert shortcut("Forget my preferences", owner, {}, has_draft=False).memory == {}


def test_evidence_filters_tenant_score_and_duplicates_and_rejects_invented_prices():
    candidates = [source("PKR 900", "other"), source("PKR 200", score=.1),
                  source("Soup for PKR 550"), source("Soup for PKR 550")]
    available = bounded_sources(candidates, "local", .2)
    assert [row.excerpt for row in available] == ["Soup for PKR 550"]
    assert grounded_text("Soup costs PKR 550.", available)
    assert not grounded_text("Soup costs PKR 55.", available)
    assert not grounded_text("Your order is confirmed.", available)


def test_support_and_clarification_use_safe_responses():
    support = route_answer(RouteRequest(intents=["human_assistance"]), "talk to staff", agent(), {})
    assert "+92 300 1234567" in support
    assert "more" in route_answer(RouteRequest(intents=["clarification"], response="clarify"), "that one", agent(), {})
