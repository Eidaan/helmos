from __future__ import annotations

import datetime as dt
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, Date, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, declared_attr, mapped_column, relationship

from ...kernel.base import MONEY, QTY, RATE, Base, TenantMixin, created_at, uuid_pk

Z = Decimal("0")


class Customer(TenantMixin, Base):
    __tablename__ = "customers"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    gstin: Mapped[str | None] = mapped_column(String(15))
    state_code: Mapped[str] = mapped_column(String(2), nullable=False)
    email: Mapped[str | None] = mapped_column(String(320))
    phone: Mapped[str | None] = mapped_column(String(20))
    billing_address: Mapped[str] = mapped_column(Text, nullable=False, default="")
    credit_limit: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    payment_terms_days: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    credit_hold: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    aliases: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    extra: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = created_at()


class Item(TenantMixin, Base):
    __tablename__ = "items"
    __table_args__ = (UniqueConstraint("tenant_id", "sku"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    sku: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    hsn: Mapped[str] = mapped_column(String(8), nullable=False)
    uom: Mapped[str] = mapped_column(String(12), nullable=False, default="NOS")
    rate: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    gst_rate: Mapped[Decimal] = mapped_column(RATE, nullable=False)
    extra: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Stock settings, used when the company keeps inventory.
    is_stock_item: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    has_batch: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    shelf_life_days: Mapped[int | None] = mapped_column(Integer)
    reorder_level: Mapped[Decimal | None] = mapped_column(QTY)
    reorder_qty: Mapped[Decimal | None] = mapped_column(QTY)
    lead_time_days: Mapped[int | None] = mapped_column(Integer)
    # Purchase receipts of this item wait in quality stock until inspected.
    inspect_on_receipt: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class _Doc(TenantMixin):
    """Header fields shared by quotes, orders and invoices."""

    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)
    place_of_supply: Mapped[str] = mapped_column(String(2), nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    subtotal: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    cgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    sgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    igst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    round_off: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    grand_total: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()

    @declared_attr
    def customer_id(cls) -> Mapped[uuid.UUID]:
        return mapped_column(UUID(as_uuid=True), ForeignKey("customers.id"), index=True, nullable=False)


class _Line(TenantMixin):
    id: Mapped[uuid.UUID] = uuid_pk()
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    description: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    hsn: Mapped[str] = mapped_column(String(8), nullable=False)
    qty: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    rate: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    discount_pct: Mapped[Decimal] = mapped_column(RATE, nullable=False, default=Z)
    gst_rate: Mapped[Decimal] = mapped_column(RATE, nullable=False)
    taxable: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    cgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    sgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    igst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)

    @declared_attr
    def item_id(cls) -> Mapped[uuid.UUID]:
        return mapped_column(UUID(as_uuid=True), ForeignKey("items.id"), nullable=False)


class Quote(_Doc, Base):
    __tablename__ = "quotes"
    __table_args__ = (UniqueConstraint("tenant_id", "number"),)
    valid_until: Mapped[dt.date] = mapped_column(Date, nullable=False)
    lines: Mapped[list[QuoteLine]] = relationship(cascade="all, delete-orphan", order_by="QuoteLine.line_no")


class QuoteLine(_Line, Base):
    __tablename__ = "quote_lines"
    quote_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("quotes.id", ondelete="CASCADE"), index=True, nullable=False
    )


class SalesOrder(_Doc, Base):
    __tablename__ = "sales_orders"
    __table_args__ = (UniqueConstraint("tenant_id", "number"),)
    quote_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("quotes.id"))
    customer_ref: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    delivery_date: Mapped[dt.date | None] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="manual")
    lines: Mapped[list[SalesOrderLine]] = relationship(cascade="all, delete-orphan", order_by="SalesOrderLine.line_no")


class SalesOrderLine(_Line, Base):
    __tablename__ = "sales_order_lines"
    sales_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sales_orders.id", ondelete="CASCADE"), index=True, nullable=False
    )
    delivered_qty: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Z)
    invoiced_qty: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Z)


class Delivery(TenantMixin, Base):
    __tablename__ = "deliveries"
    __table_args__ = (UniqueConstraint("tenant_id", "number"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    sales_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sales_orders.id"), index=True, nullable=False
    )
    customer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("customers.id"), nullable=False)
    transporter: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    vehicle_no: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    warehouse_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("warehouses.id"))
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
    lines: Mapped[list[DeliveryLine]] = relationship(cascade="all, delete-orphan", order_by="DeliveryLine.line_no")


class DeliveryLine(TenantMixin, Base):
    __tablename__ = "delivery_lines"
    id: Mapped[uuid.UUID] = uuid_pk()
    delivery_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("deliveries.id", ondelete="CASCADE"), index=True, nullable=False
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    so_line_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sales_order_lines.id"), nullable=False
    )
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("items.id"), nullable=False)
    qty: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    batch_no: Mapped[str | None] = mapped_column(String(40))
    cost: Mapped[Decimal | None] = mapped_column(MONEY)


