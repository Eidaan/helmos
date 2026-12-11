"""Command inputs for Finance and GL. They double as the JSON schemas agents call tools with."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CODE = r"^[0-9A-Za-z][0-9A-Za-z._-]{0,19}$"


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CreateAccount(_In):
    code: str = Field(pattern=CODE)
    name: str = Field(min_length=2, max_length=200)
    parent: str | None = Field(default=None, pattern=CODE, description="code of the group account it sits under")
    type: str | None = Field(
        default=None,
        pattern="^(asset|liability|equity|income|expense)$",
        description="needed only for a top-level account; otherwise taken from the parent",
    )


class UpdateAccount(_In):
    code: str = Field(pattern=CODE)
    name: str | None = Field(default=None, min_length=2, max_length=200)
    is_active: bool | None = None

    @model_validator(mode="after")
    def _something(self) -> UpdateAccount:
        if self.name is None and self.is_active is None:
            raise ValueError("give a new name or a new status")
        return self


class JournalLineIn(_In):
    account: str = Field(pattern=CODE)
    debit: Decimal = Field(default=Decimal("0"), ge=0, max_digits=16, decimal_places=2)
    credit: Decimal = Field(default=Decimal("0"), ge=0, max_digits=16, decimal_places=2)
    note: str = Field(default="", max_length=200)

    @model_validator(mode="after")
    def _one_side(self) -> JournalLineIn:
        if (self.debit == 0) == (self.credit == 0):
            raise ValueError("each line is either a debit or a credit, not both or neither")
        return self


class PostJournal(_In):
    date: dt.date | None = Field(default=None, description="defaults to today")
    memo: str = Field(min_length=3, max_length=500)
    reference: str = Field(default="", max_length=80)
    lines: list[JournalLineIn] = Field(min_length=2, max_length=100, description="debits must equal credits")


class ReverseJournal(_In):
    entry_id: uuid.UUID
    date: dt.date | None = Field(default=None, description="defaults to today")
    reason: str = Field(min_length=3, max_length=300)


class LockPeriod(_In):
    through: dt.date = Field(description="last day of the closed books, usually a month end")
    reason: str = Field(default="", max_length=300)


class SettleGst(_In):
    period_end: dt.date = Field(description="last day of the return period, usually a month end")
    date: dt.date | None = Field(default=None, description="payment date, defaults to today")
    bank_account: str | None = Field(default=None, pattern=CODE, description="defaults to the mapped bank account")
    reference: str = Field(default="", max_length=80, description="challan or CPIN number")
