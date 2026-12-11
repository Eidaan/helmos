"""Match a GSTR-2B statement against the purchase register.

Supplier invoice numbers are written many ways (``BLC/26-27/0142`` in the books,
``BLC-26-27-142`` on the portal), so both sides are compared on a key with punctuation and
leading zeros removed. A line then ends up as one of:

* ``matched``: same supplier and number, amounts within the tolerance
* ``mismatch``: same supplier and number, but an amount or the tax type differs
* ``probable``: no exact number match, but an unmatched register invoice from the same
  supplier has the same value and a close date or number; a person confirms the link
* ``missing_in_books``: the supplier reported it, the register does not have it
* ``itc_not_available``: the portal says no credit can be taken for it

Register invoices of the period that no 2B line matched are credit at risk: the supplier has
not reported them yet.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from difflib import SequenceMatcher
from typing import Any

ZERO = Decimal("0")
HEADS = ("taxable", "igst", "cgst", "sgst", "cess")


def number_key(number: str) -> str:
    """Comparable invoice number: case, separators and leading zeros of each number ignored."""
    parts = re.findall(r"[A-Z]+|[0-9]+", number.upper())
    return "".join(p.lstrip("0") or "0" if p.isdigit() else p for p in parts)[:40]


@dataclass
class Doc:
    id: uuid.UUID | None
    gstin: str
    number: str
    date: date
    taxable: Decimal
    igst: Decimal = ZERO
    cgst: Decimal = ZERO
    sgst: Decimal = ZERO
    cess: Decimal = ZERO
    itc_available: bool = True

    @property
    def key(self) -> str:
        return number_key(self.number)

    @property
    def total(self) -> Decimal:
        return self.taxable + self.igst + self.cgst + self.sgst + self.cess


@dataclass
class Result:
    status: str
    inward_id: uuid.UUID | None = None
    diff: dict[str, Any] = field(default_factory=dict)


def compare(portal: Doc, books: Doc, tolerance: Decimal) -> dict[str, Any]:
    diff: dict[str, Any] = {}
    for h in HEADS:
        a, b = getattr(portal, h), getattr(books, h)
        if abs(a - b) > tolerance:
            diff[h] = {"gstr2b": str(a), "books": str(b), "difference": str(a - b)}
    if (portal.igst > 0) != (books.igst > 0) and (portal.igst + books.igst) > 0:
        diff["tax_type"] = {
            "gstr2b": "IGST" if portal.igst > 0 else "CGST+SGST",
            "books": "IGST" if books.igst > 0 else "CGST+SGST",
        }
    return diff


def match(lines: list[Doc], register: list[Doc], tolerance: Decimal) -> list[Result]:
    """One result per 2B line, in order. Each register invoice is used at most once."""
    by_key = {(d.gstin, d.key): d for d in register}
    used: set[uuid.UUID | None] = set()
    out: list[Result | None] = [None] * len(lines)
    for i, ln in enumerate(lines):
        bk = by_key.get((ln.gstin, ln.key))
        if bk is None or bk.id in used:
            continue
        used.add(bk.id)
        diff = compare(ln, bk, tolerance)
        if not ln.itc_available:
            out[i] = Result("itc_not_available", bk.id, diff)
        else:
            out[i] = Result("mismatch" if diff else "matched", bk.id, diff)
    for i, ln in enumerate(lines):
        if out[i] is not None:
            continue
        best: tuple[float, Doc] | None = None
        for bk in register:
            if bk.id in used or bk.gstin != ln.gstin or abs(bk.total - ln.total) > tolerance:
                continue
            days = abs((bk.date - ln.date).days)
            similar = SequenceMatcher(None, bk.key, ln.key).ratio()
            if days > 5 and similar < 0.8:
                continue
            score = similar - days / 100
            if best is None or score > best[0]:
                best = (score, bk)
        if not ln.itc_available:
            out[i] = Result("itc_not_available", best[1].id if best else None)
        elif best is not None:
            used.add(best[1].id)
            out[i] = Result(
                "probable",
                best[1].id,
                {"number": {"gstr2b": ln.number, "books": best[1].number}} | compare(ln, best[1], tolerance),
            )
        else:
            out[i] = Result("missing_in_books")
    return [r for r in out if r is not None]
