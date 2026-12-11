"""Indian GST basics: GSTIN validation, place of supply and line tax.

Rates are not hard-coded here; the pack's ``gst.rates`` lists the slabs a company may use.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")
RUPEE = Decimal("1")
ZERO = Decimal("0")
_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")

STATE_CODES = {
    "01": "Jammu and Kashmir",
    "02": "Himachal Pradesh",
    "03": "Punjab",
    "04": "Chandigarh",
    "05": "Uttarakhand",
    "06": "Haryana",
    "07": "Delhi",
    "08": "Rajasthan",
    "09": "Uttar Pradesh",
    "10": "Bihar",
    "11": "Sikkim",
    "12": "Arunachal Pradesh",
    "13": "Nagaland",
    "14": "Manipur",
    "15": "Mizoram",
    "16": "Tripura",
    "17": "Meghalaya",
    "18": "Assam",
    "19": "West Bengal",
    "20": "Jharkhand",
    "21": "Odisha",
    "22": "Chhattisgarh",
    "23": "Madhya Pradesh",
    "24": "Gujarat",
    "26": "Dadra and Nagar Haveli and Daman and Diu",
    "27": "Maharashtra",
    "29": "Karnataka",
    "30": "Goa",
    "31": "Lakshadweep",
    "32": "Kerala",
    "33": "Tamil Nadu",
    "34": "Puducherry",
    "35": "Andaman and Nicobar Islands",
    "36": "Telangana",
    "37": "Andhra Pradesh",
    "38": "Ladakh",
    "97": "Other Territory",
}


def money(v: Decimal) -> Decimal:
    return v.quantize(CENT, rounding=ROUND_HALF_UP)


def gstin_check_char(first14: str) -> str:
    total = 0
    for i, ch in enumerate(first14):
        product = _CHARS.index(ch) * (1 if i % 2 == 0 else 2)
        total += product // 36 + product % 36
    return _CHARS[(36 - total % 36) % 36]


def valid_gstin(gstin: str) -> bool:
    g = gstin.strip().upper()
    if not GSTIN_RE.match(g) or g[:2] not in STATE_CODES:
        return False
    return gstin_check_char(g[:14]) == g[14]


def state_of(gstin: str) -> str:
    return gstin[:2]


@dataclass(frozen=True)
class LineTax:
    taxable: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal

    @property
    def total(self) -> Decimal:
        return self.taxable + self.cgst + self.sgst + self.igst


def line_tax(qty: Decimal, rate: Decimal, discount_pct: Decimal, gst_rate: Decimal, intra_state: bool) -> LineTax:
    taxable = money(qty * rate * (Decimal("100") - discount_pct) / Decimal("100"))
    if intra_state:
        half = money(taxable * gst_rate / Decimal("200"))
        return LineTax(taxable, half, half, ZERO)
    return LineTax(taxable, ZERO, ZERO, money(taxable * gst_rate / Decimal("100")))


@dataclass(frozen=True)
class Totals:
    subtotal: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    round_off: Decimal
    grand_total: Decimal

    @property
    def tax_total(self) -> Decimal:
        return self.cgst + self.sgst + self.igst


def totals(lines: list[LineTax], round_to_rupee: bool) -> Totals:
    sub = sum((ln.taxable for ln in lines), ZERO)
    c = sum((ln.cgst for ln in lines), ZERO)
    s = sum((ln.sgst for ln in lines), ZERO)
    i = sum((ln.igst for ln in lines), ZERO)
    raw = sub + c + s + i
    grand = raw.quantize(RUPEE, rounding=ROUND_HALF_UP) if round_to_rupee else raw
    return Totals(sub, c, s, i, grand - raw, grand)
