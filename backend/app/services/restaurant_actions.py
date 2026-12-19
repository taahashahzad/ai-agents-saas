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
    dine_in = draft.fulfillment == "dine_in"
    if dine_in and not settings.dine_in_enabled:
        raise ConflictError("Dine-in ordering is unavailable. Choose another fulfillment method.")
    if (settings.delivery_enabled or settings.dine_in_enabled) and not draft.fulfillment:
        raise ConflictError("Please select a fulfillment method.")
    if delivery and settings.delivery_zones and not any(
        re.search(r"(?<!\w)" + re.escape(zone) + r"(?!\w)", draft.address or "", re.I)
        for zone in settings.delivery_zones
    ):
        raise ConflictError("Please include a supported delivery zone in the address: " + ", ".join(settings.delivery_zones))
    now = _local_now(settings)
    requested = now
    if draft.requested_date or draft.requested_time:
        if not settings.scheduling_enabled or not draft.requested_date or not draft.requested_time or draft.requested_time.tzinfo:
            raise ConflictError("Scheduled orders require an enabled date and local time.")
        requested = datetime.combine(draft.requested_date, draft.requested_time)
        if not now + timedelta(minutes=settings.preparation_minutes) <= requested <= now + timedelta(days=settings.advance_days):
            raise ConflictError("Please choose a later available order time within the booking window.")
    if not operating(settings, requested, 0):
        raise ConflictError("The restaurant is closed at that time. Please choose an open time.")
    if delivery and not settings.delivery_enabled:
        raise ConflictError("Delivery is unavailable. Only pickup orders can be submitted.")
    if delivery and (not draft.name or not draft.address):
        raise ConflictError("Please provide a delivery name and address before confirming.")
    if not settings.orders_enabled:
        raise ConflictError("Online ordering is currently unavailable.")
    entries = entries_for(settings)
    catalog = {item.key: item for item in entries}
    quantities = {}
    menu = {item.id: item for item in settings.menu}
    for line in draft.items or []:
        found = _order_matches(entries, line.item)
        if len(found) != 1 or not found[0].available or line.quantity is None:
            raise ConflictError("The menu or deal changed. Ask for an updated order before confirming.")
        item = found[0]
        if line.addons and (item.kind != "menu" or not set(line.addons) <= set(menu[item.id].addons)
                            or len(line.addons) != len(set(line.addons)) or any(not menu[k].available for k in line.addons)):
            raise ConflictError(f"Please select available add-ons for {item.label}.")
        key = (item.key, tuple(sorted(line.addons)))
        quantities[key] = quantities.get(key, 0) + line.quantity
        if quantities[key] > 99:
            raise ConflictError(f"Please choose 99 or fewer of {item.label}.")
    items = []
    for (key, extras), quantity in quantities.items():
        item = catalog[key]
        line = {"id": item.id, "name": item.label, "quantity": quantity, "unit_price_minor": item.price_minor}
        if extras:
            line["addons"] = [{"id": k, "name": menu[k].name, "price_minor": menu[k].price_minor} for k in extras]
            line["name"] += " + " + ", ".join(menu[k].name for k in extras)
            line["unit_price_minor"] += sum(menu[k].price_minor for k in extras)
        if item.kind == "deal":
            line.update(kind="deal", included_items=item.items)
        items.append(line)
    if not items:
        raise ConflictError("What items and quantities would you like to order?")
    total = sum(item["unit_price_minor"] * item["quantity"] for item in items)
    subtotal = total
    if subtotal < settings.minimum_minor:
        raise ConflictError(f"The minimum order is {amount(settings.minimum_minor, settings)}. What would you like to add?")
    discount = (subtotal * settings.discount_bps + 5000) // 10000
    tax = ((subtotal - discount) * settings.tax_bps + 5000) // 10000
    total = subtotal - discount + tax + (settings.delivery_fee_minor if delivery else 0)
    quote = {"items": items, "total_minor": total, "currency": settings.currency,
             "currency_decimals": settings.currency_decimals}
    quote.update(subtotal_minor=subtotal, discount_minor=discount, tax_minor=tax, fulfillment=draft.fulfillment or "pickup")
    lines = [f"- {item['quantity']} × {item['name']} · {amount(item['unit_price_minor'], settings)} each" for item in items]
    lines.append(f"Subtotal · {amount(subtotal, settings)}")
    if discount:
        lines.append(f"Discount · −{amount(discount, settings)}")
    if tax:
        lines.append(f"Tax · {amount(tax, settings)}")
    if draft.requested_date:
        quote.update(requested_date=str(requested.date()), requested_time=str(requested.time()), timezone=settings.timezone)
        lines.append(f"Requested for {requested:%Y-%m-%d %H:%M} ({settings.timezone})")
    if settings.preparation_minutes:
        lines.append(f"Estimated preparation · {settings.preparation_minutes} min")
    if delivery:
        quote.update(fulfillment="delivery", name=draft.name, address=draft.address,
                     delivery_fee_minor=settings.delivery_fee_minor)
        lines.extend([f"Delivery fee · {amount(settings.delivery_fee_minor, settings)}", f"Delivery for {draft.name} · {draft.address}"])
    elif dine_in:
        lines.append("Dine-in order")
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


