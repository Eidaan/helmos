"""Finance documents beyond the journal itself: recurring journals, the fixed asset register and budgets."""

from __future__ import annotations

import datetime as dt
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ...kernel.base import MONEY, Base, TenantMixin, created_at, uuid_pk

Z = Decimal("0")


class RecurringJournal(TenantMixin, Base):
    """A journal posted on a schedule, such as monthly rent or an insurance premium spread over
    the year. Each occurrence is an ordinary manual journal that points back here; the lines are
    checked when the template is saved, and again when each occurrence posts. With
    ``auto_reverse`` each occurrence is an accrual that reverses on the first day of the next
    month, so the actual bill can be booked in full when it comes."""

    __tablename__ = "recurring_journals"
    __table_args__ = (UniqueConstraint("tenant_id", "name"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    memo: Mapped[str] = mapped_column(Text, nullable=False)
    lines: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)  # account, debit, credit, note
    total: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    frequency: Mapped[str] = mapped_column(String(12), nullable=False)  # monthly|quarterly|yearly
    day: Mapped[int] = mapped_column(Integer, nullable=False)  # 1..28, or 31 for the last day of the month
    start_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    end_date: Mapped[dt.date | None] = mapped_column(Date)
    next_date: Mapped[dt.date | None] = mapped_column(Date, index=True)  # None once it has ended
    auto_reverse: Mapped[bool] = mapped_column(nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="active", index=True)  # active|paused|ended
    posted_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_posted_on: Mapped[dt.date | None] = mapped_column(Date)
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()


class FixedAsset(TenantMixin, Base):
    """One item in the fixed asset register.

    A draft holds the master data. Capitalising posts the cost to the class's asset account
    (from the clearing account a supplier bill posted to, or from the bank); from then on the
    monthly depreciation run writes it down to its residual value. Disposal takes depreciation
    up to the day, removes cost and accumulated depreciation and books the gain or loss."""

    __tablename__ = "fixed_assets"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number"),
        CheckConstraint("cost >= 0 AND residual >= 0 AND residual <= cost", name="cost_residual"),
        CheckConstraint("accumulated >= 0 AND accumulated <= cost", name="accumulated_within_cost"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    class_code: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(12), nullable=False, default="draft", index=True
    )  # draft|active|disposed
    location: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    serial_no: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    custodian: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    cost_centre: Mapped[str | None] = mapped_column(String(20))  # where its depreciation is charged
    supplier: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    bill_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)  # the supplier bill, if any
    cost: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    residual: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    method: Mapped[str] = mapped_column(String(4), nullable=False)  # slm|wdv
    life_months: Mapped[int] = mapped_column(Integer, nullable=False)
    wdv_rate: Mapped[Decimal] = mapped_column(Numeric(7, 3), nullable=False, default=Z)
    put_to_use: Mapped[dt.date] = mapped_column(Date, nullable=False)
    capitalised_on: Mapped[dt.date | None] = mapped_column(Date)
    credit_account: Mapped[str | None] = mapped_column(String(20))
    capitalise_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("journal_entries.id"))
    accumulated: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    depreciated_to: Mapped[dt.date | None] = mapped_column(Date)
    disposal_number: Mapped[str | None] = mapped_column(String(40))
    disposed_on: Mapped[dt.date | None] = mapped_column(Date)
    disposal_kind: Mapped[str | None] = mapped_column(String(12))  # sale|scrap|lost
    disposal_proceeds: Mapped[Decimal | None] = mapped_column(MONEY)
    disposal_gain: Mapped[Decimal | None] = mapped_column(MONEY)  # negative for a loss
    disposal_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    disposal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("journal_entries.id"))
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()


class DepreciationRun(TenantMixin, Base):
    """One month's depreciation for every asset in use, posted as a single journal."""

    __tablename__ = "depreciation_runs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number", name="uq_depreciation_runs_number"),
        UniqueConstraint("tenant_id", "period_end", name="uq_depreciation_runs_period_end"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    period_end: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    total: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    assets: Mapped[int] = mapped_column(Integer, nullable=False)
    entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("journal_entries.id"))
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
    lines: Mapped[list[DepreciationLine]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="DepreciationLine.line_no"
    )


class DepreciationLine(TenantMixin, Base):
    __tablename__ = "depreciation_lines"
    id: Mapped[uuid.UUID] = uuid_pk()
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("depreciation_runs.id", ondelete="CASCADE"), index=True
    )
    asset_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("fixed_assets.id"), index=True, nullable=False
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    from_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    to_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    opening: Mapped[Decimal] = mapped_column(MONEY, nullable=False)  # book value before
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    source: Mapped[str] = mapped_column(String(12), nullable=False, default="run")  # run|disposal
    run: Mapped[DepreciationRun | None] = relationship(back_populates="lines")


class Budget(TenantMixin, Base):
    """A yearly budget: amounts per account (and optionally per cost centre) for each month of one
    financial year. A draft can be changed; approving it, by someone other than its preparer,
    makes it the budget that actuals are read against. Changing an approved budget saves a new
    version as a draft, and the approved one stays in force until the new one is approved."""

    __tablename__ = "budgets"
    __table_args__ = (UniqueConstraint("tenant_id", "fy_start", "version", name="uq_budgets_fy_version"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    fy_start: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(
        String(12), nullable=False, default="draft", index=True
    )  # draft|approved|superseded
    total: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    prepared_by: Mapped[str] = mapped_column(String(80), nullable=False)
    approved_by: Mapped[str | None] = mapped_column(String(80))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at()
    lines: Mapped[list[BudgetLine]] = relationship(
        back_populates="budget", cascade="all, delete-orphan", order_by="BudgetLine.line_no"
    )


class BudgetLine(TenantMixin, Base):
    """One account's budget for the year, for one cost centre or (when blank) for the whole company.
    ``months`` holds twelve amounts, the first for the financial year's first month."""

    __tablename__ = "budget_lines"
    id: Mapped[uuid.UUID] = uuid_pk()
    budget_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("budgets.id", ondelete="CASCADE"), index=True, nullable=False
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    account_code: Mapped[str] = mapped_column(String(20), nullable=False)
    cost_centre: Mapped[str | None] = mapped_column(String(20))
    months: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    total: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    budget: Mapped[Budget] = relationship(back_populates="lines")
