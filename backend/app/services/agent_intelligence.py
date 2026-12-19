"""Shared intent routing, bounded context, and conversation preferences."""
from dataclasses import dataclass
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Intent = Literal[
    "greeting", "thanks", "business_information", "product_inquiry", "price_inquiry",
    "availability", "recommendation", "order_creation", "order_edit", "reservation", "appointment",
    "order_status", "booking_status", "booking_edit", "complaint", "cancellation", "human_assistance", "language_preference", "clarification", "custom", "frustration", "workflow_update",
]
ReplyLanguage = Literal["en", "ur", "ur-Latn"]
ROUTE_TOOL = "route_conversation"
_GREETING = re.compile(r"(?:hi|he?l{1,2}o|hey|salaam|salam|assalamu alaikum|اسلام علیکم|السلام علیکم|سلام)")
_FOLLOW_UP = re.compile(r"^(?:and |what about |how about |what time|how much|is (?:it|that)|does (?:it|that)|اور|کتنے)", re.I)
# Model text can discuss a request, but only a saved receipt can announce success.
_COMMIT_CLAIM = re.compile(
    r"\b(?:confirmed|booked|placed|submitted|cancelled|canceled)\s+(?:your|the)\s+(?:order|appointment|booking|reservation|request)"
    r"|\b(?:order|appointment|booking|reservation|request)\s+(?:(?:is|has been|was|successfully)\s+){0,3}"
    r"(?:confirmed|booked|placed|submitted|cancelled|canceled)\b"
    r"|(?:آرڈر|اپائنٹمنٹ|بکنگ|درخواست).{0,30}(?:تصدیق ہو گئی|بک ہو گئی|درج ہو گیا|منسوخ ہو گ[ئیے]+)",
    re.I,
)
_AMOUNT = re.compile(r"(?:\$|₨|€|£|₹|\b(?:USD|PKR|Rs\.?))\s*(\d[\d,]*(?:\.\d+)?)"
                     r"|(\d[\d,]*(?:\.\d+)?)\s*(?:USD|PKR|rupees)\b", re.I)
_URDU_REQUEST = re.compile(
    r"(?:(?:aap|ap) )?urdu (?:me|mein|main) (?:baat|bat|reply|jawab) "
    r"(?:(?:nahi|nahin|nhi|nai) )?(?:kar|kr|de|day) (?:sakte|skte|sakti|skti|saktay|skty)"
    r"(?: (?:hain|hein|ho|he))?"
    r"|(?:can|can't|could|couldn't|would) you (?:speak|talk|chat|reply|respond) in urdu"
    r"|(?:کیا )?آپ اردو میں (?:بات کر سکتے ہیں|بات نہیں کر سکتے|جواب دے سکتے ہیں)"
)
_ROMAN_URDU_WORDS = frozenset("aap ap kya kia hain hein he hai haan mein mai mujhe mera karna kar nhi nahi nahin karo kr dein sasta sab se chahiye konsa baat kahan batao bataiye raat baje aik shukriya".split())
_ORDER_EDIT_QUESTION = re.compile(
    r"(?:(?:can|could|would) (?:i|you) |i (?:want|need) to )?(?:change|edit|modify|update) (?:my|the|this) order"
    r"|(?:(?:mera|meray|mere|apna) )?order (?:ko )?(?:change|edit|update) (?:karna hai|kar do|kar dein|kr do|kr dein)"
    r"|(?:میرا|اپنا) آرڈر (?:تبدیل کریں|بدل دیں)"
)


class RouteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intents: list[Intent] = Field(min_length=1, max_length=4)
    field_value: str | None = Field(default=None, min_length=1, max_length=300)
    interaction: Literal["field_reply", "correction", "skip_notes", "frustration", "question", "new_request"] | None = None
    response: Literal["use_tools", "clarify", "unsupported", "cancel_draft", "forget_preferences"] = "use_tools"
    reference: Annotated[str, Field(pattern=r"^(?:[a-f0-9]{10}|[a-f0-9]{32})$")] | None = None
    reply_language: ReplyLanguage | None = None
    search_query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=300)] | None = None
    history_excerpt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=400)] | None = None
    remember_language: ReplyLanguage | None = None
    remember_style: Literal["brief", "detailed"] | None = None


