"""E-invoice payloads to the IRP's public JSON schema (version 1.1), and the sandbox IRN.

What is checked here mirrors what the portal rejects most often: GSTINs, PIN codes, HSN codes,
the document number format and totals that do not add up. A payload that passes these checks
is ``ready``; otherwise it is ``invalid`` with the reasons in plain words.

In sandbox mode the IRN is computed the way the portal describes it (a SHA-256 hash of the
supplier GSTIN, financial year, document type and document number) and the acknowledgement is
simulated. Nothing is sent anywhere.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..o2c.gst import STATE_CODES, valid_gstin

ZERO = Decimal("0")
PIN_RE = re.compile(r"(?<!\d)([1-9]\d{5})(?!\d)")
DOC_NO_RE = re.compile(r"^[A-Za-z1-9][A-Za-z0-9/-]{0,15}$")
HSN_RE = re.compile(r"^\d{4}(\d{2}){0,2}$")
# Unit quantity codes the portal accepts, from the common ways units are written.
UQC = {
    "NOS": "NOS",
    "NO": "NOS",
    "PCS": "PCS",
    "PC": "PCS",
    "KG": "KGS",
    "KGS": "KGS",
    "G": "GMS",
    "GM": "GMS",
    "GMS": "GMS",
    "L": "LTR",
    "LTR": "LTR",
    "ML": "MLT",
    "MLT": "MLT",
    "BOX": "BOX",
    "SET": "SET",
    "SETS": "SET",
    "PAC": "PAC",
    "PACK": "PAC",
    "DOZ": "DOZ",
    "MTR": "MTR",
    "M": "MTR",
    "UNT": "UNT",
    "BAG": "BAG",
    "BTL": "BTL",
    "CTN": "CTN",
}


def uqc(uom: str) -> str:
    return UQC.get(uom.strip().upper(), "OTH")


def fy_label(on: date, start_month: int = 4) -> str:
    first = on.year if on.month >= start_month else on.year - 1
    return f"{first}-{str(first + 1)[2:]}"


def _num(v: Decimal) -> float:
    return float(v.quantize(Decimal("0.01")))


@dataclass
class Address:
    addr1: str
    loc: str
    pin: int | None


def split_address(text: str) -> Address:
    """Street, city and PIN from a one-line address such as 'Plot 14, Hadapsar, Pune 411013'."""
    flat = " ".join(text.replace("\n", ", ").split())
    found = list(PIN_RE.finditer(flat))
    m = found[-1] if found else None  # the last six-digit number is the PIN
    pin = int(m.group(1)) if m else None
    rest = (flat[: m.start()] + flat[m.end() :]).strip(" ,-") if m else flat.strip(" ,")
    parts = [p.strip() for p in rest.split(",") if p.strip()]
    if len(parts) >= 2:
        loc, addr1 = parts[-1], ", ".join(parts[:-1])
    else:
        addr1 = loc = parts[0] if parts else ""
    return Address(addr1[:100], loc[:50], pin)


@dataclass
class Seller:
    gstin: str | None
    legal_name: str
    address: str
    state_code: str


@dataclass
class Buyer:
    gstin: str | None
    legal_name: str
    address: str
    state_code: str


@dataclass
class Line:
    description: str
    hsn: str
    qty: Decimal
    uom: str
    rate: Decimal
    taxable: Decimal
    gst_rate: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal


@dataclass
class Doc:
    number: str
    date: date
    place_of_supply: str
    subtotal: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    round_off: Decimal
    grand_total: Decimal
    lines: list[Line] = field(default_factory=list)
    typ: str = "INV"  # INV invoice, DBN debit note, CRN credit note
    # The invoice a credit or debit note corrects: (number, date).
    ref: tuple[str, date] | None = None


DOC_LABEL = {"INV": "Invoice", "DBN": "Debit note", "CRN": "Credit note"}


def _owner(name: str) -> str:
    return f"{name}'" if name.endswith("s") else f"{name}'s"


def build(seller: Seller, buyer: Buyer, doc: Doc) -> tuple[dict[str, Any], list[str]]:
    """The IRP JSON for one invoice, and what is wrong with it (empty when it can be reported)."""
    errors: list[str] = []
    if not seller.gstin or not valid_gstin(seller.gstin):
        errors.append("The company GSTIN is missing or not valid; set it in company settings")
    if not buyer.gstin or not valid_gstin(buyer.gstin):
        errors.append(f"{buyer.legal_name} has no valid GSTIN")
    s_addr, b_addr = split_address(seller.address), split_address(buyer.address)
    if s_addr.pin is None or len(s_addr.loc) < 3:
        errors.append("The company address needs a street, a city and a 6-digit PIN code")
    if b_addr.pin is None:
        errors.append(f"Add a 6-digit PIN code to {_owner(buyer.legal_name)} billing address")
    elif len(b_addr.loc) < 3:
        errors.append(f"{_owner(buyer.legal_name)} billing address needs a city")
    if not DOC_NO_RE.match(doc.number):
        errors.append(
            f"{DOC_LABEL.get(doc.typ, 'Document')} number {doc.number} must be 1 to 16 letters, digits, / or -, not starting with 0, / or -"
        )
    if doc.place_of_supply not in STATE_CODES:
        errors.append(f"Place of supply {doc.place_of_supply} is not a state code")
    if buyer.gstin and doc.place_of_supply != buyer.gstin[:2]:
        errors.append(
            f"Place of supply {doc.place_of_supply} differs from the buyer's GSTIN state {buyer.gstin[:2]}; "
            "check the delivery address"
        )
    intra = doc.place_of_supply == seller.state_code
    if intra and doc.igst > 0:
        errors.append("IGST is charged on a sale within the state; it should be CGST and SGST")
    if not intra and (doc.cgst > 0 or doc.sgst > 0):
        errors.append("CGST and SGST are charged on a sale to another state; it should be IGST")
    if not doc.lines:
        errors.append(f"The {DOC_LABEL.get(doc.typ, 'document').lower()} has no lines")
    if doc.typ in ("CRN", "DBN") and doc.ref is None:
        errors.append(f"The {DOC_LABEL[doc.typ].lower()} does not name the invoice it corrects")

    items: list[dict[str, Any]] = []
    for n, ln in enumerate(doc.lines, start=1):
        if not HSN_RE.match(ln.hsn or ""):
            errors.append(f"Line {n}: HSN code {ln.hsn or '(blank)'} must be 4, 6 or 8 digits")
        gross = (ln.qty * ln.rate).quantize(Decimal("0.01"))
        tax = ln.igst + ln.cgst + ln.sgst
        items.append(
            {
                "SlNo": str(n),
                "PrdDesc": ln.description[:300],
                "IsServc": "Y" if ln.hsn.startswith("99") else "N",
                "HsnCd": ln.hsn,
                "Qty": float(ln.qty),
                "Unit": uqc(ln.uom),
                "UnitPrice": _num(ln.rate),
                "TotAmt": _num(gross),
                "Discount": _num(max(gross - ln.taxable, ZERO)),
                "AssAmt": _num(ln.taxable),
                "GstRt": float(ln.gst_rate),
                "IgstAmt": _num(ln.igst),
                "CgstAmt": _num(ln.cgst),
                "SgstAmt": _num(ln.sgst),
                "TotItemVal": _num(ln.taxable + tax),
            }
        )
    sums = {
        "taxable": sum((ln.taxable for ln in doc.lines), ZERO),
        "igst": sum((ln.igst for ln in doc.lines), ZERO),
        "cgst": sum((ln.cgst for ln in doc.lines), ZERO),
        "sgst": sum((ln.sgst for ln in doc.lines), ZERO),
    }
    heads = {"taxable": doc.subtotal, "igst": doc.igst, "cgst": doc.cgst, "sgst": doc.sgst}
    for k, v in heads.items():
        if abs(sums[k] - v) > Decimal("0.01"):
            errors.append(f"Line {k} adds up to {sums[k]} but the invoice says {v}")
    total = doc.subtotal + doc.igst + doc.cgst + doc.sgst + doc.round_off
    if abs(total - doc.grand_total) > Decimal("0.01"):
        errors.append(f"The invoice total {doc.grand_total} does not equal value plus tax {total}")

    payload: dict[str, Any] = {
        "Version": "1.1",
        "TranDtls": {"TaxSch": "GST", "SupTyp": "B2B", "RegRev": "N", "IgstOnIntra": "N"},
        "DocDtls": {"Typ": doc.typ, "No": doc.number, "Dt": doc.date.strftime("%d/%m/%Y")},
        "SellerDtls": {
            "Gstin": seller.gstin or "",
            "LglNm": seller.legal_name[:100],
            "Addr1": s_addr.addr1,
            "Loc": s_addr.loc,
            "Pin": s_addr.pin,
            "Stcd": seller.state_code,
        },
        "BuyerDtls": {
            "Gstin": buyer.gstin or "",
            "LglNm": buyer.legal_name[:100],
            "Pos": doc.place_of_supply,
            "Addr1": b_addr.addr1,
            "Loc": b_addr.loc,
            "Pin": b_addr.pin,
            "Stcd": (buyer.gstin or buyer.state_code)[:2],
        },
        "ItemList": items,
        **(
            {"RefDtls": {"PrecDocDtls": [{"InvNo": doc.ref[0], "InvDt": doc.ref[1].strftime("%d/%m/%Y")}]}}
            if doc.ref
            else {}
        ),
        "ValDtls": {
            "AssVal": _num(doc.subtotal),
            "CgstVal": _num(doc.cgst),
            "SgstVal": _num(doc.sgst),
            "IgstVal": _num(doc.igst),
            "RndOffAmt": _num(doc.round_off),
            "TotInvVal": _num(doc.grand_total),
        },
    }
    return payload, errors


def irn(seller_gstin: str, fy: str, doc_type: str, doc_no: str) -> str:
    """The Invoice Reference Number: SHA-256 of supplier GSTIN, financial year, document type and number."""
    return hashlib.sha256(f"{seller_gstin}{fy}{doc_type}{doc_no}".encode()).hexdigest()


def sandbox_ack_no(irn_: str) -> str:
    """A stable 15-digit acknowledgement number for the sandbox (the portal issues its own)."""
    return "1" + str(int(irn_[:24], 16) % 10**14).zfill(14)


def qr_data(payload: dict[str, Any], irn_: str, at: datetime) -> dict[str, Any]:
    """The fields the portal signs into the e-invoice QR code. Unsigned here: sandbox only."""
    items = payload["ItemList"]
    main = max(items, key=lambda i: i["AssAmt"]) if items else {"HsnCd": ""}
    return {
        "SellerGstin": payload["SellerDtls"]["Gstin"],
        "BuyerGstin": payload["BuyerDtls"]["Gstin"],
        "DocNo": payload["DocDtls"]["No"],
        "DocTyp": payload["DocDtls"]["Typ"],
        "DocDt": payload["DocDtls"]["Dt"],
        "TotInvVal": payload["ValDtls"]["TotInvVal"],
        "ItemCnt": len(items),
        "MainHsnCode": main["HsnCd"],
        "Irn": irn_,
        "IrnDt": at.strftime("%Y-%m-%d %H:%M:%S"),
        "signed": False,
    }
