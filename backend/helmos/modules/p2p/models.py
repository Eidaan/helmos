"""Procure-to-Pay tables.

* ``suppliers``: who the company buys from, with the bank account payments go to.
* ``purchase_orders`` and lines: what was ordered, with received and billed quantities.
* ``goods_receipts`` and lines: what arrived against an order, and the stock entry that moved it.
* ``purchase_bills`` and lines: the supplier's invoice, matched to the order and the receipt.
* ``supplier_payments`` and allocations: money paid to suppliers and the bills it settled.
* ``tds_deposits``: tax deducted on bills and paid to the government.
* ``purchase_returns`` and lines: goods sent back to a supplier out of a goods receipt.
* ``supplier_debit_notes``, lines and allocations: what a supplier owes back on a bill
  (goods returned, or a price reduced), and the bills it was set against.
"""

from __future__ import annotations

import datetime as dt
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ...kernel.base import MONEY, QTY, RATE, Base, TenantMixin, created_at, uuid_pk
from ...kernel.crypto import Sealed
from ..inv.models import COST

Z = Decimal("0")


class Supplier(TenantMixin, Base):
    __tablename__ = "suppliers"
    __table_args__ = (UniqueConstraint("tenant_id", "code", name="uq_suppliers_code"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    gstin: Mapped[str | None] = mapped_column(String(15), index=True)
    state_code: Mapped[str] = mapped_column(String(2), nullable=False)
    pan: Mapped[str | None] = mapped_column(String(10))
    email: Mapped[str | None] = mapped_column(String(320))
    phone: Mapped[str | None] = mapped_column(String(20))
    address: Mapped[str] = mapped_column(Text, nullable=False, default="")
    payment_terms_days: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    msme: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    udyam_no: Mapped[str | None] = mapped_column(String(20))
    tds_section: Mapped[str | None] = mapped_column(String(10))
    aliases: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    # Where payments go. Changed only through its own approved command, never by an edit.
    bank_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    bank_account: Mapped[str | None] = mapped_column(Sealed)
    bank_ifsc: Mapped[str | None] = mapped_column(String(11))
    bank_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    bank_changed_by: Mapped[str | None] = mapped_column(String(80))
    extra: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = created_at()


class PurchaseOrder(TenantMixin, Base):
    __tablename__ = "purchase_orders"
    __table_args__ = (UniqueConstraint("tenant_id", "number", name="uq_purchase_orders_number"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    # draft | open | partly_received | received | closed | cancelled
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("suppliers.id"), index=True, nullable=False
    )
    expected_date: Mapped[dt.date | None] = mapped_column(Date)
    warehouse_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("warehouses.id"))
    place_of_supply: Mapped[str] = mapped_column(String(2), nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    subtotal: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    cgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    sgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    igst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    round_off: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    grand_total: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="manual")
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
    lines: Mapped[list[PurchaseOrderLine]] = relationship(
        cascade="all, delete-orphan", order_by="PurchaseOrderLine.line_no"
    )


class PurchaseOrderLine(TenantMixin, Base):
    __tablename__ = "purchase_order_lines"
    id: Mapped[uuid.UUID] = uuid_pk()
    po_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_orders.id", ondelete="CASCADE"), index=True, nullable=False
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("items.id"), nullable=False)
    description: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    hsn: Mapped[str] = mapped_column(String(8), nullable=False)
    qty: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    rate: Mapped[Decimal] = mapped_column(COST, nullable=False)
    gst_rate: Mapped[Decimal] = mapped_column(RATE, nullable=False)
    taxable: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    cgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    sgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    igst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    received_qty: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Z)
    billed_qty: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Z)
    # Value received but not yet billed, at the order rate (what sits in goods received not invoiced).
    received_value: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    billed_value: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    # Billed goods later sent back (covered by debit notes). Unbilled returns reduce received_qty.
    returned_qty: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Z)


class GoodsReceipt(TenantMixin, Base):
    __tablename__ = "goods_receipts"
    __table_args__ = (UniqueConstraint("tenant_id", "number", name="uq_goods_receipts_number"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    po_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_orders.id"), index=True, nullable=False
    )
    supplier_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("suppliers.id"), nullable=False)
    stock_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("stock_entries.id"))
    supplier_challan: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    value: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
    lines: Mapped[list[GoodsReceiptLine]] = relationship(
        cascade="all, delete-orphan", order_by="GoodsReceiptLine.line_no"
    )