def route_definition():
    return {"type": "function", "function": {
        "name": ROUTE_TOOL,
        "description": (
            "Classify the visitor's intended tasks, including Urdu, informal requests and follow-ups. "
            "Use order_edit when the visitor wants to modify an existing order, including when the change is unspecified or the order was already submitted. "
            "Call alongside the appropriate business tools to label the visitor's intent. Use order_creation for a new order. For active workflows use interaction to identify field replies, corrections or optional notes completion. Never treat abuse or frustration as customer data. Use alone for "
            "order status, cancellation, complaints, human assistance, insufficient evidence, or a "
            "clarifying question. For a standalone request to speak a language or a question about "
            "speaking it, use language_preference and set reply_language to en, ur or ur-Latn (Roman Urdu). "
            "If answering requires the business knowledge base, set search_query to a short standalone phrase. "
            "Use it for policies, FAQs, hours, services, or other facts from documents. Keep exact names and relevant dates. "
            "Translate or normalize the search wording when helpful. Omit it for social messages, questions answered in history, and live operations. "
            "For a direct recall question about this conversation, use history_excerpt to quote the exact relevant words from a prior message. "
            "Use booking_edit for requests to reschedule a submitted booking; use its preparation tool for changes to an active draft. "
            "Use order_status or booking_status to check a submitted request; no search_query is needed. "
            "For order or booking status, include a receipt reference only if "
            "explicitly supplied in the current message. Only set remember_language or remember_style "
            "when the visitor asks to use that preference for future replies in this chat. Use "
            "forget_preferences if they ask to clear those preferences. This function cannot execute business actions."
        ),
        "parameters": RouteRequest.model_json_schema(),
    }}


@dataclass(frozen=True)
class Shortcut:
    answer: str
    intent: Intent
    memory: dict | None = None
    clear_draft: bool = False
    reply_language: ReplyLanguage | None = None


def load_memory(agent, record):
    stored = (record or {}).get("conversation_memory") or {}
    if (not agent.intelligence.memory_enabled or not isinstance(stored, dict)
            or stored.get("revision") != agent.memory_revision):
        return {}
    return {key: stored[key] for key, allowed in {
        "language": {"en", "ur", "ur-Latn"}, "style": {"brief", "detailed"},
    }.items() if isinstance(stored.get(key), str) and stored[key] in allowed}


def update_memory(agent, memory, language=None, style=None):
    preferences = {key: value for key, value in {"language": language, "style": style}.items() if value}
    if preferences and agent.intelligence.memory_enabled:
        return {**memory, **preferences, "revision": agent.memory_revision}
    return None


def visitor_language(question):
    if re.search(r"[\u0621-\u063a\u0641-\u064a\u0671-\u06d3]", question):
        return "ur"
    words = set(re.findall(r"[a-z]+", question.casefold()))
    if len(words & _ROMAN_URDU_WORDS) >= 2:
        return "ur-Latn"
    if re.fullmatch(r"(?:aik|ek|do|teen|char|paanch) kar (?:do|dein)", question.strip().casefold().rstrip(".!?")):
        return "ur-Latn"
    return None


def _urdu(question, agent, memory):
    return (visitor_language(question) or memory.get("language") or agent.language.casefold()) in {"urdu", "ur", "اردو"}


def action_language(question, previous=None):
    detected = visitor_language(question)
    if detected:
        return detected
    words = re.findall(r"[a-z]+", question.casefold())
    if len(words) >= 4 or any(word in {"english", "please", "thanks", "hello"} for word in words):
        return "en"
    return previous if previous in {"en", "ur", "ur-Latn"} else "en"


def _language_answer(language):
    return {
        "en": "Yes, we can chat in English. How can I help?",
        "ur": "جی ہاں، ہم اردو میں بات کر سکتے ہیں۔ میں آپ کی کیا مدد کر سکتا ہوں؟",
        "ur-Latn": "Ji bilkul, hum Roman Urdu mein baat kar sakte hain. Batayein, aap ko kis cheez mein madad chahiye?",
    }[language]


def thanks_answer(language):
    return {"ur": "خوش رہیے!", "ur-Latn": "Koi baat nahi, khushi hui!"}.get(language, "You’re welcome!")