def operating(settings, moment, minutes):
    if moment.date() in settings.blocked_dates:
        return False
    start = moment.hour * 60 + moment.minute
    end = start + max(minutes, 1)
    def bounds(hours):
        first = hours.start.hour * 60 + hours.start.minute
        return first, first + hours.minutes
    if settings.weekly_hours and not any(
        h.weekday == moment.weekday() and bounds(h)[0] <= start and end <= bounds(h)[1]
        for h in settings.weekly_hours
    ):
        return False
    return end <= 1440 and not any(h.weekday == moment.weekday() and start < bounds(h)[1] and bounds(h)[0] < end
                                   for h in settings.closures)


def day_ref(db, business_id, day):
    return settings_ref(db, business_id).parent.document(f"tables-{day}")


def times(settings, day):
    if settings.slots:
        return {slot.time: slot.seats for slot in settings.slots if slot.date == day}
    hours = next((h for h in settings.weekly_hours if h.weekday == day.weekday()), None)
    if not hours:
        return {}
    capacity = sum(t.seats for t in settings.tables)
    first = datetime.combine(day, hours.start)
    return {(first + timedelta(minutes=i)).time(): capacity for i in range(0, hours.minutes, settings.interval_minutes)}


def allocate(settings, args, moment, capacity, ledger, used, now):
    guests = args.guests or 1
    duration = settings.duration_minutes + settings.buffer_minutes
    if guests > settings.max_party:
        raise ConflictError(f"Please choose a party of up to {settings.max_party}.")
    if (moment <= now or moment < now + timedelta(minutes=settings.advance_minutes)
            or (moment.date() - now.date()).days > settings.advance_days or not capacity
            or not operating(settings, moment, duration)):
        raise ConflictError("That time is unavailable. What other date and time work for you?")
    start = moment.hour * 60 + moment.minute
    occupied = [row for row in ledger.values() if row["start"] < start + duration and start < row["end"]]
    # Legacy exact-slot counters include modern bookings. Count that subset only once.
    legacy = max(0, used - sum(row["guests"] for row in occupied if row["start"] == start))
    free = capacity - legacy - sum(row["guests"] for row in occupied)
    if free < guests:
        raise ConflictError("There aren't enough seats at that time. What other time works for you?")
    tables = {t.id: t for t in settings.tables if (not args.area or args.area == t.area)
              and (not args.location or args.location.casefold() == t.location.casefold())}
    busy = {key for row in occupied for key in row["tables"]}
    groups = [[key] for key in tables] + settings.combinations
    candidates = [(sum(tables[k].seats for k in group), group) for group in groups
                  if all(k in tables and k not in busy for k in group)]
    choices = [(size, group) for size, group in candidates if size >= guests]
    if (settings.tables or args.location or args.area) and (not choices or legacy or any(not r["tables"] for r in occupied)):
        raise ConflictError("No matching table is free. Try another time or seating area.")
    selected = min(choices)[1] if choices else []
    return {"start": start, "end": start + duration, "guests": guests, "tables": selected}, free


