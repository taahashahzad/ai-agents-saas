"""Restaurant tool implementations backed by tenant-owned Firestore records."""
from datetime import datetime, timedelta
from itertools import islice
import re
from zoneinfo import ZoneInfo

from app.core.errors import ConflictError
from app.schemas.restaurant import MenuSearch, OrderDraft, OrderInput, OrderLine, ReservationDraft, RestaurantSettings, SlotSearch
from app.services.agent_intelligence import visitor_language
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
    delivery = draft.fulfillment == "delivery"
    if delivery and not settings.delivery_enabled:
        raise ConflictError("Delivery is unavailable. Only pickup orders can be submitted.")
    if delivery and (not draft.name or not draft.address):
        raise ConflictError("Please provide a delivery name and address before confirming.")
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
    if delivery:
        total += settings.delivery_fee_minor
    quote = {"items": items, "total_minor": total, "currency": settings.currency,
             "currency_decimals": settings.currency_decimals}
    lines = [f"- {item['quantity']} × {item['name']}" for item in items]
    if delivery:
        quote.update(fulfillment="delivery", name=draft.name, address=draft.address,
                     delivery_fee_minor=settings.delivery_fee_minor)
        lines.extend([f"Delivery fee · {amount(settings.delivery_fee_minor, settings)}", f"Delivery for {draft.name} · {draft.address}"])
    elif draft.name:
        quote["name"] = draft.name
        lines.append(f"Pickup for {draft.name}")
    else:
        lines.append("Pickup order")
    return quote, "\n".join([*lines, f"**Total · {amount(total, settings)}**"])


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


_CHEAPEST_MENU = re.compile(
    r"(?:(?:(?:aap|ap) ?(?:ka|ke|k) |(?:aapke|apke) )?menu (?:me|mein|main) "
    r"(?:sab ?se ?sast[ai]|cheapest) (?:kya|kia) ?(?:hai|he|hy)?"
    r"|(?:what(?:'s| is) )?(?:the |your )?cheapest (?:menu item|(?:item )?on (?:the |your )?menu)"
    r"|(?:آپ کے )?مینو میں سب سے سست[ای](?: چیز| آئٹم)? کیا ہے)"
)


def _direct_menu_request(text):
    normalized = " ".join(text.casefold().split()).rstrip("?.!؟۔ ")
    if _CHEAPEST_MENU.fullmatch(normalized):
        return {"sort_by": "lowest_price", "reply_language": visitor_language(text) or "en"}
    return None


def _lowest_price(settings, items, language):
    cheapest = min(items, key=lambda item: (item.price_minor, item.label.casefold(), item.key), default=None)
    if cheapest is None:
        return ToolResult({
            "en": "There are no available items matching that request.",
            "ur": "اس وقت اس درخواست سے ملتی کوئی چیز دستیاب نہیں ہے۔",
            "ur-Latn": "Is waqt aap ki request se milti koi cheez available nahi hai.",
        }[language])
    name, price = cheapest.label, amount(cheapest.price_minor, settings)
    return ToolResult({
        "en": f"The cheapest available option is **{name}** at **{price}**.",
        "ur": f"سب سے سستی دستیاب چیز **{name}** ہے، جس کی قیمت **{price}** ہے۔",
        "ur-Latn": f"Sab se sasta available option **{name}** hai, jis ki qeemat **{price}** hai.",
    }[language])


