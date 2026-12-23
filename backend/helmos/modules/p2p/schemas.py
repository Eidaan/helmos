"""Procure-to-Pay command inputs (also the tool schemas agents call)."""

from __future__ import annotations

import datetime as dt
import re
import uuid
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from ...kernel.privacy import Secret
from ..o2c.gst import STATE_CODES, valid_gstin

PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
SECTION = r"^[0-9]{3}[A-Z]{0,3}$"
Money = Field(ge=0, max_digits=16, decimal_places=2)
Qty = Field(gt=0, max_digits=15, decimal_places=3)
Rate = Field(ge=0, max_digits=16, decimal_places=4)


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


def _pan(v: str | None) -> str | None:
    if v:
        v = v.upper()
        if not PAN_RE.match(v):
            raise ValueError("PAN is not valid (five letters, four digits, one letter)")
    return v or None


class CreateSupplier(_In):
    name: str = Field(min_length=2, max_length=200)
    gstin: str | None = Field(default=None, max_length=15)
    state_code: str | None = None
    pan: str | None = Field(default=None, max_length=10)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, pattern=r"^\+?[0-9 -]{7,20}$")
    address: str = Field(default="", max_length=1000)
    payment_terms_days: int = Field(default=30, ge=0, le=365)
    msme: bool = False
    udyam_no: str | None = Field(default=None, pattern=r"^UDYAM-[A-Z]{2}-[0-9]{2}-[0-9]{7}$")
    tds_section: str | None = Field(default=None, pattern=SECTION)
    aliases: list[str] = Field(default_factory=list, max_length=20)
    extra: dict[str, Any] = Field(default_factory=dict)

    @field_validator("gstin")
    @classmethod
    def _gstin(cls, v: str | None) -> str | None:
        if v:
            v = v.upper()
            if not valid_gstin(v):
                raise ValueError("GSTIN is not valid (format or check digit)")
        return v or None

    @field_validator("pan")
    @classmethod
    def _pan_ok(cls, v: str | None) -> str | None:
        return _pan(v)

    @model_validator(mode="after")
    def _derive(self) -> CreateSupplier:
        if self.state_code is not None and self.state_code not in STATE_CODES:
            raise ValueError(f"unknown GST state code {self.state_code}")
        if self.gstin:
            if self.state_code and self.state_code != self.gstin[:2]:
                raise ValueError("state_code does not match the GSTIN")
            self.state_code = self.gstin[:2]
            pan = self.gstin[2:12]
            if self.pan and self.pan != pan:
                raise ValueError("the PAN does not match the one inside the GSTIN")
            self.pan = pan
        if not self.state_code:
            raise ValueError("state_code is needed when there is no GSTIN")
        if self.udyam_no and not self.msme:
            self.msme = True
        return self


class UpdateSupplier(_In):
    """Change a supplier's details. Bank details change only through set_supplier_bank."""

    supplier_id: uuid.UUID
    name: str | None = Field(default=None, min_length=2, max_length=200)
    pan: str | None = Field(default=None, max_length=10)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, pattern=r"^\+?[0-9 -]{7,20}$")
    address: str | None = Field(default=None, max_length=1000)
    payment_terms_days: int | None = Field(default=None, ge=0, le=365)
    msme: bool | None = None
    udyam_no: str | None = Field(default=None, pattern=r"^UDYAM-[A-Z]{2}-[0-9]{2}-[0-9]{7}$")
    tds_section: str | None = Field(default=None, pattern=r"^([0-9]{3}[A-Z]{0,3}|none)$")
    aliases: list[str] | None = Field(default=None, max_length=20)
    is_active: bool | None = None

    @field_validator("pan")
    @classmethod
    def _pan_ok(cls, v: str | None) -> str | None:
        return _pan(v)


class SetSupplierBank(_In):
    """Change where a supplier is paid. Always needs a finance head, and payments soon after
    a change need one too, because a changed bank account is the usual shape of payment fraud."""

    supplier_id: uuid.UUID
    bank_name: str = Field(min_length=2, max_length=120)
    account_number: Annotated[str, Secret()] = Field(pattern=r"^[0-9]{9,18}$")
    ifsc: str = Field(max_length=11)
    reason: str = Field(min_length=5, max_length=500)
    confirmed_how: str = Field(
        min_length=5,
        max_length=300,
        description="How the new details were confirmed with the supplier, such as a call to a known number",
    )

    @field_validator("ifsc")
    @classmethod
    def _ifsc(cls, v: str) -> str:
        v = v.upper()
        if not IFSC_RE.match(v):
            raise ValueError("IFSC is not valid (four letters, a zero, six letters or digits)")
        return v


