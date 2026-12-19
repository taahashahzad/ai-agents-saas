"""Server-side catalog matching and pricing for menu items and bundles."""
from dataclasses import dataclass, field
from decimal import Decimal
from difflib import get_close_matches
import re
from unicodedata import normalize

from app.services.agent_tools import ToolOption


@dataclass(frozen=True)
class CatalogEntry:
    id: str
    label: str
    price_minor: int
    available: bool
    kind: str = "menu"
    description: str = ""
    search_fields: str = ""
    items: list[dict] = field(default_factory=list)

    @property
    def key(self):
        return f"{self.kind}:{self.id}"

    def option(self, settings):
        return ToolOption(self.key, self.label, amount(self.price_minor, settings), self.description)


def amount(total, settings):
    decimals = settings.currency_decimals
    return f"{settings.currency} {Decimal(total).scaleb(-decimals):.{decimals}f}"


def words(value):
    return tuple(
        word[:-3] + "y" if len(word) > 4 and word.endswith("ies") else
        word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word
        for word in re.findall(r"[^\W_]+", normalize("NFKC", value).casefold())
    )


def entries_for(settings):
    menu = {}
    for item in settings.menu:
        label = item.name
        if item.size and not set(words(item.size)) <= set(words(item.name)):
            label = f"{label} · {item.size}"
        fields = [f"{attr.label}: {attr.value}" for attr in item.attributes]
        description = " · ".join(filter(None, [item.category, item.description, *fields]))
        menu[item.id] = CatalogEntry(
            id=item.id, label=label, price_minor=item.price_minor, available=item.available,
            description=description, search_fields=" ".join([item.category, item.size, *item.aliases, *fields]),
        )
    deals = []
    for deal in settings.deals:
        lines = [line.model_dump() | {"name": menu[line.item_id].label} for line in deal.items]
        bundle = ", ".join(f"{line['quantity']} × {line['name']}" for line in lines)
        deals.append(CatalogEntry(
            id=deal.id, label=deal.name, price_minor=deal.price_minor,
            available=deal.available and all(menu[line["item_id"]].available for line in lines),
            kind="deal", description=" · ".join(filter(None, [deal.description, bundle])),
            search_fields=bundle + " deals combo offer", items=lines,
        ))
    return [*menu.values(), *deals]


def matches(entries, text, *, browse=False):
    query = normalize("NFKC", text).strip().casefold()
    by_key = [item for item in entries if item.key == query]
    if by_key:
        return by_key
    if query.startswith(("deal:", "menu:")):
        return []
    id_display = re.search(r"\(([a-z0-9][a-z0-9_-]{0,39})\)\s*[.!]?$", query)
    item_id = id_display[1] if id_display else query
    by_id = [item for item in entries if item.id == item_id]
    if by_id:
        return by_id

    phrase = words(query)
    if not phrase:
        return []
    exact = [item for item in entries if phrase == words(item.label)]
    if exact and not browse:
        return exact
    searchable = [
        (item, set(words(f"{item.label} {item.id} {item.search_fields}")))
        for item in entries
    ]
    query_words = set(phrase)
    literal = [item for item, fields in searchable if query_words <= fields]
    if literal:
        return literal
    near = []
    for item, fields in searchable:
        missing = query_words - fields
        if len(missing) != 1:
            continue
        word, = missing
        if len(word) >= 5 and word.isalpha() and word not in {"small", "large", "medium"} and get_close_matches(word, fields, n=1, cutoff=.84):
            near.append(item)
    return near
