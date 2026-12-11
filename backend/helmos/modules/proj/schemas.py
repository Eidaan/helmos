"""Project command inputs (also the tool schemas agents call)."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CODE = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,19}$"
SKU = r"^[A-Za-z0-9._/-]+$"
MONEY = {"max_digits": 16, "decimal_places": 2}
HOURS = {"max_digits": 9, "decimal_places": 2}


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ProjectRef(_In):
    project_id: uuid.UUID | None = None
    code: str | None = Field(default=None, pattern=CODE)

    @model_validator(mode="after")
    def _ref(self):  # type: ignore[no-untyped-def]
        if (self.project_id is None) == (self.code is None):
            raise ValueError("give exactly one of project_id or code")
        return self


class MemberIn(_In):
    """A team member by employee code, with their hourly bill rate on this project (before GST)."""

    employee: str = Field(pattern=CODE)
    bill_rate: Decimal = Field(default=Decimal("0"), ge=0, **MONEY)
    role: str = Field(default="", max_length=80)


class MilestoneIn(_In):
    name: str = Field(min_length=2, max_length=200)
    due_date: dt.date | None = None
    amount: Decimal = Field(default=Decimal("0"), ge=0, **MONEY)


class CreateProject(_In):
    """``time_material`` bills approved hours at each person's rate; ``fixed`` bills
    milestones as they finish, up to the contract value; ``internal`` bills nothing.
    ``customer`` is the customer code; ``item`` the SKU of the service item invoices use."""

    code: str | None = Field(default=None, pattern=CODE)
    name: str = Field(min_length=2, max_length=200)
    customer: str | None = Field(default=None, pattern=CODE)
    billing: Literal["time_material", "fixed", "internal"] = "time_material"
    start_date: dt.date
    end_date: dt.date | None = None
    manager: str | None = Field(default=None, pattern=CODE)
    item: str | None = Field(default=None, max_length=40, pattern=SKU)
    contract_value: Decimal = Field(default=Decimal("0"), ge=0, **MONEY)
    budget_hours: Decimal = Field(default=Decimal("0"), ge=0, **HOURS)
    budget_cost: Decimal = Field(default=Decimal("0"), ge=0, **MONEY)
    members: list[MemberIn] = Field(default_factory=list, max_length=100)
    milestones: list[MilestoneIn] = Field(default_factory=list, max_length=100)
    notes: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def _shape(self) -> CreateProject:
        if self.billing == "internal":
            if self.customer or self.contract_value:
                raise ValueError("an internal project has no customer or contract value")
        elif not self.customer:
            raise ValueError("a billable project needs a customer")
        if self.billing == "fixed" and self.contract_value <= 0:
            raise ValueError("a fixed-price project needs its contract value")
        if self.end_date and self.end_date < self.start_date:
            raise ValueError("the end date is before the start date")
        return self


class UpdateProject(ProjectRef):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    end_date: dt.date | None = None
    manager: str | None = Field(default=None, pattern=CODE)
    item: str | None = Field(default=None, max_length=40, pattern=SKU)
    notes: str | None = Field(default=None, max_length=2000)


class SetStatus(ProjectRef):
    status: Literal["active", "on_hold", "completed", "cancelled"]
    reason: str = Field(default="", max_length=500)


class SetBudget(ProjectRef):
    budget_hours: Decimal | None = Field(default=None, ge=0, **HOURS)
    budget_cost: Decimal | None = Field(default=None, ge=0, **MONEY)
    contract_value: Decimal | None = Field(default=None, ge=0, **MONEY)
    reason: str = Field(min_length=3, max_length=500)


class AddMember(ProjectRef, MemberIn):
    pass


class RemoveMember(ProjectRef):
    employee: str = Field(pattern=CODE)


class AddMilestone(ProjectRef, MilestoneIn):
    pass


class CompleteMilestone(_In):
    milestone_id: uuid.UUID
    done_on: dt.date | None = None


class LogTime(ProjectRef):
    """Log hours on a day. ``employee`` defaults to the person logging; logging for someone
    else needs the right to approve time."""

    employee: str | None = Field(default=None, pattern=CODE)
    date: dt.date
    hours: Decimal = Field(gt=0, le=24, **HOURS)
    task: str = Field(default="", max_length=200)
    billable: bool | None = None


class DecideTime(_In):
    entry_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)
    approve: bool
    note: str = Field(default="", max_length=500)


class WriteOffTime(_In):
    entry_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)
    reason: str = Field(min_length=3, max_length=500)


class RecordExpense(ProjectRef):
    date: dt.date | None = None
    description: str = Field(min_length=2, max_length=300)
    amount: Decimal = Field(gt=0, **MONEY)
    billable: bool = True
    employee: str | None = Field(default=None, pattern=CODE)
    paid_from: Literal["bank", "cash"] = "bank"
    reference: str = Field(default="", max_length=80)


class CreateProjectInvoice(ProjectRef):
    """Draft a GST invoice for what is ready to bill: approved hours (to ``upto``), finished
    milestones and billable expenses. Nothing is sent or posted until the invoice is submitted."""

    upto: dt.date | None = None
    date: dt.date | None = None
    time: bool = True
    milestones: bool = True
    expenses: bool = True
