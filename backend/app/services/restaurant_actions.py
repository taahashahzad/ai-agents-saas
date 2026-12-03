"""Restaurant tool implementations backed by tenant-owned Firestore records."""
from datetime import datetime
from itertools import islice
import re
from zoneinfo import ZoneInfo

from app.core.errors import ConflictError
from app.schemas.restaurant import MenuSearch, OrderDraft, OrderLine, ReservationDraft, RestaurantSettings, SlotSearch
from app.services.agent_tools import ToolResult, WidgetTool
from app.services.restaurant_catalog import amount, entries_for, matches, words


def settings_ref(db, business_id):
    return db.collection("businesses").document(business_id).collection("operations").document("restaurant")


def get_settings(db, business_id, transaction=None) -> RestaurantSettings:
    snapshot = settings_ref(db, business_id).get(transaction=transaction)
    return RestaurantSettings.model_validate(snapshot.to_dict() or {})


def _order_matches(entries, text):
    if text.startswith("deal:") or {"deal", "combo", "offer"} & set(words(text)):
        return matches([item for item in entries if item.kind == "deal"], text)
    return (matches([item for item in entries if item.kind == "menu"], text)
            or matches([item for item in entries if item.kind == "deal"], text))


def quote_order(settings: RestaurantSettings, draft: OrderDraft) -> tuple[dict, str]:
    if not settings.orders_enabled:
        raise ConflictError("Online ordering is currently unavailable.")
    entries = entries_for(settings)
    catalog = {item.key: item for item in entries}
    quantities = {}
    for line in draft.items or []:
        found = _order_matches(entries, line.item)
        if len(found) != 1 or not found[0].available or line.quantity is None:
            raise ConflictError("The menu or deal changed. Ask for an updated order before confirming.")
        item = found[0]
        quantities[item.key] = quantities.get(item.key, 0) + line.quantity
        if quantities[item.key] > 99:
            raise ConflictError(f"Please choose 99 or fewer of {item.label}.")
    items = []
    for key, quantity in quantities.items():
        item = catalog[key]
        line = {"id": item.id, "name": item.label, "quantity": quantity, "unit_price_minor": item.price_minor}
        if item.kind == "deal":
            line.update(kind="deal", included_items=item.items)
        items.append(line)
    if not items:
        raise ConflictError("What items and quantities would you like to order?")
    total = sum(item["unit_price_minor"] * item["quantity"] for item in items)
    quote = {"items": items, "total_minor": total, "currency": settings.currency,
             "currency_decimals": settings.currency_decimals}
    lines = [f"- {item['quantity']} × {item['name']}" for item in items]
    return quote, "\n".join([*lines, f"**Total · {amount(total, settings)}**", "Pickup order"])


def slot_usage_ref(db, business_id, key):
    return settings_ref(db, business_id).parent.document(f"slot-{key}")


def _local_now(settings):
    return datetime.now(ZoneInfo(settings.timezone)).replace(tzinfo=None)


def _open_slots(db, business_id, settings, args):
    now = _local_now(settings)
    guests = args.guests or 1
    slots = sorted(
        (slot for slot in settings.slots if (args.date is None or slot.date == args.date)
         and (args.time is None or slot.time == args.time)
         and datetime.combine(slot.date, slot.time) > now and slot.seats >= guests),
        key=lambda slot: slot.key,
    )
    for start in range(0, len(slots), 20):
        batch = slots[start:start + 20]
        refs = [slot_usage_ref(db, business_id, slot.key) for slot in batch]
        counts = {snap.reference.path: (snap.to_dict() or {}).get("guests", 0) for snap in db.get_all(refs)}
        for slot, ref in zip(batch, refs):
            remaining = slot.seats - counts.get(ref.path, 0)
            if remaining >= guests:
                yield f"- {slot.date:%Y-%m-%d} at {slot.time:%H:%M} · {remaining} seats left"


def _slots(db, business_id, settings, args):
    if not settings.reservations_enabled:
        return ToolResult("Online reservations are turned off.")
    lines = list(islice(_open_slots(db, business_id, settings, args), 5))
    if not lines:
        when = f" on {args.date}" if args.date else ""
        if args.time:
            when += f" at {args.time:%H:%M}"
        return ToolResult(f"There are no matching reservation slots{when} ({settings.timezone}).")
    return ToolResult("\n".join([f"Available reservation times ({settings.timezone})", *lines]))


def check_reservation(db, business_id, settings, draft: ReservationDraft, transaction=None):
    if not settings.reservations_enabled:
        raise ConflictError("Online reservations are currently unavailable.")
    key = f"{draft.date.isoformat()}T{draft.time:%H:%M}"
    slot = next((slot for slot in settings.slots if slot.key == key), None)
    local_now = _local_now(settings)
    if slot is None or datetime.combine(draft.date, draft.time) <= local_now:
        raise ConflictError("That time is unavailable. What other date and time work for you?")
    usage_ref = slot_usage_ref(db, business_id, key)
    usage = (usage_ref.get(transaction=transaction).to_dict() or {}).get("guests", 0)
    if usage + draft.guests > slot.seats:
        raise ConflictError("There aren't enough seats at that time. What other time works for you?")
    return usage_ref, usage


