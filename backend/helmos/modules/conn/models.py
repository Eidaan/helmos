"""Connector tables.

A bank statement is a file a bank gave us, kept line by line. Each line is matched to the
journal line in the books that it settles (a receipt, a payment, a charge), ignored with a
reason, or left open. Matching never posts anything; it only says which book entry a bank
line is. An import run records each file brought in, by its hash, so the same file is not
taken twice.
"""

from __future__ import annotations

import datetime as dt
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ...kernel.base import MONEY, Base, TenantMixin, created_at, uuid_pk

Z = Decimal("0")


class BankStatement(TenantMixin, Base):
    __tablename__ = "bank_statements"
    id: Mapped[uuid.UUID] = uuid_pk()
    account_code: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(200), nullable=False)
    from_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    to_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    opening_balance: Mapped[Decimal | None] = mapped_column(MONEY)
    closing_balance: Mapped[Decimal | None] = mapped_column(MONEY)
    total_in: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    total_out: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    balance_breaks: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    imported_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
    lines: Mapped[list[BankLine]] = relationship(
        back_populates="statement", cascade="all, delete-orphan", order_by="BankLine.line_no"
    )


class BankLine(TenantMixin, Base):
    """open -> matched (to one journal line) or ignored; either can be undone back to open."""

    __tablename__ = "bank_lines"
    __table_args__ = (
        UniqueConstraint("tenant_id", "account_code", "fingerprint", name="uq_bank_lines_fingerprint"),
        UniqueConstraint("tenant_id", "journal_line_id", name="uq_bank_lines_journal_line"),
    )
    id: Mapped[uuid.UUID] = uuid_pk()
    statement_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bank_statements.id", ondelete="CASCADE"), index=True, nullable=False
    )
    account_code: Mapped[str] = mapped_column(String(20), nullable=False)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False)
    date: Mapped[dt.date] = mapped_column(Date, nullable=False, index=True)
    narration: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reference: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    money_in: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    money_out: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Z)
    balance: Mapped[Decimal | None] = mapped_column(MONEY)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open", index=True)
    journal_line_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("journal_lines.id"))
    matched_how: Mapped[str | None] = mapped_column(String(10))  # auto | manual
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    decided_by: Mapped[str | None] = mapped_column(String(80))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    statement: Mapped[BankStatement] = relationship(back_populates="lines")

    @property
    def amount(self) -> Decimal:
        return self.money_in or self.money_out


class ImportRun(TenantMixin, Base):
    __tablename__ = "import_runs"
    __table_args__ = (UniqueConstraint("tenant_id", "kind", "sha256"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    kind: Mapped[str] = mapped_column(String(20), nullable=False)  # bank_statement | tally
    filename: Mapped[str] = mapped_column(String(200), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    summary: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    imported_by: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = created_at()
