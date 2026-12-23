"""People and payroll tables.

An employee has a salary history (``salary_structures``, the newest row on or before a date
applies) and leave (``leave_entries``). A payroll run is one month's pay for everyone who
worked in it: one ``payroll_lines`` row per person with earnings, deductions and what the
company adds on top. Submitting a run posts it to the ledger; paying it clears the salaries
payable. Statutory payments (PF, ESI, professional tax, TDS) clear their own payables.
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
from ...kernel.crypto import Sealed

Z = Decimal("0")
DAYS = Numeric(5, 1)


class Employee(TenantMixin, Base):
    """active -> exited. ``state_code`` is where they work, which sets professional tax."""

    __tablename__ = "employees"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str | None] = mapped_column(String(200))
    department: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    cost_centre: Mapped[str | None] = mapped_column(String(20))  # where their pay is charged
    designation: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    manager_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id"))
    join_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    exit_date: Mapped[dt.date | None] = mapped_column(Date)
    exit_reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    state_code: Mapped[str] = mapped_column(String(2), nullable=False)
    gender: Mapped[str | None] = mapped_column(String(10))  # only used for professional tax slabs
    pan: Mapped[str | None] = mapped_column(Sealed)
    uan: Mapped[str | None] = mapped_column(Sealed)
    esic_no: Mapped[str | None] = mapped_column(Sealed)
    pf_member: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    esi_member: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="active")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()


class SalaryStructure(TenantMixin, Base):
    """Monthly pay from ``effective_from``. Append-only: a change is a new row."""

    __tablename__ = "salary_structures"
    __table_args__ = (UniqueConstraint("tenant_id", "employee_id", "effective_from"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    employee_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employees.id"), index=True, nullable=False
    )
    effective_from: Mapped[dt.date] = mapped_column(Date, nullable=False)
    basic: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    hra: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    special: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    other: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()

    @property
    def gross(self) -> Decimal:
        return self.basic + self.hra + self.special + self.other


class LeaveEntry(TenantMixin, Base):
    """requested -> approved | rejected; approved or requested -> cancelled."""

    __tablename__ = "leave_entries"
    id: Mapped[uuid.UUID] = uuid_pk()
    employee_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employees.id"), index=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    from_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    to_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    half_day: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    days: Mapped[Decimal] = mapped_column(DAYS, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="requested")
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    decided_by: Mapped[str | None] = mapped_column(String(80))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()


class PayrollRun(TenantMixin, Base):
    """draft -> submitted -> paid; a draft or an unpaid submitted run can be cancelled."""

    __tablename__ = "payroll_runs"
    __table_args__ = (UniqueConstraint("tenant_id", "number"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(30), nullable=False)
    period: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)  # first day of the month
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="draft")
    gross: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    deductions: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    net: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    employer_cost: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("journal_entries.id"))
    paid_journal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("journal_entries.id"))
    paid_on: Mapped[dt.date | None] = mapped_column(Date)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
    lines: Mapped[list[PayrollLine]] = relationship(cascade="all, delete-orphan", order_by="PayrollLine.line_no")

    @property
    def total_cost(self) -> Decimal:
        return self.gross + self.employer_cost


class PayrollLine(TenantMixin, Base):
    __tablename__ = "payroll_lines"
    id: Mapped[uuid.UUID] = uuid_pk()
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payroll_runs.id", ondelete="CASCADE"), index=True, nullable=False
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    employee_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id"), nullable=False)
    days_in_month: Mapped[int] = mapped_column(Integer, nullable=False)
    payable_days: Mapped[Decimal] = mapped_column(DAYS, nullable=False)
    lop_days: Mapped[Decimal] = mapped_column(DAYS, nullable=False, default=Z)
    basic: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    hra: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    special: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    other: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    gross: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    pf_wage: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    pf_employee: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    esi_employee: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    pt: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    tds: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    net: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    pf_employer_eps: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    pf_employer_epf: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    pf_admin: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)  # admin charges and EDLI
    esi_employer: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    loan_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("employee_loans.id"))
    loan_recovery: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    cost_centre: Mapped[str | None] = mapped_column(String(20))
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")

    @property
    def deductions(self) -> Decimal:
        return self.pf_employee + self.esi_employee + self.pt + self.tds + self.loan_recovery

    @property
    def employer(self) -> Decimal:
        return self.pf_employer_eps + self.pf_employer_epf + self.pf_admin + self.esi_employer


class StatutoryPayment(TenantMixin, Base):
    """A PF, ESI, professional tax or TDS payment for a month. Append-only."""

    __tablename__ = "statutory_payments"
    id: Mapped[uuid.UUID] = uuid_pk()
    kind: Mapped[str] = mapped_column(String(10), nullable=False)  # pf | esi | pt | tds
    period: Mapped[dt.date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    paid_on: Mapped[dt.date] = mapped_column(Date, nullable=False)
    reference: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    journal_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("journal_entries.id"), nullable=False
    )
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()


class EmployeeLoan(TenantMixin, Base):
    """A salary advance or loan to an employee, recovered in equal monthly instalments from
    payroll (or from the full and final settlement when they leave).

    open -> closed (fully recovered) | cancelled (given in error, nothing recovered)."""

    __tablename__ = "employee_loans"
    __table_args__ = (UniqueConstraint("tenant_id", "number"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(30), nullable=False)
    employee_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("employees.id"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(10), nullable=False)  # advance | loan
    amount: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    emi: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    given_on: Mapped[dt.date] = mapped_column(Date, nullable=False)
    start_period: Mapped[dt.date] = mapped_column(Date, nullable=False)  # first payroll month to recover in
    recovered: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open", index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("journal_entries.id"))
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()

    @property
    def balance(self) -> Decimal:
        return self.amount - self.recovered


class FullFinalSettlement(TenantMixin, Base):
    """What a leaver is paid or owes once their last payroll is posted: earned leave encashed,
    gratuity under the Payment of Gratuity Act, less notice pay short and any advance still due.

    settled (posted, owed to them) -> paid."""

    __tablename__ = "full_final_settlements"
    __table_args__ = (
        UniqueConstraint("tenant_id", "number"),
        UniqueConstraint("tenant_id", "employee_id", name="uq_full_final_settlements_employee"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(30), nullable=False)
    employee_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id"), nullable=False)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="settled")
    last_basic: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    leave_days: Mapped[Decimal] = mapped_column(DAYS, nullable=False, default=Z)
    leave_encashment: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    service_years: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    gratuity: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    notice_short_days: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    notice_recovery: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    loan_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("employee_loans.id"))
    loan_recovery: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    net: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("journal_entries.id"))
    paid_journal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("journal_entries.id"))
    paid_on: Mapped[dt.date | None] = mapped_column(Date)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
