"""Project tables.

A project is client work (time and materials, or a fixed price paid by milestones) or an
internal one. Its team are employees with an hourly bill rate. People log time against it;
a project manager approves it; approved billable time, finished milestones and billable
expenses are invoiced through ordinary GST invoices. A time entry, milestone or expense is
billed while the invoice it went on is not cancelled, so cancelling an invoice frees its
work to be billed again.
"""

from __future__ import annotations

import datetime as dt
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ...kernel.base import MONEY, Base, TenantMixin, created_at, uuid_pk

Z = Decimal("0")
HOURS = Numeric(9, 2)


class Project(TenantMixin, Base):
    """active -> completed, or on_hold and back, or cancelled before anything is billed."""

    __tablename__ = "projects"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    customer_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("customers.id"), index=True)
    billing: Mapped[str] = mapped_column(String(16), nullable=False)  # time_material | fixed | internal
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="active")
    start_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    end_date: Mapped[dt.date | None] = mapped_column(Date)
    manager_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id"))
    item_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("items.id"))
    contract_value: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)  # fixed price, before GST
    budget_hours: Mapped[Decimal] = mapped_column(HOURS, nullable=False, default=Z)
    budget_cost: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    closed_on: Mapped[dt.date | None] = mapped_column(Date)
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
    members: Mapped[list[ProjectMember]] = relationship(cascade="all, delete-orphan", order_by="ProjectMember.added_on")
    milestones: Mapped[list[Milestone]] = relationship(cascade="all, delete-orphan", order_by="Milestone.line_no")


class ProjectMember(TenantMixin, Base):
    __tablename__ = "project_members"
    __table_args__ = (UniqueConstraint("project_id", "employee_id"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    employee_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id"), nullable=False)
    role: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    bill_rate: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)  # per hour, before GST
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    added_on: Mapped[dt.date] = mapped_column(Date, nullable=False)


class Milestone(TenantMixin, Base):
    """open -> done; billed once it is on an invoice that is not cancelled."""

    __tablename__ = "project_milestones"
    id: Mapped[uuid.UUID] = uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    due_date: Mapped[dt.date | None] = mapped_column(Date)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)  # billed on completion
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open")
    done_on: Mapped[dt.date | None] = mapped_column(Date)
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("sales_invoices.id"))


class TimeEntry(TenantMixin, Base):
    """submitted -> approved or rejected. Approval fixes the cost rate from the salary then."""

    __tablename__ = "time_entries"
    id: Mapped[uuid.UUID] = uuid_pk()
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), index=True, nullable=False
    )
    employee_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employees.id"), index=True, nullable=False
    )
    date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    hours: Mapped[Decimal] = mapped_column(HOURS, nullable=False)
    task: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    billable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    bill_rate: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    cost_rate: Mapped[Decimal | None] = mapped_column(MONEY)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="submitted")
    decided_by: Mapped[str | None] = mapped_column(String(80))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    written_off: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("sales_invoices.id"))
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()

    @property
    def value(self) -> Decimal:
        return (self.hours * self.bill_rate).quantize(Decimal("0.01"))


class ProjectExpense(TenantMixin, Base):
    """Money spent for a project (travel, a licence), paid from the bank and posted at once."""

    __tablename__ = "project_expenses"
    __table_args__ = (UniqueConstraint("tenant_id", "number"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("projects.id"), index=True, nullable=False
    )
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)  # before GST
    billable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    employee_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id"))
    reference: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    invoice_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("sales_invoices.id"))
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