def _catalog_options(settings, args, kind):
    query = args.query
    entries = [item for item in entries_for(settings) if item.kind == kind]
    if kind == "deal" and query and set(words(query)) <= {
        "all", "any", "available", "current", "deal", "special", "offer", "combo", "bundle", "discount",
    }:
        query = None
    found = matches(entries, query, browse=True) if query else entries
    available = [item for item in found if item.available]
    if args.sort_by == "lowest_price":
        return _lowest_price(settings, available, args.reply_language)
    if args.quantity is not None:
        if not available:
            return ToolResult("I couldn't find an available item matching that price request.")
        lines = [f"- {args.quantity} × {item.label} · {amount(item.price_minor * args.quantity, settings)}"
                 for item in available[:5]]
        return ToolResult("\n".join(lines))
    if kind == "deal" and not available:
        return ToolResult("There are no available deals matching that request.")
    if not found:
        return ToolResult("I couldn't find a matching menu item.")
    if query and len(found) == 1 and kind == "menu":
        item = found[0]
        price = amount(item.price_minor, settings)
        if not item.available:
            return ToolResult(f"**{item.label}** is currently unavailable.")
        answer = {
            "ur": f"**{item.label}** دستیاب ہے۔ قیمت **{price}** ہے۔",
            "ur-Latn": f"**{item.label}** available hai. Is ki qeemat **{price}** hai.",
        }.get(args.reply_language, f"**{item.label}** is available for **{price}**.")
        return ToolResult(answer + (f"\n\n{item.description}" if item.description else ""))
    if kind == "deal":
        found = available
    shown = found[:6]
    lines = [f"- {item.label} · {amount(item.price_minor, settings)}"
             + ("" if item.available else " (unavailable)")
             + (f" · {item.description}" if item.description and (kind == "deal" or query and len(found) <= 2) else "")
             for item in shown]
    heading = "Here are the available deals." if kind == "deal" else "Here are the matching menu items."
    if len(found) > len(shown):
        lines.append("Tell me what kind of item you’re looking for and I’ll narrow it down.")
    return ToolResult("\n".join([heading, *lines]))


def _menu(db, business_id, settings, args):
    return _catalog_options(settings, args, "menu")


def _deals(db, business_id, settings, args):
    return _catalog_options(settings, args, "deal")


def _order(db, business_id, settings, draft):
    if draft.fulfillment == "delivery" and not settings.delivery_enabled:
        return ToolResult("We can prepare a pickup order. Would you like to pick it up?", missing_fields=("fulfillment",))
    if not settings.orders_enabled:
        return ToolResult("Online pickup ordering is turned off.")
    entries = entries_for(settings)
    if not draft.items:
        return ToolResult(
            "What would you like to order?",
            missing_fields=("items",),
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
                "Which one did you mean? Tell me the item name or size.",
                options=[item.option(settings) for item in available[:5]], choice_line=index,
                missing_fields=("items",),
            )
        item = available[0]
        line.item = item.key
        if line.quantity is None:
            pending.append(f"{item.label} ({amount(item.price_minor, settings)} each)")
    if pending:
        return ToolResult(f"How many of each would you like? {', '.join(pending)}.", missing_fields=("quantities",))
    if settings.delivery_enabled and draft.fulfillment is None:
        return ToolResult("Would you like pickup or delivery?", missing_fields=("fulfillment",))
    if draft.fulfillment == "delivery":
        questions = {"name": "What name should I put on the delivery?", "address": "What is the delivery address?"}
        missing = tuple(field for field in questions if not getattr(draft, field))
        if missing:
            return ToolResult(questions[missing[0]], missing_fields=missing)
    quote, summary = quote_order(settings, draft)
    return ToolResult(summary, details=quote)


_QUANTITIES = dict(zip("one two three four five six seven eight nine ten".split(), range(1, 11)))
_QUANTITY = r"(?:[1-9][0-9]?|one|two|three|four|five|six|seven|eight|nine|ten)"
_URDU_COUNTS = {"aik": 1, "ek": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5,
                "ایک": 1, "دو": 2, "تین": 3, "چار": 4, "پانچ": 5}


def _count(value):
    return int(value) if value.isdecimal() else _QUANTITIES[value]


def _update_order(settings, saved, data):
    edits = OrderInput.model_validate(data).edits
    fields = {**saved, **{key: value for key, value in data.items() if key != "edits"}}
    if not edits:
        return OrderDraft.model_validate(fields)
    if not saved.get("items"):
        raise ConflictError("There is no draft order to edit. What would you like to order?")
    entries = entries_for(settings)
    lines = OrderDraft.model_validate(saved).items.copy()
    for edit in edits:
        if edit.operation == "add":
            lines.append(OrderLine(item=edit.item, quantity=edit.quantity))
            continue
        keys = {entry.key for entry in _order_matches(entries, edit.item)}
        positions = [index for index, line in enumerate(lines) if line.item in keys or line.item.casefold() == edit.item.casefold()]
        targets = {lines[index].item for index in positions}
        if len(targets) != 1:
            raise ConflictError(f"Which item in your order should I change? I couldn't identify a single match for {edit.item}.")
        first = positions[0]
        original = lines[first]
        quantity = edit.quantity
        quantities = [lines[index].quantity for index in positions]
        previous_total = sum(quantities) if all(value is not None for value in quantities) else None
        remaining = None
        if edit.split_quantity is not None:
            if previous_total is None or edit.split_quantity >= previous_total:
                raise ConflictError("How many units should stay as they are, and how many should change?")
            quantity = edit.split_quantity
            remaining = previous_total - quantity
        elif edit.operation == "replace" and quantity is None:
            quantity = previous_total
        if quantity is not None and quantity > 99:
            raise ConflictError("How many of the replacement would you like? Choose 99 or fewer.")
        for index in reversed(positions):
            del lines[index]
        if edit.operation != "remove":
            lines.insert(first, OrderLine(item=edit.replacement or original.item, quantity=quantity))
        if remaining:
            lines.insert(first, OrderLine(item=original.item, quantity=remaining))
    if len(lines) > 20:
        raise ConflictError("Please keep this order to 20 item lines.")
    fields["items"] = lines or None
    return OrderDraft.model_validate(fields)