class GoodsReceiptLine(TenantMixin, Base):
    __tablename__ = "goods_receipt_lines"
    id: Mapped[uuid.UUID] = uuid_pk()
    receipt_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("goods_receipts.id", ondelete="CASCADE"), index=True, nullable=False
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    po_line_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_order_lines.id"), index=True, nullable=False
    )
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("items.id"), nullable=False)
    qty: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    rate: Mapped[Decimal] = mapped_column(COST, nullable=False)
    value: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    batch_no: Mapped[str | None] = mapped_column(String(40))
    returned_qty: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Z)


class PurchaseBill(TenantMixin, Base):
    __tablename__ = "purchase_bills"
    __table_args__ = (UniqueConstraint("tenant_id", "number", name="uq_purchase_bills_number"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("suppliers.id"), index=True, nullable=False
    )
    supplier_invoice_no: Mapped[str] = mapped_column(String(40), nullable=False)
    supplier_invoice_key: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    supplier_invoice_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)  # when it is booked
    due_date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    # draft | unpaid | partly_paid | paid | cancelled
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)
    po_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("purchase_orders.id"), index=True)
    place_of_supply: Mapped[str] = mapped_column(String(2), nullable=False)
    reverse_charge: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    itc_eligible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    subtotal: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    cgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    sgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    igst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    round_off: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    grand_total: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    tds_section: Mapped[str | None] = mapped_column(String(10))
    tds_rate: Mapped[Decimal] = mapped_column(RATE, nullable=False, default=Z)
    tds_base: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    tds_amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    tds_note: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    tds_deposit_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("tds_deposits.id"))
    payable: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)  # owed to the supplier
    outstanding: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    # The three-way match: {"status": "matched" | "exceptions" | "no_order", "exceptions": [...]}
    match: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    inward_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("inward_invoices.id"))
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="manual")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
    lines: Mapped[list[PurchaseBillLine]] = relationship(
        cascade="all, delete-orphan", order_by="PurchaseBillLine.line_no"
    )


class PurchaseBillLine(TenantMixin, Base):
    __tablename__ = "purchase_bill_lines"
    id: Mapped[uuid.UUID] = uuid_pk()
    bill_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_bills.id", ondelete="CASCADE"), index=True, nullable=False
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    po_line_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_order_lines.id"), index=True
    )
    item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("items.id"))
    account_code: Mapped[str | None] = mapped_column(String(20))
    cost_centre: Mapped[str | None] = mapped_column(String(20))
    description: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    hsn: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    qty: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    rate: Mapped[Decimal] = mapped_column(COST, nullable=False)
    gst_rate: Mapped[Decimal] = mapped_column(RATE, nullable=False)
    taxable: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    cgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    sgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    igst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    # The part of this line that clears goods received not invoiced, at the order rate.
    grni_value: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    # Quantity and value already taken back by debit notes.
    debited_qty: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Z)
    debited_value: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    # Landed cost: freight, loading or clearing billed on goods already received. The cost is
    # added to the stock still on hand from that receipt; the rest goes to cost of goods sold.
    receipt_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("goods_receipts.id"), index=True
    )
    landed: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)


class SupplierPayment(TenantMixin, Base):
    __tablename__ = "supplier_payments"
    __table_args__ = (UniqueConstraint("tenant_id", "number", name="uq_supplier_payments_number"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("suppliers.id"), index=True, nullable=False
    )
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    unallocated: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    mode: Mapped[str] = mapped_column(String(20), nullable=False)
    reference: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    # The account it was paid to, as the supplier master held it then (last four digits only).
    paid_to: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
    allocations: Mapped[list[SupplierPaymentAllocation]] = relationship(cascade="all, delete-orphan")


class SupplierPaymentAllocation(TenantMixin, Base):
    __tablename__ = "supplier_payment_allocations"
    id: Mapped[uuid.UUID] = uuid_pk()
    payment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("supplier_payments.id", ondelete="CASCADE"), index=True, nullable=False
    )
    bill_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_bills.id"), index=True, nullable=False
    )
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)


