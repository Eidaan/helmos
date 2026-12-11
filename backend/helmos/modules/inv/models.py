"""Inventory tables.

``stock_moves`` is the stock ledger: append-only, one row per item, warehouse and batch
movement, with the cost it moved at. ``stock_bins`` and ``stock_lots`` are working
balances kept in step with it inside the same transaction: a bin is the quantity and value
of one item in one warehouse, a lot is what is left of one receipt (its batch and cost).
"""

from __future__ import annotations

import datetime as dt
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Identity,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ...kernel.base import MONEY, QTY, Base, TenantMixin, created_at, uuid_pk

COST = Numeric(18, 4)  # unit cost keeps four places so averages do not drift
Z = Decimal("0")


class Warehouse(TenantMixin, Base):
    __tablename__ = "warehouses"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    address: Mapped[str] = mapped_column(Text, nullable=False, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = created_at()


class Batch(TenantMixin, Base):
    __tablename__ = "batches"
    __table_args__ = (UniqueConstraint("tenant_id", "item_id", "number"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("items.id"), index=True, nullable=False)
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    mfg_date: Mapped[dt.date | None] = mapped_column(Date)
    expiry_date: Mapped[dt.date | None] = mapped_column(Date, index=True)
    created_at: Mapped[datetime] = created_at()


class StockEntry(TenantMixin, Base):
    """A receipt, a transfer between warehouses, or an adjustment after a count."""

    __tablename__ = "stock_entries"
    __table_args__ = (UniqueConstraint("tenant_id", "number"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, index=True)  # receipt | transfer | adjustment
    purpose: Mapped[str | None] = mapped_column(String(20))  # receipts: purchase | opening
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)
    from_warehouse_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("warehouses.id"))
    to_warehouse_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("warehouses.id"))
    supplier: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    reference: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    value: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
    lines: Mapped[list[StockEntryLine]] = relationship(cascade="all, delete-orphan", order_by="StockEntryLine.line_no")


class StockEntryLine(TenantMixin, Base):
    __tablename__ = "stock_entry_lines"
    id: Mapped[uuid.UUID] = uuid_pk()
    entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("stock_entries.id", ondelete="CASCADE"), index=True, nullable=False
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("items.id"), nullable=False)
    qty: Mapped[Decimal | None] = mapped_column(QTY)  # signed for adjustments
    counted_qty: Mapped[Decimal | None] = mapped_column(QTY)  # adjustments from a count
    rate: Mapped[Decimal | None] = mapped_column(COST)
    batch_no: Mapped[str | None] = mapped_column(String(40))
    mfg_date: Mapped[dt.date | None] = mapped_column(Date)
    expiry_date: Mapped[dt.date | None] = mapped_column(Date)
    value: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)  # filled on submit


class StockMove(TenantMixin, Base):
    __tablename__ = "stock_moves"
    id: Mapped[uuid.UUID] = uuid_pk()
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True), nullable=False, unique=True)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("items.id"), index=True, nullable=False)
    warehouse_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("warehouses.id"), index=True, nullable=False
    )
    batch_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("batches.id"))
    qty: Mapped[Decimal] = mapped_column(QTY, nullable=False)  # + in, - out
    rate: Mapped[Decimal] = mapped_column(COST, nullable=False)
    value: Mapped[Decimal] = mapped_column(MONEY, nullable=False)  # signed like qty
    balance_qty: Mapped[Decimal] = mapped_column(QTY, nullable=False)  # item in this warehouse, after the move
    balance_value: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    source_type: Mapped[str] = mapped_column(String(30), nullable=False)  # stock_entry | delivery
    source_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True, nullable=False)
    source_line_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    reverses_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("stock_moves.id"))
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()


class StockBin(TenantMixin, Base):
    __tablename__ = "stock_bins"
    __table_args__ = (
        UniqueConstraint("tenant_id", "item_id", "warehouse_id"),
        CheckConstraint("qty >= 0", name="qty_not_negative"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("items.id"), index=True, nullable=False)
    warehouse_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("warehouses.id"), nullable=False)
    qty: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Z)
    value: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    last_date: Mapped[dt.date | None] = mapped_column(Date)
    last_seq: Mapped[int | None] = mapped_column(BigInteger)


class StockLot(TenantMixin, Base):
    __tablename__ = "stock_lots"
    __table_args__ = (CheckConstraint("qty_left >= 0 AND qty_left <= qty_in", name="qty_left_in_range"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("items.id"), index=True, nullable=False)
    warehouse_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("warehouses.id"), nullable=False)
    batch_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("batches.id"))
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    rate: Mapped[Decimal] = mapped_column(COST, nullable=False)
    qty_in: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    qty_left: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    move_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("stock_moves.id"), nullable=False)