def _explicit_order_edit(text):
    if re.search(r"[;\n]|\b(?:and|then|also)\s+(?:add|remove|replace|swap|change|set|make|drop)\b", text):
        return None
    change = re.fullmatch(r"(?:replace|swap) (.{1,100}?) (?:with|for) (.{1,100})", text)
    if change:
        return {"edits": [{"operation": "replace", "item": change[1], "replacement": change[2]}]}
    change = re.fullmatch(rf"(?:change|set|make) (.{1,100}?) (?:quantity |qty )?to ({_QUANTITY})", text)
    if change:
        return {"edits": [{"operation": "set_quantity", "item": change[1], "quantity": _count(change[2])}]}
    change = re.fullmatch(r"(?:remove|drop) (.{1,100}) from (?:my |the )?order", text)
    if change:
        return {"edits": [{"operation": "remove", "item": change[1]}]}
    change = re.fullmatch(rf"add ({_QUANTITY}) (.{1,100}) to (?:my |the )?order", text)
    if change:
        return {"edits": [{"operation": "add", "item": change[2], "quantity": _count(change[1])}]}
    return None


def order_follow_up(settings, state, text, selected_key=None):
    """Resolve an offered option or a quantity directly against the saved draft."""
    draft = OrderDraft.model_validate(state["draft"])
    lines = draft.items or []
    text = text.casefold().strip().rstrip(".!")
    text = re.sub(r"^(?:i(?:'d| would) like|i'll take|i want|give me|can i (?:get|have))\s+(?:the\s+)?", "", text)
    text = re.sub(r",?\s+please$", "", text)
    if not selected_key and len(lines) == 1:
        english = re.fullmatch(rf"make it ({_QUANTITY})", text)
        urdu = re.fullmatch(r"(\w+) (?:kar (?:do|dein)|کر (?:دو|دیں))", text)
        quantity = _count(english[1]) if english else _URDU_COUNTS.get(urdu[1]) if urdu else None
        if quantity:
            return {"edits": [{"operation": "set_quantity", "item": lines[0].item, "quantity": quantity}]}
    if not selected_key and lines and text in {"delivery", "deliver", "ڈیلیوری"}:
        return {"fulfillment": "delivery"}
    if not selected_key and lines and text in {"pickup", "pick up", "پک اپ"}:
        return {"fulfillment": "pickup"}
    if not selected_key and lines and (edit := _explicit_order_edit(text)):
        return edit
    if draft.fulfillment == "delivery" and not settings.delivery_enabled and text in {"yes", "yes, pickup"}:
        draft.fulfillment = "pickup"
        return draft.model_dump()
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
            phrasing = re.sub(r"\s+(?:wala|wali|walay)(?: de dein)?$", "", text)
            if phrasing != text:
                text = phrasing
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
            count = _count(count[0]) if count else _URDU_COUNTS.get(text)
            missing = [line for line in lines if line.quantity is None and len(_order_matches(entries, line.item)) == 1]
            if count and len(missing) == 1 and not candidates:
                missing[0].quantity = count
                return draft.model_dump()
            return None
    if index is None:
        if len(lines) >= 20:
            raise ConflictError("Please keep this order to 20 item lines.")
        lines.append(OrderLine(item=item, quantity=quantity))
    else:
        line = lines[index]
        lines[index] = OrderLine(item=item, quantity=quantity or line.quantity)
    draft.items = lines
    return draft.model_dump()