def _open_slots(db, business_id, settings, args):
    now = _local_now(settings)
    days = ([args.date] if args.date else sorted({slot.date for slot in settings.slots if slot.date >= now.date()})
            if settings.slots else [now.date() + timedelta(days=i) for i in range(min(settings.advance_days + 1, 14))])
    for day in days:
        candidates = times(settings, day)
        if args.time is not None:
            candidates = {args.time: candidates.get(args.time, 0)}
        elif args.period:
            start, end = {"morning": (0, 12), "afternoon": (12, 17), "evening": (17, 24)}[args.period]
            candidates = {t: seats for t, seats in candidates.items() if start <= t.hour < end}
        if not candidates:
            continue
        ledger = day_ref(db, business_id, day).get().to_dict() or {}
        refs = {t: slot_usage_ref(db, business_id, f"{day}T{t:%H:%M}") for t in candidates} if settings.slots else {}
        counts = {snap.reference.path: (snap.to_dict() or {}).get("guests", 0)
                  for snap in db.get_all(list(refs.values()))} if refs else {}
        for t, seats in sorted(candidates.items()):
            try:
                _, free = allocate(settings, args, datetime.combine(day, t), seats, ledger,
                                   counts.get(refs[t].path, 0) if refs else 0, now)
            except ConflictError:
                continue
            yield f"- {day} at {t:%H:%M} · {free} seats left"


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
    usage_ref = slot_usage_ref(db, business_id, key)
    usage = (usage_ref.get(transaction=transaction).to_dict() or {}).get("guests", 0)
    ref = day_ref(db, business_id, draft.date)
    ledger = ref.get(transaction=transaction).to_dict() or {}
    row, _ = allocate(settings, draft, datetime.combine(draft.date, draft.time),
                      times(settings, draft.date).get(draft.time), ledger, usage, _local_now(settings))
    return usage_ref, usage, ref, ledger, row


def reservation_details(settings, draft, row):
    return {**draft.model_dump(mode="json", exclude={"contact_number", "notes"}), "timezone": settings.timezone,
            "tables": row["tables"], "duration_minutes": settings.duration_minutes,
            "buffer_minutes": settings.buffer_minutes, "manual_approval": settings.manual_approval,
            "cancellation_hours": settings.cancellation_hours}


def describe_reservation(settings: RestaurantSettings, draft: ReservationDraft) -> str:
    return f"{draft.name} · {draft.guests} guests · {draft.date:%Y-%m-%d} at {draft.time:%H:%M} ({settings.timezone}) · {settings.duration_minutes} minutes" + (
        f" · {draft.area or ''} {draft.location or ''}" if draft.area or draft.location else ""
    ) + (" · Requires staff approval" if settings.manual_approval else "") + (
        f" · Changes close {settings.cancellation_hours} hours before arrival" if settings.cancellation_hours else ""
    )


def confirm_order(db, business_id, settings, draft, proposal, transaction):
    quote, summary = quote_order(settings, draft)
    if quote != proposal["details"]:
        raise ConflictError("The menu or price changed. Review the new quote below and reply 'review cart' for a new confirmation.\n\n" + summary)
    return quote, summary