def describe_reservation(settings: RestaurantSettings, draft: ReservationDraft) -> str:
    return f"{draft.name} · {draft.guests} guests · {draft.date:%Y-%m-%d} at {draft.time:%H:%M} ({settings.timezone})"


def confirm_order(db, business_id, settings, draft, proposal, transaction):
    quote, summary = quote_order(settings, draft)
    if quote != proposal["details"]:
        raise ConflictError("The menu or price changed. Ask me for an updated order before confirming.")
    return quote, summary


def confirm_reservation(db, business_id, settings, draft, proposal, transaction):
    if settings.timezone != proposal["details"]["timezone"]:
        raise ConflictError("The business timezone changed. Please request a new reservation.")
    usage_ref, usage = check_reservation(db, business_id, settings, draft, transaction)
    transaction.set(usage_ref, {"guests": usage + draft.guests})
    return proposal["details"], describe_reservation(settings, draft)


def _catalog_options(settings, query, kind):
    entries = [item for item in entries_for(settings) if item.kind == kind]
    if kind == "deal" and query and set(words(query)) <= {
        "all", "any", "available", "current", "deal", "special", "offer", "combo", "bundle", "discount",
    }:
        query = None
    found = matches(entries, query, browse=True) if query else entries
    available = [item for item in found if item.available]
    if kind == "deal" and not available:
        return ToolResult("There are no available deals matching that request.")
    if not found:
        return ToolResult("I couldn't find a matching menu item.")
    if settings.orders_enabled and available:
        answer = "Here are the available deals." if kind == "deal" else "Here are the matching menu items."
        return ToolResult(answer, options=[item.option(settings) for item in available])
    lines = [f"- {item.label} · {amount(item.price_minor, settings)}"
             + ("" if item.available else " (unavailable)") for item in found]
    if not settings.orders_enabled:
        lines.append("Online pickup ordering is turned off.")
    return ToolResult("\n".join(lines))


def _menu(db, business_id, settings, args):
    return _catalog_options(settings, args.query, "menu")


def _deals(db, business_id, settings, args):
    return _catalog_options(settings, args.query, "deal")


def _order(db, business_id, settings, draft):
    if not settings.orders_enabled:
        return ToolResult("Online pickup ordering is turned off.")
    entries = entries_for(settings)
    if not draft.items:
        return ToolResult(
            "What would you like to order?",
            options=[item.option(settings) for item in entries if item.kind == "menu" and item.available],
        )
    pending = []
    for index, line in enumerate(draft.items):
        found = _order_matches(entries, line.item)
        available = [item for item in found if item.available]
        if not available:
            if found:
                label = found[0].label if len(found) == 1 else line.item
                return ToolResult(f"{label} is unavailable. What would you like instead?")
            if line.item.startswith(("menu:", "deal:")):
                return ToolResult("That option is no longer on the menu. What would you like instead?")
            return ToolResult(f"I couldn't match {line.item} to the menu. Which menu item did you mean?")
        if len(available) > 1:
            return ToolResult(
                f"Which {line.item} would you like?",
                options=[item.option(settings) for item in available], choice_line=index,
            )
        item = available[0]
        line.item = item.key
        if line.quantity is None:
            pending.append(f"{item.label} ({amount(item.price_minor, settings)} each)")
    if pending:
        return ToolResult(f"How many of each would you like? {', '.join(pending)}.")
    quote, summary = quote_order(settings, draft)
    return ToolResult(summary, details=quote)


_QUANTITIES = dict(zip("one two three four five six seven eight nine ten".split(), range(1, 11)))
_QUANTITY = r"(?:[1-9][0-9]?|one|two|three|four|five|six|seven|eight|nine|ten)"


def _count(value):
    return int(value) if value.isdecimal() else _QUANTITIES[value]


