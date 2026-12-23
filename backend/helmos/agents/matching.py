"""Deterministic reading of order and enquiry emails: who is it from, what do they want.

Used by the offline planner and to ground a model's extraction against real master data:
a model may suggest "Assam tea", but only a match against the item master becomes a SKU.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher

from sqlalchemy import select

from ..kernel.context import Ctx
from ..modules.o2c.models import Customer, Item
from . import memory

_UNITS = r"(?:nos|no|pcs|pc|pieces|units|unit|boxes|box|cartons|carton|cases|case|packs|pack|packets|x|×)"
_NUM = r"(?P<qty>\d+(?:\.\d+)?)"
_WHAT = r"(?P<what>[A-Za-z][\w .&/'()-]{1,60}?)"
_LINE_PATTERNS = [
    # "10 boxes of Assam tea 500 g", "24 x Steel mug"
    re.compile(rf"^(?:qty[:\s]*)?{_NUM}\s*{_UNITS}?\.?\s+(?:of\s+)?{_WHAT}\s*$", re.I),
    # "Steel mug - 24 nos", "Assam tea: 10"
    re.compile(rf"^{_WHAT}\s*[-:x×]\s*{_NUM}\s*{_UNITS}?\.?\s*$", re.I),
    # "please send 30 Assam tea 250 g packs"
    re.compile(rf"\b{_NUM}\s*{_UNITS}?\.?\s+(?:of\s+)?{_WHAT}\s*$", re.I),
]
_FILLER = {
    "nos",
    "no",
    "pcs",
    "pc",
    "pieces",
    "units",
    "unit",
    "boxes",
    "box",
    "cartons",
    "carton",
    "cases",
    "case",
    "packs",
    "pack",
    "packets",
    "of",
    "the",
    "please",
    "pls",
    "kindly",
    "send",
    "supply",
    "need",
    "qty",
    "x",
}
_TAIL = re.compile(
    r"\s+(?:please|pls|asap|urgently|thanks?|by\s+\d.*|before\s+\d.*|for\s+(?:our|the|next|this|diwali|delivery)\b.*)\W*$",
    re.I,
)
_SPLIT = re.compile(r"\s*(?:,|;|\band\b|\s&\s)\s*", re.I)
_PO = re.compile(
    r"\b(?:PO|P\.O\.|purchase order|order ref(?:erence)?)\s*(?:no\.?|number|#)?\s*[:#-]?\s*([A-Z0-9][A-Z0-9/_-]{2,30})",
    re.I,
)
_MONTHS = {
    m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)
}
_DATE = re.compile(r"\bby\s+(?P<d>\d{1,2})(?:st|nd|rd|th)?\s+(?P<m>[A-Za-z]{3})[a-z]*\b", re.I)
_SKIP = re.compile(r"^(regards|thanks|thank you|best|cheers|sent from|from:|to:|subject:)\b", re.I)


@dataclass
class Match:
    id: str
    label: str
    score: float
    via: str


@dataclass
class LineGuess:
    phrase: str
    qty: Decimal
    item: Match | None


def _tokens(text: str) -> list[str]:
    return [t for t in memory.normalise(text).split() if t not in _FILLER]


def _ratio(a: str, b: str) -> float:
    """Similarity of a written phrase to a catalogue name: token overlap, then characters."""
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    if ta == tb:
        return 1.0
    common = len(set(ta) & set(tb))
    f1 = 2 * common / (len(set(ta)) + len(set(tb)))
    # a number in both that differs (250 g vs 500 g) is a strong "not the same item"
    na, nb = {t for t in ta if t.isdigit()}, {t for t in tb if t.isdigit()}
    if na and nb and not na & nb:
        f1 *= 0.5
    seq = SequenceMatcher(None, " ".join(ta), " ".join(tb)).ratio()
    return round(0.65 * f1 + 0.35 * seq, 4)


def match_customer(ctx: Ctx, agent: str, text: str, sender: str | None) -> tuple[Match | None, str | None]:
    customers = list(ctx.session.execute(select(Customer).where(Customer.is_active.is_(True))).scalars())
    if sender and "@" in sender:
        addr = sender.strip().lower()
        domain = addr.split("@", 1)[1]
        for c in customers:
            if c.email and c.email.lower() == addr:
                return Match(str(c.id), c.name, 0.99, "sender email"), None
        same = [c for c in customers if c.email and c.email.lower().split("@")[-1] == domain]
        if len(same) == 1:
            return Match(str(same[0].id), same[0].name, 0.95, "sender domain"), None
    best: Match | None = None
    phrase: str | None = None
    low = text.lower()
    for c in customers:
        for name in [c.name, *c.aliases]:
            n = memory.normalise(name)
            if n and re.search(rf"\b{re.escape(n)}\b", memory.normalise(low)):
                score = 0.93 if name == c.name else 0.9
                if best is None or score > best.score:
                    best, phrase = Match(str(c.id), c.name, score, f"name '{name}'"), name
    if best:
        return best, phrase
    for line in text.splitlines():
        hits = memory.recall(ctx, agent, "customer_alias", line, max_distance=0.15, limit=1)
        if hits:
            m, d = hits[0]
            cid = m.content["customer_id"]
            c = next((x for x in customers if str(x.id) == cid), None)
            if c:
                return Match(cid, c.name, 0.88 - d, "learned alias"), line.strip()
    return None, None


def match_item(ctx: Ctx, agent: str, phrase: str, items: list[Item]) -> Match | None:
    p = phrase.strip()
    for it in items:
        if it.sku.lower() == p.lower() or re.search(rf"\b{re.escape(it.sku.lower())}\b", p.lower()):
            return Match(it.sku, it.name, 0.99, "sku")
    hits = memory.recall(ctx, agent, "item_alias", p, max_distance=0.12, limit=1)
    if hits:
        m, d = hits[0]
        sku = m.content.get("sku")
        it = next((x for x in items if x.sku == sku), None)
        if it:
            return Match(it.sku, it.name, 0.95 - d, "learned alias")
    scored = sorted(((max(_ratio(p, it.name), _ratio(p, it.sku)), it) for it in items), key=lambda x: -x[0])
    if not scored or scored[0][0] < 0.6:
        return None
    top, it = scored[0]
    if len(scored) > 1 and scored[1][0] > top - 0.05:
        # Ambiguous: two items read almost the same. Propose the best one, with a confidence
        # low enough that a person picks between them in the Agent Inbox.
        return Match(it.sku, it.name, round(min(top - 0.15, 0.6), 3), f"name (close to {scored[1][1].sku})")
    return Match(it.sku, it.name, round(top, 3), "name")


def _parse_piece(piece: str, items: list[Item]) -> tuple[str, Decimal] | None:
    piece = _TAIL.sub("", piece.strip(" \t*•.-"))
    if not piece or not re.search(r"\d", piece):
        return None
    # A SKU written in the line wins; the quantity is the number that is not part of it.
    for it in items:
        m = re.search(rf"(?<![\w-]){re.escape(it.sku)}(?![\w-])", piece, re.I)
        if m:
            rest = piece[: m.start()] + " " + piece[m.end() :]
            q = re.search(r"(?<![\w-])(\d+(?:\.\d+)?)(?![\w-])", rest)
            return (it.sku, Decimal(q.group(1))) if q else None
    for pat in _LINE_PATTERNS:
        m = pat.search(piece)
        if m:
            what = m.group("what").strip(" .,-:")
            try:
                qty = Decimal(m.group("qty"))
            except InvalidOperation:
                return None
            if qty > 0 and len(_tokens(what)) >= 1:
                return what, qty
    return None


def read_lines(ctx: Ctx, agent: str, text: str) -> list[LineGuess]:
    items = list(ctx.session.execute(select(Item).where(Item.is_active.is_(True))).scalars())
    out: list[LineGuess] = []
    for raw in text.splitlines():
        line = raw.strip(" \t*•-")
        if not line or (_SKIP.match(line) and not re.search(r"\d", line)):
            continue
        if _PO.search(line) and not re.search(r"\d+\s*" + _UNITS + r"\b", line, re.I):
            continue
        for piece in _SPLIT.split(line):
            got = _parse_piece(piece, items)
            if got:
                what, qty = got
                out.append(LineGuess(what, qty, match_item(ctx, agent, what, items)))
    return out


def read_po(text: str) -> str:
    m = _PO.search(text)
    return m.group(1) if m else ""


RECENT_DAYS = 90


def read_date(text: str, today: date) -> date | None:
    """The day an email asks for ("by 18 Dec"). A day that has only just gone is returned as it
    is, in the past: the sender meant this December, not the next one."""
    m = _DATE.search(text)
    if not m or m.group("m")[:3].lower() not in _MONTHS:
        return None
    month, day = _MONTHS[m.group("m")[:3].lower()], int(m.group("d"))
    for year in (today.year - 1, today.year, today.year + 1):
        try:
            d = date(year, month, day)
        except ValueError:  # 29 Feb in another year, or no such day
            continue
        if (today - d).days <= RECENT_DAYS:
            return d
    return None