class SalesInvoice(_Doc, Base):
    __tablename__ = "sales_invoices"
    __table_args__ = (UniqueConstraint("tenant_id", "number"),)
    sales_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sales_orders.id"), index=True
    )
    due_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    outstanding: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    last_reminder_on: Mapped[dt.date | None] = mapped_column(Date)
    # "invoice" or "debit_note". A debit note bills more against an earlier invoice (a price
    # rise, short billing, charges left out) and is an open item like any invoice.
    doc_kind: Mapped[str] = mapped_column(String(12), nullable=False, default="invoice", server_default="invoice")
    against_invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sales_invoices.id"), index=True
    )
    reason: Mapped[str] = mapped_column(String(40), nullable=False, default="", server_default="")
    lines: Mapped[list[SalesInvoiceLine]] = relationship(
        cascade="all, delete-orphan", order_by="SalesInvoiceLine.line_no"
    )
    charges: Mapped[list[SalesInvoiceCharge]] = relationship(
        cascade="all, delete-orphan", order_by="SalesInvoiceCharge.line_no"
    )

    @property
    def charges_taxable(self) -> Decimal:
        return sum((c.taxable for c in self.charges), Z)


class SalesInvoiceLine(_Line, Base):
    __tablename__ = "sales_invoice_lines"
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sales_invoices.id", ondelete="CASCADE"), index=True, nullable=False
    )
    so_line_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("sales_order_lines.id"))


class SalesInvoiceCharge(TenantMixin, Base):
    """Freight, packing or insurance billed on an invoice.

    Under GST these are part of the value of the goods, so each charge is split across the
    invoice's GST rates in proportion to the taxable value at each rate and taxed at that rate.
    One row per charge and rate.
    """

    __tablename__ = "sales_invoice_charges"
    id: Mapped[uuid.UUID] = uuid_pk()
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sales_invoices.id", ondelete="CASCADE"), index=True, nullable=False
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    description: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    gst_rate: Mapped[Decimal] = mapped_column(RATE, nullable=False)
    taxable: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    cgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    sgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    igst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)


class CreditNote(TenantMixin, Base):
    """A GST credit note against a posted invoice: goods returned, a price cut or a discount.

    draft -> open (credit left to use) -> applied, or cancelled while still a draft. Posting
    reverses the sale and its output GST; returned goods come back into stock at the cost they
    went out at.
    """

    __tablename__ = "credit_notes"
    __table_args__ = (UniqueConstraint("tenant_id", "number"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id"), index=True, nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sales_invoices.id"), index=True, nullable=False
    )
    place_of_supply: Mapped[str] = mapped_column(String(2), nullable=False)
    reason: Mapped[str] = mapped_column(String(20), nullable=False)
    restock: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    warehouse_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("warehouses.id"))
    subtotal: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    cgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    sgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    igst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    round_off: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    grand_total: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    unapplied: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
    lines: Mapped[list[CreditNoteLine]] = relationship(cascade="all, delete-orphan", order_by="CreditNoteLine.line_no")
    allocations: Mapped[list[CreditNoteAllocation]] = relationship(cascade="all, delete-orphan")


class CreditNoteLine(TenantMixin, Base):
    __tablename__ = "credit_note_lines"
    id: Mapped[uuid.UUID] = uuid_pk()
    note_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("credit_notes.id", ondelete="CASCADE"), index=True, nullable=False
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    invoice_line_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sales_invoice_lines.id"), nullable=False
    )
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("items.id"), nullable=False)
    description: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    hsn: Mapped[str] = mapped_column(String(8), nullable=False)
    qty: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    rate: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    gst_rate: Mapped[Decimal] = mapped_column(RATE, nullable=False)
    taxable: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    cgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    sgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    igst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    cost: Mapped[Decimal | None] = mapped_column(MONEY)


class CreditNoteAllocation(TenantMixin, Base):
    """Credit from a note set against an open invoice or debit note."""

    __tablename__ = "credit_note_allocations"
    id: Mapped[uuid.UUID] = uuid_pk()
    note_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("credit_notes.id", ondelete="CASCADE"), index=True, nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sales_invoices.id"), index=True, nullable=False
    )
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)


class Payment(TenantMixin, Base):
    __tablename__ = "payments"
    __table_args__ = (UniqueConstraint("tenant_id", "number"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id"), index=True, nullable=False
    )
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    unallocated: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    # Tax the customer deducted at source and paid to the government on our behalf.
    tds_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    tds_section: Mapped[str | None] = mapped_column(String(10))
    mode: Mapped[str] = mapped_column(String(20), nullable=False)
    reference: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
    allocations: Mapped[list[PaymentAllocation]] = relationship(cascade="all, delete-orphan")


class PaymentAllocation(TenantMixin, Base):
    __tablename__ = "payment_allocations"
    id: Mapped[uuid.UUID] = uuid_pk()
    payment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payments.id", ondelete="CASCADE"), index=True, nullable=False
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sales_invoices.id"), index=True, nullable=False
    )
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    # Set when an advance or unused receipt is cleared against an invoice later.
    date: Mapped[dt.date | None] = mapped_column(Date)


class CustomerRefund(TenantMixin, Base):
    """Money paid back to a customer out of an advance, an unused receipt or an open credit note.

    The credit it came from goes down by the amount and the bank is paid (Dr receivable,
    Cr bank). A refund is final: a mistake is corrected with a new receipt.
    """

    __tablename__ = "customer_refunds"
    __table_args__ = (UniqueConstraint("tenant_id", "number", name="uq_customer_refunds_number"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("customers.id"), index=True, nullable=False
    )
    payment_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("payments.id"), index=True)
    credit_note_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("credit_notes.id"), index=True
    )
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    mode: Mapped[str] = mapped_column(String(20), nullable=False)
    reference: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    reason: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