class TdsDeposit(TenantMixin, Base):
    __tablename__ = "tds_deposits"
    __table_args__ = (UniqueConstraint("tenant_id", "number", name="uq_tds_deposits_number"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    period: Mapped[str] = mapped_column(String(7), nullable=False, index=True)  # YYYY-MM the tax was deducted in
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    challan: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    by_section: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()


class PurchaseReturn(TenantMixin, Base):
    __tablename__ = "purchase_returns"
    __table_args__ = (UniqueConstraint("tenant_id", "number", name="uq_purchase_returns_number"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("suppliers.id"), index=True, nullable=False
    )
    po_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("purchase_orders.id"), index=True)
    receipt_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("goods_receipts.id"), index=True, nullable=False
    )
    warehouse_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("warehouses.id"), nullable=False)
    reason: Mapped[str] = mapped_column(String(20), nullable=False)  # damaged | wrong_item | excess | quality | other
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="posted")
    value: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)  # stock value that left
    transporter: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    vehicle_no: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
    lines: Mapped[list[PurchaseReturnLine]] = relationship(
        cascade="all, delete-orphan", order_by="PurchaseReturnLine.line_no"
    )


class PurchaseReturnLine(TenantMixin, Base):
    __tablename__ = "purchase_return_lines"
    id: Mapped[uuid.UUID] = uuid_pk()
    return_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_returns.id", ondelete="CASCADE"), index=True, nullable=False
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    receipt_line_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("goods_receipt_lines.id"), index=True, nullable=False
    )
    po_line_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("purchase_order_lines.id"))
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("items.id"), nullable=False)
    qty: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    unbilled_qty: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Z)  # the rest is on debit notes
    cost: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)  # stock value issued


class SupplierDebitNote(TenantMixin, Base):
    __tablename__ = "supplier_debit_notes"
    __table_args__ = (UniqueConstraint("tenant_id", "number", name="uq_supplier_debit_notes_number"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("suppliers.id"), index=True, nullable=False
    )
    bill_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_bills.id"), index=True, nullable=False
    )
    return_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_returns.id"), index=True
    )
    reason: Mapped[str] = mapped_column(String(20), nullable=False)  # return | price | discount | shortage
    # The supplier's own credit note for this, when they have sent one (it is what reaches GSTR-2B).
    supplier_note_no: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    # open | applied
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open", index=True)
    subtotal: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    cgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    sgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    igst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)  # off what is owed to the supplier
    unapplied: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    inward_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("inward_invoices.id"))
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
    lines: Mapped[list[SupplierDebitNoteLine]] = relationship(
        cascade="all, delete-orphan", order_by="SupplierDebitNoteLine.line_no"
    )
    allocations: Mapped[list[SupplierDebitNoteAllocation]] = relationship(cascade="all, delete-orphan")


class SupplierDebitNoteLine(TenantMixin, Base):
    __tablename__ = "supplier_debit_note_lines"
    id: Mapped[uuid.UUID] = uuid_pk()
    note_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("supplier_debit_notes.id", ondelete="CASCADE"), index=True, nullable=False
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    bill_line_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_bill_lines.id"), index=True, nullable=False
    )
    description: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    hsn: Mapped[str] = mapped_column(String(8), nullable=False, default="")
    qty: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    rate: Mapped[Decimal] = mapped_column(COST, nullable=False)
    gst_rate: Mapped[Decimal] = mapped_column(RATE, nullable=False)
    taxable: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    cgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    sgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    igst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    cost: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)  # stock value returned, if any


class SupplierDebitNoteAllocation(TenantMixin, Base):
    __tablename__ = "supplier_debit_note_allocations"
    id: Mapped[uuid.UUID] = uuid_pk()
    note_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("supplier_debit_notes.id", ondelete="CASCADE"), index=True, nullable=False
    )
    bill_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_bills.id"), index=True, nullable=False
    )
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)


class SupplierRefund(TenantMixin, Base):
    """Money a supplier paid back: an unused advance, or the balance of a debit note with no bill
    left to set it against (Dr bank, Cr payables)."""

    __tablename__ = "supplier_refunds"
    __table_args__ = (UniqueConstraint("tenant_id", "number", name="uq_supplier_refunds_number"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    supplier_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("suppliers.id"), index=True, nullable=False
    )
    payment_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("supplier_payments.id"), index=True
    )
    debit_note_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("supplier_debit_notes.id"), index=True
    )
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    mode: Mapped[str] = mapped_column(String(20), nullable=False)
    reference: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    reason: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
