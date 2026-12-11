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


class CreateInvoice(_In):
    sales_order_id: uuid.UUID | None = None
    basis: Literal["delivered", "ordered"] = "delivered"
    customer_id: uuid.UUID | None = None
    lines: list[LineIn] | None = None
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
    # Tax the customer deducted at source (for example 194Q on goods, 194J on fees). The
    # invoice is settled by the money received plus this amount.
    tds_amount: Decimal = Field(default=Decimal("0"), ge=0, max_digits=16, decimal_places=2)
    tds_section: str | None = Field(default=None, pattern=r"^[0-9]{3}[A-Z]{0,3}$")

    @model_validator(mode="after")
    def _tds_section(self) -> RecordPayment:
        if self.tds_amount > 0 and not self.tds_section:
            raise ValueError("give the TDS section (such as 194Q) with the TDS amount")
        if self.tds_amount >= self.amount * 10:
            raise ValueError("the TDS amount looks too large for this receipt")
        return self


class SendReminder(_In):
    customer_id: uuid.UUID
    invoice_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)
    subject: str = Field(min_length=3, max_length=300)
    body: str = Field(min_length=10, max_length=5000)