def _reservation(db, business_id, settings, draft):
    if not settings.reservations_enabled:
        return ToolResult("Online reservations are turned off.")
    questions = {
        "name": "What name should I put on the reservation?",
        "date": "What date would you like to reserve?",
        "time": "What time would you like to reserve?",
        "guests": "How many guests will be joining?",
    }
    missing = tuple(field for field in questions if getattr(draft, field) is None)
    if missing:
        return ToolResult(questions[missing[0]], missing_fields=missing)
    try:
        check_reservation(db, business_id, settings, draft)
    except ConflictError as exc:
        alternatives = _slots(db, business_id, settings, SlotSearch(date=draft.date, guests=draft.guests))
        return ToolResult(f"{exc.message}\n\n{alternatives.answer}")
    return ToolResult(describe_reservation(settings, draft),
                      details={**draft.model_dump(mode="json"), "timezone": settings.timezone})


def _reservation_follow_up(settings, state, text, selected_key=None):
    text = text.strip().casefold().rstrip(".!?؟۔")
    if text in {"today", "aaj", "آج", "tomorrow", "kal", "کل"}:
        offset = int(text in {"tomorrow", "kal", "کل"})
        return {"date": (_local_now(settings).date() + timedelta(days=offset)).isoformat()}
    return None


def build_registry(db, business_id, transaction=None):
    settings = get_settings(db, business_id, transaction)
    tools = []
    if settings.menu:
        tools.append(WidgetTool(
            "check_menu", "Look up current menu items, prices and availability. Use this for menu questions. "
            "For cheapest, most affordable, or sab se sasta, set sort_by to lowest_price. "
            "Only set query for a named item, category, or size, never to the whole question or a word like cheapest. "
            "Set quantity when the visitor asks how much multiple units cost without placing an order. "
            "Set reply_language to match the visitor, including ur-Latn for Roman Urdu. "
            "An omitted query with no sort_by browses the full menu.", MenuSearch, _menu,
            intent="product_inquiry", parallel_safe=True, direct_arguments=_direct_menu_request,
        ))
        tools.append(WidgetTool(
            "check_deals", "Look up real restaurant deals, bundle contents, and prices. Call for specials, "
            "deals, discounts, offers, or combos. Set sort_by to lowest_price for the cheapest deal. "
            "Omit query for all deals and use reply_language for ranked answers.", MenuSearch, _deals,
            intent="price_inquiry", parallel_safe=True,
        ))
        tools.append(WidgetTool(
            "prepare_order", "Collect items and quantities, check availability and quote a pickup order. "
            "Use only when the visitor clearly wants to place or continue an order. Include order_creation or order_edit in route_conversation. "
            "Use the matching catalog key when the item and variant are clear. Use the visitor’s item wording if they only give a category or ambiguous name. "
            "The server asks the visitor to reply in chat if the item or size is unclear. Preserve earlier items and quantities. "
            "Use null for a missing quantity. To revise an active order, send edits only: add, remove, replace, or set_quantity. "
            "Use the saved item name or key as the edit target. Only send items for a new order or an explicit full restart. "
            "If changing one unit from a multi-unit item, use operation replace with split_quantity and preserve the remaining units. "
            "Set fulfillment when the visitor mentions delivery or pickup. "
            "Collect the delivery name and address only when supplied by the visitor. "
            f"Delivery is {'enabled' if settings.delivery_enabled else 'unavailable'} for this restaurant.",
            OrderInput, _order, confirm_order if settings.orders_enabled else None,
            "Pickup order placed", "received",
            follow_up=order_follow_up,
            intent="order_creation", update_draft=_update_order, text_choices=True,
        ))
    if settings.slots:
        today = _local_now(settings).date()
        tools.append(WidgetTool(
            "check_reservation_slots", "Check upcoming reservation times and current seat counts. Use for availability "
            f"questions. The local date is {today} ({settings.timezone}). Omit unknown date, time, and guest count.",
            SlotSearch, _slots,
            intent="availability", parallel_safe=True,
        ))
        tools.append(WidgetTool(
            "prepare_reservation",
            f"Collect details and check availability for a reservation. The local date is {today} "
            f"and timezone is {settings.timezone}. Only send fields supplied by the visitor, including "
            "any requested changes. Never books a reservation.",
            ReservationDraft, _reservation, confirm_reservation if settings.reservations_enabled else None,
            "Reservation confirmed",
            intent="reservation", follow_up=_reservation_follow_up,
        ))
    return settings, {tool.name: tool for tool in tools}