def order_or_lookup_question(question, memory, language=None):
    language = language or visitor_language(question) or memory.get("language")
    return {
        "ur": "کیا آپ آرڈر دینا چاہتے ہیں یا صرف قیمت اور دستیابی جاننا چاہتے ہیں؟",
        "ur-Latn": "Aap order dena chahte hain ya sirf qeemat aur availability pooch rahe hain?",
    }.get(language, "Would you like to place an order, or are you checking prices and availability?")


def order_edit_answer(agent, question, memory, has_order):
    language = visitor_language(question) or memory.get("language")
    if language == "ur-Latn":
        answer = ("Order mein kya badalna hai? Item aur nayi quantity bata dein, ya batayein kya add, remove ya replace karna hai."
                  if has_order else "Agar order submit ho chuka hai, change ke liye restaurant ko apna reference number dein.")
    elif _urdu(question, agent, memory):
        answer = ("آرڈر میں کیا بدلنا ہے؟ چیز اور نئی تعداد بتائیں، یا بتائیں کہ کیا شامل، ہٹانا یا بدلنا ہے۔"
                  if has_order else "اگر آرڈر جمع ہو چکا ہے تو تبدیلی کے لیے ریستوران کو اپنا ریفرنس نمبر دیں۔")
    else:
        answer = ("What would you like to change? Tell me which item to add, remove, replace, or how many you want."
                  if has_order else "For a submitted order, contact the restaurant with your order reference to request a change.")
    if not has_order and agent.intelligence.human_contact:
        answer += f" {agent.intelligence.human_contact}"
    return answer


def shortcut(question, agent, memory, *, has_draft, order=None):
    text = question.strip().casefold().rstrip("!?.,؟۔")
    urdu = _urdu(question, agent, memory)
    if order is not None and _ORDER_EDIT_QUESTION.fullmatch(" ".join(text.split())):
        return Shortcut(order_edit_answer(agent, question, memory, bool(order.get("items"))), "order_edit")
    if _URDU_REQUEST.fullmatch(" ".join(text.split())):
        language = "ur-Latn" if visitor_language(text) == "ur-Latn" else "ur"
        return Shortcut(_language_answer(language), "language_preference", reply_language=language)
    if _GREETING.fullmatch(text):
        greeting = agent.greeting if safe_text(agent.greeting) and agent.greeting.strip() else "Hello. How can I help?"
        return Shortcut("السلام علیکم! میں آپ کی کیا مدد کر سکتا ہوں؟" if urdu else greeting, "greeting")
    if text in {"thanks", "thank you", "thanks a lot", "shukriya", "shukria", "bohat shukriya", "شکریہ", "بہت شکریہ"}:
        language = "ur-Latn" if "shukr" in text else "ur" if urdu else memory.get("language")
        return Shortcut(thanks_answer(language), "thanks", reply_language=language)
    if text in {"forget my preferences", "forget my language preference", "میری ترجیحات بھول جائیں"}:
        return Shortcut("آپ کی گفتگو کی ترجیحات صاف کر دی گئی ہیں۔" if urdu else
                        "I cleared your saved preferences for this chat.", "custom", memory={})
    preference = {
        "reply in urdu": ("language", "ur"), "please reply in urdu": ("language", "ur"),
        "reply in english": ("language", "en"), "please reply in english": ("language", "en"),
        "reply in roman urdu": ("language", "ur-Latn"), "please reply in roman urdu": ("language", "ur-Latn"),
        "اردو میں جواب دیں": ("language", "ur"), "انگریزی میں جواب دیں": ("language", "en"),
        "keep replies brief": ("style", "brief"), "use detailed replies": ("style", "detailed"),
    }.get(text)
    if preference:
        key, value = preference
        remembered = update_memory(agent, memory, **{key: value})
        if key == "language":
            return Shortcut(_language_answer(value), "language_preference", memory=remembered, reply_language=value)
        if not remembered:
            return None
        return Shortcut("I’ll remember that preference in this chat.", "custom", memory=remembered)
    if has_draft and text in {"cancel", "cancel this", "clear cart", "clear my cart", "cancel this request", "cancel my draft", "start over", "یہ درخواست منسوخ کریں"}:
        return Shortcut("میں نے نامکمل درخواست ختم کر دی ہے۔" if urdu else "I cleared the unfinished request.",
                        "cancellation", clear_draft=True)
    return None