def confirm_reservation(db, business_id, settings, draft, proposal, transaction):
    if settings.timezone != proposal["details"]["timezone"]:
        raise ConflictError("The business timezone changed. Please request a new reservation.")
    usage_ref, usage, ref, ledger, row = check_reservation(db, business_id, settings, draft, transaction)
    details = reservation_details(settings, draft, row)
    if details != proposal["details"]:
        raise ConflictError("Reservation details changed. Please review a new proposal.")
    ledger[proposal["id"]] = row
    transaction.set(ref, ledger)
    transaction.set(usage_ref, {"guests": usage + draft.guests})
    return details, describe_reservation(settings, draft)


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
    return ToolResult("\n".join([heading, *lines]), offered=[{"key": item.key, "label": item.label} for item in shown])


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
    if settings.dine_in_enabled and draft.fulfillment is None:
        methods = "pickup, delivery or dine-in" if settings.delivery_enabled else "pickup or dine-in"
        return ToolResult(f"Would you like {methods}?", missing_fields=("fulfillment",))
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
            lines.append(OrderLine(item=edit.item, quantity=edit.quantity, addons=edit.addons or []))
            continue
        keys = {entry.key for entry in _order_matches(entries, edit.item)}
        positions = [index for index, line in enumerate(lines) if line.item in keys or line.item.casefold() == edit.item.casefold()]
        targets = {lines[index].item for index in positions}
        if len({tuple(sorted(lines[i].addons)) for i in positions}) > 1:
            raise ConflictError("These items have different add-ons. Please specify the full updated cart.")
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
            lines.insert(first, OrderLine(item=edit.replacement or original.item, quantity=quantity,
                                         addons=edit.addons if edit.addons is not None else original.addons))
        if remaining:
            lines.insert(first, OrderLine(item=original.item, quantity=remaining, addons=original.addons))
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
    change = re.fullmatch(rf"(?:change|set|make) (.{{1,100}}?) (?:quantity |qty )?to ({_QUANTITY})", text)
    if change:
        return {"edits": [{"operation": "set_quantity", "item": change[1], "quantity": _count(change[2])}]}
    change = re.fullmatch(r"(?:remove|drop) (.{1,100}) from (?:my |the )?order", text)
    if change:
        return {"edits": [{"operation": "remove", "item": change[1]}]}
    change = re.fullmatch(rf"add ({_QUANTITY}) (.{{1,100}}) to (?:my |the )?order", text)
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
    text = re.sub(r"^(?:actually,? |to order |order )", "", text)
    if not selected_key and lines and text in {"order", "proceed", "review cart", "show my cart", "checkout"}:
        return {}
    if not selected_key and lines:
        remove = re.fullmatch(r"remove (?:the )?(first|second|third|fourth|fifth) (?:item|one)", text)
        if remove:
            from app.services.workflow import ordinal
            key = ordinal(remove[1], [{"key": line.item} for line in lines])
            if key:
                return {"edits": [{"operation": "remove", "item": key}]}
        size = re.fullmatch(r"make (it|both|all) (small|medium|large)", text)
        if size and (len(lines) == 1 or size[1] != "it"):
            edits = []
            for key in dict.fromkeys(line.item for line in lines):
                original = next((item for item in settings.menu if "menu:" + item.id == key), None)
                variants = [item for item in settings.menu if original and item.name == original.name
                            and item.size.casefold() == size[2] and item.available]
                if len(variants) != 1:
                    return None
                edits.append({"operation": "replace", "item": key, "replacement": "menu:" + variants[0].id})
            return {"edits": edits}
    if not selected_key and len(lines) == 1:
        if text in {"add one more", "one more", "aik aur", "ایک اور"} and lines[0].quantity:
            return {"edits": [{"operation": "set_quantity", "item": lines[0].item, "quantity": lines[0].quantity + 1}]}
        english = re.fullmatch(rf"make it ({_QUANTITY})", text)
        urdu = re.fullmatch(r"(\w+) (?:kar (?:do|dein)|کر (?:دو|دیں))", text)
        quantity = _count(english[1]) if english else _URDU_COUNTS.get(urdu[1]) if urdu else None
        if quantity:
            return {"edits": [{"operation": "set_quantity", "item": lines[0].item, "quantity": quantity}]}
    if not selected_key and lines and text in {"dine in", "dine-in"}:
        return {"fulfillment": "dine_in"}
    if not selected_key and lines and text in {"delivery", "deliver", "ڈیلیوری"}:
        return {"fulfillment": "delivery"}
    if not selected_key and lines and text in {"pickup", "pick up", "پک اپ"}:
        return {"fulfillment": "pickup"}
    if not selected_key and lines and (edit := _explicit_order_edit(text)):
        return edit
    if not selected_key and lines:
        addition = re.fullmatch(rf"add ({_QUANTITY}) (.+)", text)
        if addition:
            found = _order_matches(entries_for(settings), addition[2])
            if len(found) == 1:
                return {"edits": [{"operation": "add", "item": found[0].key, "quantity": _count(addition[1])}]}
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
        if len(candidates) == 1:
            reference = re.fullmatch(rf"({_QUANTITY}) (?:of those|of these|of them)", text)
            if reference:
                return {"items": [*(state["draft"].get("items") or []), {"item": candidates[0].key, "quantity": _count(reference[1])}]}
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
        lines[index] = OrderLine(item=item, quantity=quantity or line.quantity, addons=line.addons)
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
    if draft.date and draft.guests and draft.period and not draft.time:
        filters = SlotSearch(date=draft.date, guests=draft.guests, area=draft.area,
                             location=draft.location, period=draft.period)
        options = _slots(db, business_id, settings, filters).answer
        if "no matching" in options:
            options += "\n" + _slots(db, business_id, settings, filters.model_copy(update={"period": None})).answer
        return ToolResult(options + "\nWhat time would you prefer?", missing_fields=("time",))
    if not (draft.guests and draft.date and draft.time):
        return ToolResult(questions[missing[0]], missing_fields=missing)
    try:
        *_, row = check_reservation(db, business_id, settings, draft)
    except ConflictError as exc:
        filters = SlotSearch(date=draft.date, guests=draft.guests, area=draft.area, location=draft.location)
        alternatives = _slots(db, business_id, settings, filters)
        if "no matching" in alternatives.answer:
            alternatives = _slots(db, business_id, settings, filters.model_copy(update={"date": None}))
        return ToolResult(f"{exc.message}\n\n{alternatives.answer}")
    if missing:
        return ToolResult(questions[missing[0]], missing_fields=missing)
    return ToolResult(describe_reservation(settings, draft), details=reservation_details(settings, draft, row))


