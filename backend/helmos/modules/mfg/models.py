"""Manufacturing tables.

A bill of materials (``boms``) says what goes into ``output_qty`` of an item, plus a
conversion cost (labour and overheads) for that batch. A work order makes a quantity of
an item from one BOM: its materials are issued from stock into work in progress, and the
finished goods are received at what went in plus the conversion cost. Every issue, return
and receipt is a row in ``production_logs`` with the stock and journal it caused.
"""

from __future__ import annotations

import datetime as dt
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ...kernel.base import MONEY, QTY, Base, TenantMixin, created_at, uuid_pk

Z = Decimal("0")
PCT = Numeric(6, 2)


class Bom(TenantMixin, Base):
    __tablename__ = "boms"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("items.id"), index=True, nullable=False)
    output_qty: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    conversion_cost: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)  # for output_qty
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
    lines: Mapped[list[BomLine]] = relationship(cascade="all, delete-orphan", order_by="BomLine.line_no")


class BomLine(TenantMixin, Base):
    __tablename__ = "bom_lines"
    id: Mapped[uuid.UUID] = uuid_pk()
    bom_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("boms.id", ondelete="CASCADE"), index=True, nullable=False
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("items.id"), nullable=False)
    qty: Mapped[Decimal] = mapped_column(QTY, nullable=False)  # per output_qty of the BOM
    scrap_pct: Mapped[Decimal] = mapped_column(PCT, nullable=False, default=Z)


class WorkOrder(TenantMixin, Base):
    """draft -> released -> in_progress -> completed -> closed; or cancelled before anything moves."""

    __tablename__ = "work_orders"
    __table_args__ = (UniqueConstraint("tenant_id", "number"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    bom_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("boms.id"), nullable=False)
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("items.id"), index=True, nullable=False)
    qty: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    qty_done: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Z)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft", index=True)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    due_date: Mapped[dt.date | None] = mapped_column(Date, index=True)
    materials_warehouse_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("warehouses.id"), nullable=False
    )
    finished_warehouse_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("warehouses.id"), nullable=False
    )
    sales_order_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("sales_orders.id"))
    # Money: what has gone into work in progress, what has come out as finished goods, and what is left.
    material_cost: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)  # issued less returned
    material_absorbed: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)  # moved to finished goods
    conversion_absorbed: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    variance: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)  # written off on close
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    materials: Mapped[list[WorkOrderMaterial]] = relationship(
        cascade="all, delete-orphan", order_by="WorkOrderMaterial.line_no"
    )

    @property
    def wip(self) -> Decimal:
        """Material cost still sitting in work in progress for this order."""
        return self.material_cost - self.material_absorbed - self.variance


class WorkOrderMaterial(TenantMixin, Base):
    __tablename__ = "work_order_materials"
    id: Mapped[uuid.UUID] = uuid_pk()
    work_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("work_orders.id", ondelete="CASCADE"), index=True, nullable=False
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("items.id"), nullable=False)
    required_qty: Mapped[Decimal] = mapped_column(QTY, nullable=False)
    issued_qty: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Z)  # net of returns
    issued_value: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)  # net of returns


class ProductionLog(TenantMixin, Base):
    """One issue, return or finished-goods receipt against a work order."""

    __tablename__ = "production_logs"
    id: Mapped[uuid.UUID] = uuid_pk()
    work_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("work_orders.id"), index=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # issue | return | finish | close
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("items.id"))
    qty: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Z)
    value: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    batch_no: Mapped[str | None] = mapped_column(String(40))
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