class POLineIn(_In):
    item_id: uuid.UUID | None = None
    sku: str | None = Field(default=None, max_length=40)
    qty: Decimal = Qty
    rate: Decimal = Rate
    description: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def _ref(self) -> POLineIn:
        if (self.item_id is None) == (self.sku is None):
            raise ValueError("give exactly one of item_id or sku")
        return self


class CreatePurchaseOrder(_In):
    supplier_id: uuid.UUID
    date: dt.date | None = None
    expected_date: dt.date | None = None
    warehouse: str | None = Field(default=None, pattern=r"^[A-Z0-9][A-Z0-9_-]{0,19}$")
    notes: str = Field(default="", max_length=2000)
    source: str = Field(default="manual", max_length=40)
    lines: list[POLineIn] = Field(min_length=1, max_length=200)


class PORef(_In):
    po_id: uuid.UUID


class CancelPurchaseOrder(_In):
    po_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=500)


class ReceiveLineIn(_In):
    po_line_id: uuid.UUID | None = None
    sku: str | None = Field(default=None, max_length=40)
    qty: Decimal = Qty
    batch_no: str | None = Field(default=None, min_length=1, max_length=40, pattern=r"^[A-Za-z0-9._/-]+$")
    mfg_date: dt.date | None = None
    expiry_date: dt.date | None = None

    @model_validator(mode="after")
    def _ref(self) -> ReceiveLineIn:
        if (self.po_line_id is None) == (self.sku is None):
            raise ValueError("give exactly one of po_line_id or sku")
        return self


class ReceiveGoods(_In):
    """Goods arrived against an order. Stock moves in at the order rate, and the value waits in
    goods received not invoiced until the supplier's bill clears it."""

    po_id: uuid.UUID
    date: dt.date | None = None
    warehouse: str | None = Field(default=None, pattern=r"^[A-Z0-9][A-Z0-9_-]{0,19}$")
    supplier_challan: str = Field(default="", max_length=80)
    lines: list[ReceiveLineIn] = Field(min_length=1, max_length=200)


class BillLineIn(_In):
    """A bill line is one of: an order line (po_line_id), an item (sku), an expense account, or
    a landed cost (receipt_id): freight, loading or clearing on goods already received, which is
    added to the cost of that stock."""

    po_line_id: uuid.UUID | None = None
    receipt_id: uuid.UUID | None = None
    sku: str | None = Field(default=None, max_length=40)
    account: str | None = Field(default=None, pattern=r"^[0-9A-Z]{2,20}$")
    description: str | None = Field(default=None, max_length=300)
    hsn: str | None = Field(default=None, pattern=r"^[0-9]{4,8}$")
    qty: Decimal = Field(default=Decimal("1"), gt=0, max_digits=15, decimal_places=3)
    rate: Decimal = Rate
    gst_rate: Decimal | None = Field(default=None, ge=0, le=100)
    cost_centre: str | None = Field(
        default=None, pattern=r"^[A-Z0-9]{2,12}$", description="cost centre, for an expense account line"
    )

    @model_validator(mode="after")
    def _ref(self) -> BillLineIn:
        given = sum(x is not None for x in (self.po_line_id, self.sku, self.account, self.receipt_id))
        if given != 1:
            raise ValueError("give exactly one of po_line_id, sku, account or receipt_id")
        if self.cost_centre and not self.account:
            raise ValueError("a cost centre goes on an expense account line")
        if (self.account or self.receipt_id) and self.gst_rate is None:
            raise ValueError("an expense or landed cost line needs its gst_rate")
        return self


class CreateBill(_In):
    """Draft a supplier's bill. Lines against an order are checked against what was ordered
    and received; the result of that check decides who has to approve it."""

    supplier_id: uuid.UUID
    supplier_invoice_no: str = Field(min_length=1, max_length=16)
    supplier_invoice_date: dt.date
    date: dt.date | None = None
    po_id: uuid.UUID | None = None
    reverse_charge: bool = False
    itc_eligible: bool = True
    tds_section: str | None = Field(default=None, pattern=r"^([0-9]{3}[A-Z]{0,3}|none)$")
    stated_total: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=2)
    notes: str = Field(default="", max_length=2000)
    source: str = Field(default="manual", max_length=40)
    lines: list[BillLineIn] = Field(min_length=1, max_length=200)


