"""Manufacturing tables.

A bill of materials (``boms``) says what goes into ``output_qty`` of an item, plus either a
flat conversion cost (labour and overheads) for that batch or a routing: the operations,
each at a work centre with its setup and run time, whose hours are costed at the centre's
rates. A work order makes a quantity of
an item from one BOM: its materials are issued from stock into work in progress, and the
finished goods are received at what went in plus the conversion cost. On a routed order
each operation is confirmed (good and scrapped quantity, hours), and the hours go into work
in progress. Every issue, return, confirmation and receipt is a row in ``production_logs``
with the stock and journal it caused.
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
    operations: Mapped[list[BomOperation]] = relationship(cascade="all, delete-orphan", order_by="BomOperation.seq")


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


class WorkCentre(TenantMixin, Base):
    """A machine, line or desk. Its hours cost ``labour_rate + overhead_rate`` an hour."""

    __tablename__ = "work_centres"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    cost_centre: Mapped[str | None] = mapped_column(String(20))
    hours_per_day: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("8"))
    days_per_week: Mapped[int] = mapped_column(Integer, nullable=False, default=6)
    labour_rate: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    overhead_rate: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = created_at()

    @property
    def rate(self) -> Decimal:
        return self.labour_rate + self.overhead_rate

    @property
    def weekly_hours(self) -> Decimal:
        return self.hours_per_day * self.days_per_week


class BomOperation(TenantMixin, Base):
    """One step of a BOM's routing. ``run_minutes`` is for one unit of output."""

    __tablename__ = "bom_operations"
    id: Mapped[uuid.UUID] = uuid_pk()
    bom_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("boms.id", ondelete="CASCADE"), index=True, nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)  # 10, 20, 30 ...
    work_centre_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("work_centres.id"), nullable=False)
    description: Mapped[str] = mapped_column(String(200), nullable=False)
    setup_minutes: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, default=Z)
    run_minutes: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False, default=Z)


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
    # A routed order charges its confirmed hours into work in progress (conversion_cost);
    # conversion_absorbed is then the part of that moved to finished goods. Without a routing
    # the BOM's flat conversion is credited straight to conversion costs absorbed.
    routed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    conversion_cost: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    scrap_qty: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Z)
    # What the order was expected to cost when it was raised, for the cost comparison.
    planned_material: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    planned_conversion: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    materials: Mapped[list[WorkOrderMaterial]] = relationship(
        cascade="all, delete-orphan", order_by="WorkOrderMaterial.line_no"
    )

    operations: Mapped[list[WorkOrderOperation]] = relationship(
        cascade="all, delete-orphan", order_by="WorkOrderOperation.seq"
    )

    @property
    def wip(self) -> Decimal:
        """Cost still sitting in work in progress for this order."""
        held = self.material_cost - self.material_absorbed
        if self.routed:
            held += self.conversion_cost - self.conversion_absorbed
        return held - self.variance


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
    planned_rate: Mapped[Decimal] = mapped_column(Numeric(18, 4), nullable=False, default=Z)  # unit cost when raised


class WorkOrderOperation(TenantMixin, Base):
    """An operation of a routed work order: the plan copied from the BOM, and what was confirmed."""

    __tablename__ = "work_order_operations"
    id: Mapped[uuid.UUID] = uuid_pk()
    work_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("work_orders.id", ondelete="CASCADE"), index=True, nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    work_centre_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("work_centres.id"), index=True, nullable=False
    )
    description: Mapped[str] = mapped_column(String(200), nullable=False)
    setup_hours: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False, default=Z)  # planned
    run_hours: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False, default=Z)  # planned, whole qty
    labour_rate: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)  # at release
    overhead_rate: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pending")  # pending|started|done
    qty_good: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Z)
    qty_scrap: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Z)
    actual_setup_hours: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False, default=Z)
    actual_run_hours: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False, default=Z)
    cost: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)  # confirmed hours at the rates

    @property
    def rate(self) -> Decimal:
        return self.labour_rate + self.overhead_rate

    @property
    def planned_hours(self) -> Decimal:
        return self.setup_hours + self.run_hours


class OperationConfirmation(TenantMixin, Base):
    """Work reported on an operation. A cancellation is a second row with the amounts negated."""

    __tablename__ = "operation_confirmations"
    id: Mapped[uuid.UUID] = uuid_pk()
    work_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("work_orders.id"), index=True, nullable=False
    )
    operation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("work_order_operations.id"), index=True, nullable=False
    )
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    qty_good: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Z)
    qty_scrap: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Z)
    scrap_reason: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    setup_hours: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False, default=Z)
    run_hours: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False, default=Z)
    labour_cost: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    overhead_cost: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    final: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    operator: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    cancels_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("operation_confirmations.id"))
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()


class ProductionLog(TenantMixin, Base):
    """One issue, return or finished-goods receipt against a work order."""

    __tablename__ = "production_logs"
    id: Mapped[uuid.UUID] = uuid_pk()
    work_order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("work_orders.id"), index=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # issue | return | confirm | finish | close
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("items.id"))
    qty: Mapped[Decimal] = mapped_column(QTY, nullable=False, default=Z)
    value: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    batch_no: Mapped[str | None] = mapped_column(String(40))
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
