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
    reverse_on: dt.date | None = Field(
        default=None, description="for an accrual: reverse the entry automatically on this date, usually the 1st"
    )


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


# ------------------------------------------------------------------ recurring journals


class CreateRecurringJournal(_In):
    name: str = Field(min_length=3, max_length=120, description="a short name, such as Office rent")
    memo: str = Field(min_length=3, max_length=400, description="journal memo; the period is added to it")
    lines: list[JournalLineIn] = Field(min_length=2, max_length=50, description="debits must equal credits")
    frequency: str = Field(default="monthly", pattern="^(monthly|quarterly|yearly)$")
    day: int = Field(default=1, description="day of the month to post on, 1 to 28, or 31 for the last day")
    start_date: dt.date = Field(description="the first posting is on or after this date")
    end_date: dt.date | None = Field(default=None, description="no posting after this date; leave empty to run on")
    auto_reverse: bool = Field(
        default=False, description="an accrual: each posting reverses on the first day of the next month"
    )

    @model_validator(mode="after")
    def _check(self) -> CreateRecurringJournal:
        if not (1 <= self.day <= 28 or self.day == 31):
            raise ValueError("day must be 1 to 28, or 31 for the last day of the month")
        if self.end_date is not None and self.end_date < self.start_date:
            raise ValueError("the end date is before the start date")
        dr = sum((ln.debit for ln in self.lines), Decimal("0"))
        cr = sum((ln.credit for ln in self.lines), Decimal("0"))
        if dr != cr:
            raise ValueError(f"the lines do not balance: debits {dr} vs credits {cr}")
        return self


class UpdateRecurringJournal(_In):
    id: uuid.UUID
    action: str = Field(pattern="^(pause|resume|end)$")
    reason: str = Field(default="", max_length=300)


class PostDueJournals(_In):
    through: dt.date | None = Field(default=None, description="post everything due up to this date; defaults to today")


# ------------------------------------------------------------------ fixed assets


class CreateAsset(_In):
    name: str = Field(min_length=2, max_length=200)
    class_code: str = Field(pattern=CODE, description="asset class from the company's asset settings")
    cost: Decimal = Field(gt=0, max_digits=16, decimal_places=2, description="cost before GST that is claimed back")
    put_to_use: dt.date = Field(description="date the asset was first used; depreciation runs from this day")
    residual: Decimal | None = Field(
        default=None, ge=0, max_digits=16, decimal_places=2, description="defaults to the class's residual share"
    )
    life_months: int | None = Field(default=None, ge=1, le=1200, description="defaults to the class's useful life")
    method: str | None = Field(default=None, pattern="^(slm|wdv)$", description="defaults to the class's method")
    wdv_rate: Decimal | None = Field(default=None, gt=0, le=100, max_digits=7, decimal_places=3)
    location: str = Field(default="", max_length=120)
    serial_no: str = Field(default="", max_length=80)
    custodian: str = Field(default="", max_length=120)
    supplier: str = Field(default="", max_length=200)
    bill_id: uuid.UUID | None = Field(default=None, description="the supplier bill it was bought on")
    notes: str = Field(default="", max_length=1000)

    @model_validator(mode="after")
    def _check(self) -> CreateAsset:
        if self.residual is not None and self.residual > self.cost:
            raise ValueError("the residual value cannot be more than the cost")
        return self


class CapitaliseAsset(_In):
    asset_id: uuid.UUID
    date: dt.date | None = Field(default=None, description="posting date; defaults to today")
    credit_account: str | None = Field(
        default=None, pattern=CODE, description="where the cost comes from; defaults to the asset clearing account"
    )


class RunDepreciation(_In):
    period_end: dt.date = Field(description="the last day of the month to depreciate up to")


class DisposeAsset(_In):
    asset_id: uuid.UUID
    date: dt.date | None = Field(default=None, description="defaults to today")
    kind: str = Field(default="sale", pattern="^(sale|scrap|lost)$")
    proceeds: Decimal = Field(default=Decimal("0"), ge=0, max_digits=16, decimal_places=2, description="before GST")
    proceeds_account: str | None = Field(default=None, pattern=CODE, description="defaults to the bank account")
    reason: str = Field(min_length=3, max_length=500)

    @model_validator(mode="after")
    def _check(self) -> DisposeAsset:
        if self.kind != "sale" and self.proceeds:
            raise ValueError("only a sale brings in money; record scrap value as a sale")
        return self