def _reservation_follow_up(settings, state, text, selected_key=None):
    text = text.strip().casefold().rstrip(".!?؟۔")
    party = re.fullmatch(rf"(?:for )?({_QUANTITY})(?: people| guests)?", text)
    if party:
        return {"guests": _count(party[1])}
    from app.services.booking_changes import target_day, target_time
    when = re.fullmatch(r"(?:change it to )?(tomorrow|today|tonight|kal|کل|(?:next )?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday))(?: at (.+))?", text)
    try:
        if when:
            result = {"date": target_day(when[1], _local_now(settings).date()).isoformat()}
            if when[2]:
                result["time"] = target_time(when[2]).isoformat()
            return result
        if re.fullmatch(r"(?:kal raat|کل رات) (?:[1-9]|1[0-2]) (?:bajay|baje|بجے)", text):
            return {"date": (_local_now(settings).date() + timedelta(days=1)).isoformat(),
                    "time": f"{int(text.split()[2]) % 12 + 12}:00"}
        return {"time": target_time(re.sub(r" (?:is fine|works for me|works)$", "", text)).isoformat()}
    except ValueError:
        pass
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
            "prepare_order", "Collect items and quantities, check availability and quote a draft order. "
            "Use only when the visitor clearly wants to place or continue an order. Include order_creation or order_edit in route_conversation. "
            "Use the matching catalog key when the item and variant are clear. Use the visitor’s item wording if they only give a category or ambiguous name. "
            "The server asks the visitor to reply in chat if the item or size is unclear. Preserve earlier items and quantities. "
            "Use only configured add-on IDs without the menu prefix, one per unit. Use null for a missing quantity. To revise an active order, send edits only: add, remove, replace, or set_quantity. "
            "Use the saved item name or key as the edit target. Only send items for a new order or an explicit full restart. "
            "If changing one unit from a multi-unit item, use operation replace with split_quantity and preserve the remaining units. "
            "Set fulfillment when the visitor mentions delivery, dine-in or pickup. "
            "If the customer asks to review the cart, send an empty update. "
            "Collect the delivery name and address only when supplied by the visitor. "
            f"Today is {_local_now(settings).date()} in {settings.timezone}. Dine-in enabled: {settings.dine_in_enabled}. "
            f"Scheduled orders enabled: {settings.scheduling_enabled}. Use requested_date and requested_time. "
            f"Delivery is {'enabled' if settings.delivery_enabled else 'unavailable'} for this restaurant.",
            OrderInput, _order, confirm_order if settings.orders_enabled else None,
            "Pickup order placed", "received",
            follow_up=order_follow_up,
            intent="order_creation", update_draft=_update_order, text_choices=True,
        ))
    if settings.slots or settings.weekly_hours and settings.tables:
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
            "Reservation request sent" if settings.manual_approval else "Reservation confirmed",
            receipt_status="pending" if settings.manual_approval else "confirmed",
            intent="reservation", follow_up=_reservation_follow_up,
        ))
    return settings, {tool.name: tool for tool in tools}
