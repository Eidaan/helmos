"""GST compliance tables.

* ``einvoices``: the e-invoice for a sales invoice, its IRP payload, and the IRN once reported.
* ``inward_invoices``: the purchase register, one row per supplier invoice with its input tax.
* ``gstr2b_imports`` and ``gstr2b_lines``: a GSTR-2B statement as downloaded, and how each of
  its invoices matched the register.
* ``gst_returns``: which returns were filed for which period.
"""

from __future__ import annotations

import datetime as dt
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ...kernel.base import MONEY, Base, TenantMixin, created_at, uuid_pk

Z = Decimal("0")


class EInvoice(TenantMixin, Base):
    """The e-invoice of one document: a sales invoice or debit note (``invoice_id``) or a credit
    note (``credit_note_id``). Exactly one of the two is set."""

    __tablename__ = "einvoices"
    __table_args__ = (
        UniqueConstraint("tenant_id", "invoice_id"),
        UniqueConstraint("tenant_id", "credit_note_id", name="uq_einvoices_credit_note"),
        CheckConstraint("num_nonnulls(invoice_id, credit_note_id) = 1", name="one_document"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sales_invoices.id"), index=True
    )
    credit_note_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("credit_notes.id"), index=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, index=True)  # ready|invalid|generated|cancelled
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="sandbox")
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    errors: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    irn: Mapped[str | None] = mapped_column(String(64), index=True)
    ack_no: Mapped[str | None] = mapped_column(String(20))
    ack_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    qr_data: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    prepared_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()


class InwardInvoice(TenantMixin, Base):
    """A supplier's invoice in the purchase register: the books' side of the 2B match."""

    __tablename__ = "inward_invoices"
    __table_args__ = (UniqueConstraint("tenant_id", "supplier_gstin", "number_key"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    supplier_gstin: Mapped[str] = mapped_column(String(15), nullable=False, index=True)
    supplier_name: Mapped[str] = mapped_column(String(200), nullable=False)
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    number_key: Mapped[str] = mapped_column(String(40), nullable=False)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    place_of_supply: Mapped[str] = mapped_column(String(2), nullable=False)
    taxable: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    igst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    cgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    sgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    cess: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    total: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    reverse_charge: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    itc_eligible: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    reference: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()


class Gstr2bImport(TenantMixin, Base):
    __tablename__ = "gstr2b_imports"
    id: Mapped[uuid.UUID] = uuid_pk()
    period: Mapped[str] = mapped_column(String(7), nullable=False, index=True)  # YYYY-MM
    gstin: Mapped[str] = mapped_column(String(15), nullable=False)
    generated_on: Mapped[dt.date | None] = mapped_column(Date)
    file_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    imported_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
    lines: Mapped[list[Gstr2bLine]] = relationship(cascade="all, delete-orphan", order_by="Gstr2bLine.line_no")


class Gstr2bLine(TenantMixin, Base):
    __tablename__ = "gstr2b_lines"
    id: Mapped[uuid.UUID] = uuid_pk()
    import_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("gstr2b_imports.id", ondelete="CASCADE"), index=True, nullable=False
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    supplier_gstin: Mapped[str] = mapped_column(String(15), nullable=False, index=True)
    supplier_name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    number_key: Mapped[str] = mapped_column(String(40), nullable=False)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    taxable: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    igst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    cgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    sgst: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    cess: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    total: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    reverse_charge: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    itc_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    itc_reason: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    supplier_filed_on: Mapped[dt.date | None] = mapped_column(Date)
    # matched | mismatch | probable | missing_in_books | itc_not_available | accepted | ignored
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    inward_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("inward_invoices.id"), index=True
    )
    diff: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    resolved_by: Mapped[str | None] = mapped_column(String(80))


class GstReturn(TenantMixin, Base):
    __tablename__ = "gst_returns"
    __table_args__ = (UniqueConstraint("tenant_id", "kind", "period"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    kind: Mapped[str] = mapped_column(String(10), nullable=False)  # gstr1 | gstr3b
    period: Mapped[str] = mapped_column(String(7), nullable=False)
    filed_on: Mapped[dt.date] = mapped_column(Date, nullable=False)
    arn: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    filed_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()


class EWayBill(TenantMixin, Base):
    """An e-way bill for goods moved against a sales invoice (rule 138 of the CGST Rules).

    Part A holds the consignment; Part B the vehicle. Validity runs from the moment Part B is
    first filled: one day for every 200 km of road (part of 200 km counts as a day), each day
    ending at midnight. ``vehicles`` keeps every vehicle entered, ``extensions`` every extension.
    """

    __tablename__ = "eway_bills"
    __table_args__ = (UniqueConstraint("tenant_id", "number"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(12), nullable=False)
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sales_invoices.id"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(12), nullable=False, index=True)  # part_a|active|cancelled
    mode: Mapped[str] = mapped_column(String(10), nullable=False, default="sandbox")
    value: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    distance_km: Mapped[int] = mapped_column(Integer, nullable=False)
    transport_mode: Mapped[str] = mapped_column(String(8), nullable=False)  # road|rail|air|ship
    transporter_gstin: Mapped[str | None] = mapped_column(String(15))
    transporter_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    transport_doc_no: Mapped[str | None] = mapped_column(String(30))
    transport_doc_date: Mapped[dt.date | None] = mapped_column(Date)
    vehicle_no: Mapped[str | None] = mapped_column(String(15))
    from_place: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    to_place: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    to_pincode: Mapped[str] = mapped_column(String(6), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    vehicles: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    extensions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