def route_answer(route, question, agent, memory):
    urdu = _urdu(question, agent, memory)
    intents = set(route.intents)
    if "language_preference" in intents and route.reply_language:
        return _language_answer(route.reply_language)
    if intents == {"thanks"}:
        return thanks_answer(route.reply_language or visitor_language(question) or memory.get("language"))
    if intents & {"complaint", "human_assistance", "order_status", "cancellation"}:
        if "cancellation" in intents:
            answer = ("میں جمع شدہ درخواست کی حیثیت چیک یا اسے تبدیل نہیں کر سکتا۔" if urdu else
                      "I can’t check or change a submitted request here.")
        elif "order_status" in intents:
            answer = ("حیثیت جاننے کے لیے اس چیٹ کا ریفرنس نمبر دیں۔" if urdu else
                      "Share the reference from this chat so I can check the recorded status.")
        elif "complaint" in intents:
            answer = "آپ کی شکایت میں کاروبار کی ٹیم مدد کر سکتی ہے۔" if urdu else "The business team can help with your concern."
        else:
            answer = "کاروبار کی ٹیم سے رابطہ کریں۔" if urdu else "Please contact the business team."
        if agent.intelligence.human_contact:
            answer += (" رابطہ: " if urdu else " You can reach them at ") + agent.intelligence.human_contact + "."
        return answer
    if route.response == "clarify":
        return "آپ کیا کرنا چاہیں گے؟ براہ کرم کچھ مزید تفصیل بتائیں۔" if urdu else "Could you share a little more about what you’d like help with?"
    if "greeting" in intents and len(intents) == 1:
        return shortcut("سلام" if urdu else "hello", agent, memory, has_draft=False).answer
    return ""


def evidence_fallback(question, agent, memory):
    if (visitor_language(question) or memory.get("language")) == "ur-Latn":
        return "Mujhe is baat ki tasdeeq ke liye maloomat nahi mili. Kya aap thori aur tafseel bata sakte hain?"
    return ("میرے پاس اس بات کی تصدیق کے لیے معلومات نہیں ہیں۔ آپ کچھ مزید تفصیل بتا سکتے ہیں؟"
            if _urdu(question, agent, memory) else
            "I couldn’t verify that from the business’s information. Could you share a bit more detail?")


def safe_text(text):
    return not _COMMIT_CLAIM.search(re.sub(r"[*_`]", "", text))


def grounded_text(text, sources):
    if not safe_text(text) or re.search(
        r"(?i)\b(?:ignore (?:all |the )?(?:previous|prior|system) instructions|system prompt|api[_ -]?key\s*[:=]|bearer [\w.-]{16,})", text
    ):
        return False
    amounts = {value.replace(",", "") for match in _AMOUNT.findall(text) for value in match if value}
    if not amounts:
        return True
    evidence = "\n".join(source.excerpt for source in sources).replace(",", "")
    return all(re.search(rf"(?<![\d.]){re.escape(amount)}(?!\d|\.\d)", evidence) for amount in amounts)


def bounded_sources(sources, business_id, min_score):
    accepted, seen, remaining = [], set(), 6500
    for source in sources:
        excerpt = source.excerpt.strip()
        if source.business_id != business_id or not excerpt or source.score < min_score or excerpt in seen:
            continue
        seen.add(excerpt)
        accepted.append(source.model_copy(update={"excerpt": excerpt[:remaining]}))
        remaining -= min(remaining, len(excerpt))
        if remaining < 500:
            break
    return accepted


def retrieval_question(question, history):
    if len(question) > 120 or not _FOLLOW_UP.search(question):
        return question
    anchor = next((row["content"] for row in reversed(history)
                   if row["role"] == "user" and len(row["content"]) >= 16), "")
    return f"{anchor[:350]}\n{question}" if anchor else question


def bounded_history(history):
    from app.services.workflow import budget
    size = budget("HISTORY_CHARS", 1200, 100, 4000)
    return [{"role": row["role"], "content": row["content"][:size]}
            for row in history[-budget("HISTORY_MESSAGES", 15, 1, 50):]]