def order_follow_up(settings, state, text, selected_key=None):
    """Resolve an offered option or a quantity directly against the saved draft."""
    draft = OrderDraft.model_validate(state["draft"])
    lines = draft.items or []
    text = text.casefold().strip().rstrip(".!")
    text = re.sub(r"^(?:i(?:'d| would) like|i'll take|i want|give me|can i (?:get|have))\s+(?:the\s+)?", "", text)
    text = re.sub(r",?\s+please$", "", text)
    entries = entries_for(settings)
    index = state.get("choice_line")
    quantity = None
    if selected_key:
        item = selected_key
    else:
        offered = {choice["key"] for choice in state.get("options", [])}
        candidates = [entry for entry in entries if entry.key in offered]
        if not offered:
            # Conversations started before the catalog buttons may still hold an unresolved name.
            for position, line in enumerate(lines):
                found = _order_matches(entries, line.item)
                if len(found) > 1:
                    candidates, index = found, position
                    break
        found = matches(candidates, text)
        if not found and candidates:
            requested = re.fullmatch(rf"({_QUANTITY})\s+(.+)", text)
            if requested:
                text = requested[2]
                found = matches(candidates, text)
                quantity = _count(requested[1])
        if found:
            item = found[0].key if len(found) == 1 else text
            if len(found) > 1 and index is not None:
                narrowed = " ".join(dict.fromkeys([*words(lines[index].item), *words(text)]))
                if len(narrowed) <= 100:
                    item = narrowed
        else:
            count = re.fullmatch(_QUANTITY, text)
            missing = [line for line in lines if line.quantity is None and len(_order_matches(entries, line.item)) == 1]
            if count and len(missing) == 1 and not candidates:
                missing[0].quantity = _count(count[0])
                return draft.model_dump()
            return None
    if index is None:
        if len(lines) >= 20:
            raise ConflictError("Please keep this order to 20 item lines.")
        lines.append(OrderLine(item=item, quantity=quantity))
    else:
        line = lines[index]
        lines[index] = OrderLine(item=item, quantity=quantity or line.quantity)
    return OrderDraft(items=lines).model_dump()


def _reservation(db, business_id, settings, draft):
    if not settings.reservations_enabled:
        return ToolResult("Online reservations are turned off.")
    questions = {
        "name": "What name should I put on the reservation?",
        "date": "What date would you like to reserve?",
        "time": "What time would you like to reserve?",
        "guests": "How many guests will be joining?",
    }
    for field, question in questions.items():
        if getattr(draft, field) is None:
            return ToolResult(question)
    try:
        check_reservation(db, business_id, settings, draft)
    except ConflictError as exc:
        alternatives = _slots(db, business_id, settings, SlotSearch(date=draft.date, guests=draft.guests))
        return ToolResult(f"{exc.message}\n\n{alternatives.answer}")
    return ToolResult(describe_reservation(settings, draft),
                      details={**draft.model_dump(mode="json"), "timezone": settings.timezone})


def build_registry(db, business_id, transaction=None):
    settings = get_settings(db, business_id, transaction)
    tools = []
    if settings.menu:
        tools.append(WidgetTool(
            "check_menu", "Look up current menu items, prices and availability. Use this for menu questions. "
            "Pass an item name, category, or desired size, or omit query to show the menu.", MenuSearch, _menu,
            explicit_intent=r"\b(?:show|see|view|what(?:'s| is) on)\b[^.?!]*\bmenu\b",
            choice_tool="prepare_order",
        ))
        tools.append(WidgetTool(
            "check_deals", "Look up real restaurant deals, bundle contents, and prices. Call for specials, "
            "deals, discounts, offers, or combos. Omit query to list all deals.", MenuSearch, _deals,
            explicit_intent=r"\b(?:deals?|specials|offers|combos|bundles|discounts?)\b",
            choice_tool="prepare_order",
        ))
        tools.append(WidgetTool(
            "prepare_order", "Collect items and quantities, check availability and quote a pickup order. "
            "Send the customer's item wording even when generic (such as pizza), or a chosen item ID. "
            "The server lists priced choices for generic or ambiguous items. Preserve earlier items and quantities. "
            "Use null for a missing quantity instead of asking about it before the server checks variants.",
            OrderDraft, _order, confirm_order if settings.orders_enabled else None,
            "Pickup order placed", "received",
            explicit_intent=r"\b(?:(?:want|would like|need) to (?:order|buy)|(?:can|could|may) i (?:order|buy)|"
                            r"place (?:an?|my) (?:pickup )?order)\b|^order\s+(?!status\b|history\b|number\b|id\b)",
            follow_up=order_follow_up,
        ))
    if settings.slots:
        today = _local_now(settings).date()
        tools.append(WidgetTool(
            "check_reservation_slots", "Check upcoming reservation times and current seat counts. Use for availability "
            f"questions. The local date is {today} ({settings.timezone}). Omit unknown date, time, and guest count.",
            SlotSearch, _slots, explicit_intent=r"\b(?:available|open) (?:tables|slots|reservation times)\b|"
            r"\b(?:table|reservation|slot) availability\b|\bwhat (?:slots|times)\b[^.?!]*\bavailable\b|"
            r"\b(?:do you have|is there) (?:an? |any )?(?:table|tables|reservation slots?)\b",
        ))
        tools.append(WidgetTool(
            "prepare_reservation",
            f"Collect details and check availability for a reservation. The local date is {today} "
            f"and timezone is {settings.timezone}. Only send fields supplied by the visitor, including "
            "any requested changes. Never books a reservation.",
            ReservationDraft, _reservation, confirm_reservation if settings.reservations_enabled else None,
            "Reservation confirmed",
            explicit_intent=r"\b(?:book|reserve) (?:a |an |one |my )?(?:table|reservation|seats?)\b|"
            r"\b(?:make|want|need) (?:a |my )reservation\b",
        ))
    return settings, {tool.name: tool for tool in tools}
