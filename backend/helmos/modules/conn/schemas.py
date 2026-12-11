"""Connector command inputs (also the tool schemas agents call)."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

CODE = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,19}$"


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ImportBankStatement(_In):
    """A bank statement as CSV text. Lines already imported for the account are skipped, so a
    statement that overlaps the last one only adds what is new."""

    account: str | None = Field(default=None, pattern=CODE, description="bank account code; the main bank by default")
    filename: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=10, max_length=5_000_000)
    date_order: Literal["dmy", "mdy"] = Field(default="dmy", description="how 03/04/2026 reads: dmy is 3 April")


class StatementRef(_In):
    statement_id: uuid.UUID


class MatchBankLine(_In):
    line_id: uuid.UUID
    journal_line_id: uuid.UUID
    note: str = Field(default="", max_length=300)


class UnmatchBankLine(_In):
    line_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=300)


class IgnoreBankLine(_In):
    line_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=300)


class TallyImport(_In):
    """A Tally masters export (XML). Customers and stock items that already exist (by GSTIN,
    name or SKU) are left alone. Opening stock becomes a draft opening receipt for someone to
    submit; opening balances become a journal that goes through the usual approval rules."""

    filename: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=20, max_length=20_000_000)
    customers: bool = True
    items: bool = True
    opening_stock: bool = False
    opening_balances: bool = False
    opening_date: dt.date | None = Field(default=None, description="the day before the first transaction here")
    warehouse: str | None = Field(default=None, pattern=CODE)
    accounts: dict[str, str] = Field(
        default_factory=dict, description="Tally ledger name to account code, for ledgers with an opening balance"
    )