class BillRef(_In):
    bill_id: uuid.UUID


class CancelBill(_In):
    bill_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=500)


class PayAllocationIn(_In):
    bill_id: uuid.UUID
    amount: Decimal = Field(gt=0, max_digits=16, decimal_places=2)


class RecordSupplierPayment(_In):
    """Record money already paid to a supplier and settle bills with it (earliest due first
    unless allocations are given). Helmos does not move money; it records what was paid."""

    supplier_id: uuid.UUID
    amount: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    date: dt.date | None = None
    mode: Literal["bank", "neft", "rtgs", "imps", "upi", "cheque", "cash"] = "bank"
    reference: str = Field(default="", max_length=80)
    allocations: list[PayAllocationIn] | None = None
    # An advance: keep the whole amount on account, to set against a later bill.
    on_account: bool = False

    @model_validator(mode="after")
    def _advance(self) -> RecordSupplierPayment:
        if self.on_account and self.allocations:
            raise ValueError("an advance kept on account has no allocations")
        return self


class PayBills(_In):
    """Pay bills in full, one payment per supplier, into the account on the supplier master."""

    bill_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    date: dt.date | None = None
    mode: Literal["bank", "neft", "rtgs", "imps", "upi", "cheque"] = "neft"
    reference: str = Field(default="", max_length=60)


class DepositTds(_In):
    """Record TDS deducted in a month as paid to the government with a challan."""

    period: str = Field(pattern=r"^20[0-9]{2}-(0[1-9]|1[0-2])$")
    date: dt.date | None = None
    challan: str = Field(min_length=5, max_length=40)
    mode: Literal["bank", "neft", "rtgs", "imps", "upi"] = "bank"


class ReturnLineIn(_In):
    receipt_line_id: uuid.UUID
    qty: Decimal = Qty


class ReturnGoods(_In):
    """Send goods from a receipt back to the supplier. Stock leaves at cost. Goods not yet billed
    come off goods received not invoiced; goods already billed get a debit note on the bill."""

    receipt_id: uuid.UUID
    date: dt.date | None = None
    reason: Literal["damaged", "wrong_item", "excess", "quality", "other"]
    supplier_note_no: str = Field(default="", max_length=40)
    transporter: str = Field(default="", max_length=120)
    vehicle_no: str = Field(default="", max_length=20)
    notes: str = Field(default="", max_length=2000)
    lines: list[ReturnLineIn] = Field(min_length=1, max_length=200)


class DebitNoteLineIn(_In):
    """A reduction on one bill line: ``qty`` units at ``rate`` less (before GST)."""

    bill_line_id: uuid.UUID
    qty: Decimal = Qty
    rate: Decimal = Field(gt=0, max_digits=16, decimal_places=4)


class RaiseDebitNote(_In):
    """Claim money back from a supplier on a booked bill: a price agreed lower, a discount, or
    any other reduction. For goods sent back use p2p.return_goods, which raises the note itself."""

    bill_id: uuid.UUID
    date: dt.date | None = None
    reason: Literal["price", "discount", "other"]
    supplier_note_no: str = Field(default="", max_length=40)
    notes: str = Field(default="", max_length=2000)
    lines: list[DebitNoteLineIn] = Field(min_length=1, max_length=200)


class ApplySupplierCredit(_In):
    """Set an advance (or unused payment) or an open debit note against open bills of the same
    supplier. Nothing is posted: both sides already sit in trade payables."""

    source: Literal["payment", "debit_note"]
    source_id: uuid.UUID
    date: dt.date | None = None
    allocations: list[PayAllocationIn] | None = None


class RecordSupplierRefund(_In):
    """Record money a supplier paid back out of an advance or an open debit note."""

    source: Literal["payment", "debit_note"]
    source_id: uuid.UUID
    amount: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    date: dt.date | None = None
    mode: Literal["bank", "neft", "rtgs", "imps", "upi", "cheque", "cash"] = "neft"
    reference: str = Field(default="", max_length=80)
    reason: str = Field(min_length=3, max_length=300)
