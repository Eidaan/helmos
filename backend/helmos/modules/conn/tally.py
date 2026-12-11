"""Reading a Tally masters export (XML).

Tally exports masters as an ``ENVELOPE`` of ``TALLYMESSAGE`` elements holding ``GROUP``,
``LEDGER``, ``STOCKITEM`` and ``UNIT`` records. A ledger sits under a group, and groups
nest up to one of Tally's primary groups (Sundry Debtors, Bank Accounts, Capital Account
and so on), which says what the ledger is. Opening balances follow Tally's sign: a debit
balance is negative. Here debits come back positive, as the ledger here keeps them.

This module is pure: text in, records out. Entity declarations are refused before
parsing, so a crafted file cannot expand or fetch anything.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from ..o2c.gst import STATE_CODES, valid_gstin

Z = Decimal("0")
MAX_BYTES = 20_000_000

PRIMARY = {
    "sundry debtors": "debtors",
    "sundry creditors": "creditors",
    "bank accounts": "bank",
    "bank od a/c": "bank",
    "bank occ a/c": "bank",
    "cash-in-hand": "cash",
    "capital account": "capital",
    "reserves & surplus": "reserves",
    "duties & taxes": "taxes",
    "stock-in-hand": "stock",
    "fixed assets": "fixed_assets",
    "investments": "investments",
    "loans (liability)": "loans",
    "secured loans": "loans",
    "unsecured loans": "loans",
    "loans & advances (asset)": "advances",
    "deposits (asset)": "deposits",
    "current assets": "current_assets",
    "current liabilities": "current_liabilities",
    "provisions": "provisions",
    "suspense a/c": "suspense",
    "sales accounts": "income",
    "direct incomes": "income",
    "indirect incomes": "income",
    "purchase accounts": "expense",
    "direct expenses": "expense",
    "indirect expenses": "expense",
    "misc. expenses (asset)": "current_assets",
    "branch / divisions": "branch",
}

_STATE_BY_NAME = {v.lower(): k for k, v in STATE_CODES.items()}
_UNITS = {
    "nos": "NOS",
    "no": "NOS",
    "pcs": "PCS",
    "kgs": "KGS",
    "kg": "KGS",
    "ltr": "LTR",
    "ltrs": "LTR",
    "mtr": "MTR",
    "mtrs": "MTR",
    "box": "BOX",
    "boxes": "BOX",
    "set": "SET",
    "sets": "SET",
    "pkt": "PAC",
    "pkts": "PAC",
    "dozen": "DOZ",
    "doz": "DOZ",
    "gms": "GMS",
    "hrs": "HRS",
}


class TallyError(ValueError):
    pass


@dataclass
class TallyLedger:
    name: str
    group: str
    primary: str | None
    opening: Decimal  # debit positive
    gstin: str | None = None
    state_code: str | None = None
    address: str = ""
    email: str | None = None
    aliases: list[str] = field(default_factory=list)


@dataclass
class TallyItem:
    name: str
    sku: str
    unit: str
    group: str
    hsn: str | None
    gst_rate: Decimal | None
    opening_qty: Decimal
    opening_value: Decimal  # debit positive
    aliases: list[str] = field(default_factory=list)

    @property
    def opening_rate(self) -> Decimal | None:
        if self.opening_qty > 0:
            return (self.opening_value / self.opening_qty).quantize(Decimal("0.01"))
        return None


@dataclass
class TallyMasters:
    groups: dict[str, str]
    ledgers: list[TallyLedger]
    items: list[TallyItem]
    warnings: list[str]


def _clean(text: str) -> str:
    text = text.lstrip("﻿")
    if re.search(r"<!DOCTYPE|<!ENTITY", text, re.I):
        raise TallyError("the file declares entities; export it again from Tally as plain XML")
    # Tally writes control characters as character references, which XML 1.0 forbids.
    text = re.sub(r"&#(?:x0*[0-8bcef]|x0*1[0-9a-f]|0*(?:[0-8]|1[1-2]|1[4-9]|2[0-9]|3[01]));", "", text, flags=re.I)
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)


def _text(el: ET.Element | None, tag: str) -> str:
    if el is None:
        return ""
    child = el.find(tag)
    return (child.text or "").strip() if child is not None else ""


def _name(el: ET.Element) -> str:
    return (el.get("NAME") or _text(el, "NAME")).strip()


def _aliases(el: ET.Element, name: str) -> list[str]:
    out = []
    for n in el.iter("NAME"):
        v = (n.text or "").strip()
        if v and v != name and v not in out:
            out.append(v)
    return out[:20]


def _num(raw: str) -> Decimal:
    m = re.search(r"-?[0-9][0-9,]*(?:\.[0-9]+)?", raw or "")
    if not m:
        return Z
    try:
        return Decimal(m.group(0).replace(",", ""))
    except InvalidOperation:
        return Z


def sku_for(name: str, taken: set[str]) -> str:
    base = re.sub(r"[^A-Z0-9]+", "-", name.upper()).strip("-")[:36] or "ITEM"
    sku, n = base, 2
    while sku in taken:
        sku, n = f"{base[:34]}-{n}", n + 1
    taken.add(sku)
    return sku


def _gst(el: ET.Element) -> tuple[str | None, Decimal | None]:
    hsn = None
    for tag in ("HSNCODE", "HSN"):
        for h in el.iter(tag):
            v = re.sub(r"\D", "", h.text or "")
            if 4 <= len(v) <= 8:
                hsn = v
                break
        if hsn:
            break
    rate = None
    for rd in el.iter("RATEDETAILS.LIST"):
        if _text(rd, "GSTRATEDUTYHEAD").upper() == "IGST":
            rate = _num(_text(rd, "GSTRATE"))
            break
    if rate is None:
        for g in el.iter("GSTRATE"):
            rate = _num(g.text or "")
            break
    return hsn, rate


def parse_xml(text: str) -> TallyMasters:
    if len(text) > MAX_BYTES:
        raise TallyError("the file is larger than 20 MB; export masters only")
    try:
        root = ET.fromstring(_clean(text))  # noqa: S314  (_clean refuses DOCTYPE and ENTITY)
    except ET.ParseError as exc:
        raise TallyError(f"this is not a Tally XML export ({exc})") from exc
    groups: dict[str, str] = {}
    for g in root.iter("GROUP"):
        if n := _name(g):
            groups[n] = _text(g, "PARENT")

    def primary(group: str) -> str | None:
        seen = set()
        g = group
        while g and g.lower() not in PRIMARY and g not in seen:
            seen.add(g)
            g = groups.get(g, "")
        return PRIMARY.get(g.lower()) if g else None

    warnings: list[str] = []
    ledgers: list[TallyLedger] = []
    for el in root.iter("LEDGER"):
        name = _name(el)
        if not name:
            continue
        group = _text(el, "PARENT")
        gstin = (_text(el, "PARTYGSTIN") or _text(el, "GSTIN")).upper() or None
        if gstin and not valid_gstin(gstin):
            warnings.append(f"{name}: GSTIN {gstin} is not valid, left out")
            gstin = None
        state = (
            gstin[:2] if gstin else _STATE_BY_NAME.get((_text(el, "LEDSTATENAME") or _text(el, "STATENAME")).lower())
        )
        addr = ", ".join((a.text or "").strip() for a in el.iter("ADDRESS") if (a.text or "").strip())
        pin = _text(el, "PINCODE")
        if pin and pin not in addr:
            addr = f"{addr} {pin}".strip()
        email = _text(el, "EMAIL") or None
        if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            email = None
        ledgers.append(
            TallyLedger(
                name=name,
                group=group,
                primary=primary(group),
                opening=-_num(_text(el, "OPENINGBALANCE")),
                gstin=gstin,
                state_code=state,
                address=addr[:1000],
                email=email,
                aliases=_aliases(el, name),
            )
        )
    items: list[TallyItem] = []
    taken: set[str] = set()
    for el in root.iter("STOCKITEM"):
        name = _name(el)
        if not name:
            continue
        hsn, rate = _gst(el)
        unit = _text(el, "BASEUNITS")
        items.append(
            TallyItem(
                name=name,
                sku=sku_for(name, taken),
                unit=_UNITS.get(unit.lower(), (unit.upper()[:12] or "NOS")),
                group=_text(el, "PARENT"),
                hsn=hsn,
                gst_rate=rate,
                opening_qty=abs(_num(_text(el, "OPENINGBALANCE"))),
                opening_value=abs(_num(_text(el, "OPENINGVALUE"))),
                aliases=_aliases(el, name),
            )
        )
    if not ledgers and not items:
        raise TallyError("no ledgers or stock items found; export masters from Tally as XML")
    return TallyMasters(groups, ledgers, items, warnings)
