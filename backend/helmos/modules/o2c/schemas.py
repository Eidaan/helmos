"""Command inputs. These Pydantic models are also the JSON schemas agents call tools with."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from .gst import STATE_CODES, valid_gstin

Money = Decimal


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LineIn(_In):
    item_id: uuid.UUID | None = None
    sku: str | None = Field(default=None, max_length=40)
    qty: Decimal = Field(gt=0, max_digits=15, decimal_places=3)
    rate: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=2)
    discount_pct: Decimal = Field(default=Decimal("0"), ge=0, le=100, max_digits=6, decimal_places=3)
    description: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def _item_ref(self) -> LineIn:
        if (self.item_id is None) == (self.sku is None):
            raise ValueError("give exactly one of item_id or sku")
        return self


def _check_state(v: str | None) -> str | None:
    if v is not None and v not in STATE_CODES:
        raise ValueError(f"unknown GST state code {v}")
    return v


class CreateCustomer(_In):
    name: str = Field(min_length=2, max_length=200)
    gstin: str | None = Field(default=None, max_length=15)
    state_code: str | None = None
    email: EmailStr | None = None
    phone: str | None = Field(default=None, pattern=r"^\+?[0-9 -]{7,20}$")
    billing_address: str = Field(default="", max_length=1000)
    credit_limit: Decimal = Field(default=Decimal("0"), ge=0, max_digits=16, decimal_places=2)
    payment_terms_days: int = Field(default=30, ge=0, le=365)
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

    @field_validator("state_code")
    @classmethod
    def _state(cls, v: str | None) -> str | None:
        return _check_state(v)

    @model_validator(mode="after")
    def _derive_state(self) -> CreateCustomer:
        if self.gstin:
            if self.state_code and self.state_code != self.gstin[:2]:
                raise ValueError("state_code does not match the GSTIN")
            self.state_code = self.gstin[:2]
        if not self.state_code:
            raise ValueError("state_code is needed when there is no GSTIN")
        return self


class UpdateCustomer(_In):
    customer_id: uuid.UUID
    name: str | None = Field(default=None, min_length=2, max_length=200)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, pattern=r"^\+?[0-9 -]{7,20}$")
    billing_address: str | None = Field(default=None, max_length=1000)
    payment_terms_days: int | None = Field(default=None, ge=0, le=365)
    aliases: list[str] | None = Field(default=None, max_length=20)
    extra: dict[str, Any] | None = None


class SetCreditLimit(_In):
    customer_id: uuid.UUID
    new_limit: Decimal = Field(ge=0, max_digits=16, decimal_places=2)
    reason: str = Field(min_length=3, max_length=500)


class SetCreditHold(_In):
    customer_id: uuid.UUID
    hold: bool
    reason: str = Field(min_length=3, max_length=500)


class CreateItem(_In):
    sku: str = Field(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9._/-]+$")
    name: str = Field(min_length=2, max_length=200)
    hsn: str = Field(pattern=r"^[0-9]{4,8}$")
    uom: str = Field(default="NOS", max_length=12)
    rate: Decimal = Field(ge=0, max_digits=16, decimal_places=2)
    gst_rate: Decimal = Field(ge=0, le=100)
    extra: dict[str, Any] = Field(default_factory=dict)


class UpdateItem(_In):
    item_id: uuid.UUID
    name: str | None = Field(default=None, min_length=2, max_length=200)
    rate: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=2)
    gst_rate: Decimal | None = Field(default=None, ge=0, le=100)
    extra: dict[str, Any] | None = None


class CreateQuote(_In):
    customer_id: uuid.UUID
    date: dt.date | None = None
    valid_days: int = Field(default=15, ge=1, le=180)
    lines: list[LineIn] = Field(min_length=1, max_length=200)
    notes: str = Field(default="", max_length=2000)


class QuoteRef(_In):
    quote_id: uuid.UUID


class RejectQuote(QuoteRef):
    reason: str = Field(default="", max_length=500)


class CreateSalesOrder(_In):
    customer_id: uuid.UUID
    date: dt.date | None = None
    delivery_date: dt.date | None = None
    customer_ref: str = Field(default="", max_length=80)
    lines: list[LineIn] = Field(min_length=1, max_length=200)
    notes: str = Field(default="", max_length=2000)
    source: Literal["manual", "email", "quote", "api", "agent"] = "manual"


class SalesOrderRef(_In):
    sales_order_id: uuid.UUID


class CancelSalesOrder(SalesOrderRef):
    reason: str = Field(min_length=3, max_length=500)


class DeliveryLineIn(_In):
    so_line_id: uuid.UUID
    qty: Decimal = Field(gt=0, max_digits=15, decimal_places=3)
    batch_no: str | None = Field(default=None, min_length=1, max_length=40)


class CreateDelivery(_In):
    sales_order_id: uuid.UUID
    date: dt.date | None = None
    lines: list[DeliveryLineIn] | None = None
    transporter: str = Field(default="", max_length=120)
    vehicle_no: str = Field(default="", max_length=20)
    warehouse: str | None = Field(default=None, pattern=r"^[A-Z0-9][A-Z0-9_-]{0,19}$")


class DeliveryRef(_In):
    delivery_id: uuid.UUID


class ChargeIn(_In):
    """Freight, packing or insurance billed on top of the goods, before GST."""

    kind: Literal["freight", "packing", "insurance", "other"]
    amount: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    description: str = Field(default="", max_length=120)


class CreateInvoice(_In):
    sales_order_id: uuid.UUID | None = None
    basis: Literal["delivered", "ordered"] = "delivered"
    customer_id: uuid.UUID | None = None
    lines: list[LineIn] | None = None
    charges: list[ChargeIn] = Field(default_factory=list, max_length=10)
    date: dt.date | None = None
    notes: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def _source(self) -> CreateInvoice:
        if self.sales_order_id is None and (self.customer_id is None or not self.lines):
            raise ValueError("give a sales_order_id, or a customer_id with lines")
        if self.sales_order_id is not None and (self.customer_id is not None or self.lines):
            raise ValueError("an invoice from a sales order takes its customer and lines from the order")
        return self


class InvoiceRef(_In):
    invoice_id: uuid.UUID


class CancelInvoice(InvoiceRef):
    reason: str = Field(min_length=3, max_length=500)


class NoteLineIn(_In):
    """One line of a credit or debit note, pointing at the invoice line it corrects.

    For a return, ``qty`` is what came back and ``rate`` defaults to the taxable value per
    unit the customer was billed. For a price change, ``qty`` is the quantity it applies to
    and ``rate`` is the change per unit.
    """

    invoice_line_id: uuid.UUID
    qty: Decimal = Field(gt=0, max_digits=15, decimal_places=3)
    rate: Decimal | None = Field(default=None, gt=0, max_digits=16, decimal_places=2)


class CreateCreditNote(_In):
    invoice_id: uuid.UUID
    reason: Literal["return", "price", "discount", "damaged", "other"]
    lines: list[NoteLineIn] = Field(min_length=1, max_length=200)
    date: dt.date | None = None
    # Returned goods go back into stock unless they were scrapped. Defaults to yes for returns.
    restock: bool | None = None
    warehouse: str | None = Field(default=None, pattern=r"^[A-Z0-9][A-Z0-9_-]{0,19}$")
    notes: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def _restock(self) -> CreateCreditNote:
        if self.restock and self.reason != "return":
            raise ValueError("only a return brings goods back into stock")
        if self.reason != "return":
            missing = [ln.invoice_line_id for ln in self.lines if ln.rate is None]
            if missing:
                raise ValueError("give the price change per unit (rate) on every line")
        return self


class CreditNoteRef(_In):
    credit_note_id: uuid.UUID


class CancelCreditNote(CreditNoteRef):
    reason: str = Field(min_length=3, max_length=500)


class CreateDebitNote(_In):
    invoice_id: uuid.UUID
    reason: Literal["price", "short_billed", "charges", "other"]
    lines: list[NoteLineIn] = Field(default_factory=list, max_length=200)
    charges: list[ChargeIn] = Field(default_factory=list, max_length=10)
    date: dt.date | None = None
    notes: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def _something(self) -> CreateDebitNote:
        if not self.lines and not self.charges:
            raise ValueError("a debit note needs at least one line or charge")
        if any(ln.rate is None for ln in self.lines):
            raise ValueError("give the extra amount per unit (rate) on every line")
        return self


class ClearingIn(_In):
    invoice_id: uuid.UUID
    amount: Decimal = Field(gt=0, max_digits=16, decimal_places=2)


class ApplyCredit(_In):
    """Set a customer's advances, unused receipts and open credit notes against open invoices.

    Without a source, the oldest credit goes first; without allocations, the invoice due
    first is cleared first.
    """

    customer_id: uuid.UUID
    payment_id: uuid.UUID | None = None
    credit_note_id: uuid.UUID | None = None
    allocations: list[ClearingIn] | None = Field(default=None, max_length=100)

    @model_validator(mode="after")
    def _one_source(self) -> ApplyCredit:
        if self.payment_id is not None and self.credit_note_id is not None:
            raise ValueError("give a payment or a credit note, not both")
        return self


class AllocationIn(_In):
    invoice_id: uuid.UUID
    amount: Decimal = Field(gt=0, max_digits=16, decimal_places=2)


class RecordPayment(_In):
    customer_id: uuid.UUID
    amount: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    date: dt.date | None = None
    mode: Literal["bank", "neft", "rtgs", "imps", "upi", "cheque", "cash"] = "bank"
    reference: str = Field(default="", max_length=80)
    allocations: list[AllocationIn] | None = None
    # Keep the whole receipt as an advance on account even if invoices are open.
    on_account: bool = False
    # Tax the customer deducted at source (for example 194Q on goods, 194J on fees). The
    # invoice is settled by the money received plus this amount.
    tds_amount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=16, decimal_places=2)
    tds_section: str | None = Field(default=None, pattern=r"^[0-9]{3}[A-Z]{0,3}$")
    # The bank statement line this money is. It is ticked off when the amounts agree.
    bank_line_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _tds_section(self) -> RecordPayment:
        if self.tds_amount > 0 and not self.tds_section:
            raise ValueError("give the TDS section (such as 194Q) with the TDS amount")
        if self.tds_amount >= self.amount * 10:
            raise ValueError("the TDS amount looks too large for this receipt")
        if self.on_account and self.allocations:
            raise ValueError("an advance on account takes no allocations")
        return self


class SendReminder(_In):
    customer_id: uuid.UUID
    invoice_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)
    subject: str = Field(min_length=3, max_length=300)
    body: str = Field(min_length=10, max_length=5000)


class RefundCustomer(_In):
    """Pay a customer back out of an advance or unused receipt, or the credit left on a credit note."""

    customer_id: uuid.UUID
    payment_id: uuid.UUID | None = None
    credit_note_id: uuid.UUID | None = None
    amount: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    date: dt.date | None = None
    mode: Literal["bank", "neft", "rtgs", "imps", "upi", "cheque", "cash"] = "neft"
    reference: str = Field(default="", max_length=80)
    reason: str = Field(min_length=3, max_length=300)

    @model_validator(mode="after")
    def _one_source(self) -> RefundCustomer:
        if (self.payment_id is None) == (self.credit_note_id is None):
            raise ValueError("give exactly one of payment_id or credit_note_id")
        return self
