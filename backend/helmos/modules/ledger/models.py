from __future__ import annotations

import datetime as dt
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Integer, String, Text, UniqueConstraint, true
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ...kernel.base import MONEY, Base, TenantMixin, created_at, uuid_pk


class Account(TenantMixin, Base):
    __tablename__ = "accounts"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    type: Mapped[str] = mapped_column(String(16), nullable=False)
    parent_code: Mapped[str | None] = mapped_column(String(20))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())


class JournalEntry(TenantMixin, Base):
    __tablename__ = "journal_entries"
    __table_args__ = (UniqueConstraint("tenant_id", "number"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    number: Mapped[str] = mapped_column(String(40), nullable=False)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    memo: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source_type: Mapped[str | None] = mapped_column(String(40))
    source_id: Mapped[str | None] = mapped_column(String(63), index=True)
    reverses_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("journal_entries.id"))
    # An accrual: the entry is reversed automatically on this date by gl.post_due_journals.
    auto_reverse_on: Mapped[dt.date | None] = mapped_column(Date, index=True)
    created_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
    lines: Mapped[list[JournalLine]] = relationship(
        back_populates="entry", cascade="all, delete-orphan", order_by="JournalLine.line_no"
    )


class JournalLine(TenantMixin, Base):
    __tablename__ = "journal_lines"
    __table_args__ = (
        CheckConstraint("debit >= 0 AND credit >= 0", name="non_negative"),
        CheckConstraint("(debit = 0) <> (credit = 0)", name="one_side"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("journal_entries.id", ondelete="CASCADE"), index=True, nullable=False
    )
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    account_code: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    debit: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    credit: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    party_type: Mapped[str | None] = mapped_column(String(20))
    party_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), index=True)
    note: Mapped[str] = mapped_column(String(200), nullable=False, default="", server_default="")
    # Controlling: which cost or profit centre an income or expense line belongs to.
    cost_centre: Mapped[str | None] = mapped_column(String(20), index=True)
    entry: Mapped[JournalEntry] = relationship(back_populates="lines")


class CostCentre(TenantMixin, Base):
    """A cost centre (a department that spends, such as the warehouse) or a profit centre (a line of
    business that earns and spends). Income and expense lines may carry one, so the books can be read
    by department as well as by account. Centres are switched off, never deleted, once used."""

    __tablename__ = "cost_centres"
    __table_args__ = (UniqueConstraint("tenant_id", "code"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False, default="cost")  # cost|profit
    parent_code: Mapped[str | None] = mapped_column(String(20))
    manager: Mapped[str] = mapped_column(String(120), nullable=False, default="", server_default="")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    created_at: Mapped[datetime] = created_at()


class PeriodLock(TenantMixin, Base):
    """Books are closed up to ``locked_through``. The newest row wins; rows are never edited,
    so the history of closes and reopens stays visible."""

    __tablename__ = "gl_period_locks"
    id: Mapped[uuid.UUID] = uuid_pk()
    locked_through: Mapped[dt.date] = mapped_column(Date, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    set_by: Mapped[str] = mapped_column(String(80), nullable=False)
    at: Mapped[datetime] = created_at()
