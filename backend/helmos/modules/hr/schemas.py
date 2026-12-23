"""HR and payroll command inputs (also the tool schemas agents call)."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ...kernel.privacy import Secret

EMP_CODE = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,19}$"
PAN = r"^[A-Z]{5}[0-9]{4}[A-Z]$"
STATE = r"^\d{2}$"


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class _EmpRef(_In):
    employee_id: uuid.UUID | None = None
    code: str | None = Field(default=None, pattern=EMP_CODE)

    @model_validator(mode="after")
    def _ref(self):  # type: ignore[no-untyped-def]
        if (self.employee_id is None) == (self.code is None):
            raise ValueError("give exactly one of employee_id or code")
        return self


class SalaryIn(_In):
    """Monthly amounts in rupees. Basic drives PF; the total is the monthly gross."""

    basic: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    hra: Decimal = Field(default=Decimal("0"), ge=0, max_digits=16, decimal_places=2)
    special: Decimal = Field(default=Decimal("0"), ge=0, max_digits=16, decimal_places=2)
    other: Decimal = Field(default=Decimal("0"), ge=0, max_digits=16, decimal_places=2)


class CreateEmployee(_In):
    """Add a person to the payroll. ``state_code`` (GST state code where they work) sets
    professional tax. ``gender`` is optional and only used where a state's tax slabs differ."""

    code: str | None = Field(default=None, pattern=EMP_CODE)
    name: str = Field(min_length=2, max_length=120)
    email: str | None = Field(default=None, max_length=200, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    department: str = Field(default="", max_length=80)
    cost_centre: str | None = Field(default=None, max_length=20)
    designation: str = Field(default="", max_length=80)
    manager_code: str | None = Field(default=None, pattern=EMP_CODE)
    join_date: dt.date
    state_code: str | None = Field(default=None, pattern=STATE)
    gender: Literal["female", "male", "other"] | None = None
    pan: Annotated[str | None, Secret()] = Field(default=None, pattern=PAN)
    uan: Annotated[str | None, Secret()] = Field(default=None, pattern=r"^\d{12}$")
    esic_no: Annotated[str | None, Secret()] = Field(default=None, pattern=r"^\d{10,17}$")
    pf_member: bool = True
    esi_member: bool = True
    salary: SalaryIn | None = None
    notes: str = Field(default="", max_length=1000)


class UpdateEmployee(_EmpRef):
    """Change contact, role or statutory details. Pay changes go through ``hr.set_salary``."""

    name: str | None = Field(default=None, min_length=2, max_length=120)
    email: str | None = Field(default=None, max_length=200, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    department: str | None = Field(default=None, max_length=80)
    cost_centre: str | None = Field(default=None, max_length=20)  # "" clears it
    designation: str | None = Field(default=None, max_length=80)
    manager_code: str | None = Field(default=None, pattern=EMP_CODE)
    state_code: str | None = Field(default=None, pattern=STATE)
    gender: Literal["female", "male", "other"] | None = None
    pan: Annotated[str | None, Secret()] = Field(default=None, pattern=PAN)
    uan: Annotated[str | None, Secret()] = Field(default=None, pattern=r"^\d{12}$")
    esic_no: Annotated[str | None, Secret()] = Field(default=None, pattern=r"^\d{10,17}$")
    pf_member: bool | None = None
    esi_member: bool | None = None
    notes: str | None = Field(default=None, max_length=1000)


class SetSalary(_EmpRef, SalaryIn):
    """A new monthly salary from ``effective_from`` (the first of a month). Raises above the
    pack's threshold go to an approver."""

    effective_from: dt.date
    reason: str = Field(min_length=3, max_length=500)


class ExitEmployee(_EmpRef):
    """Record a leaving date. Their last payroll is prorated to it."""

    exit_date: dt.date
    reason: str = Field(min_length=3, max_length=500)


class RequestLeave(_EmpRef):
    kind: str = Field(min_length=2, max_length=20)
    from_date: dt.date
    to_date: dt.date
    half_day: bool = False
    reason: str = Field(default="", max_length=500)


class LeaveRef(_In):
    leave_id: uuid.UUID


class DecideLeave(LeaveRef):
    approve: bool
    note: str = Field(default="", max_length=500)


class CreatePayrollRun(_In):
    """Calculate a month's payroll as a draft. ``period`` is any date in the month."""

    period: dt.date
    notes: str = Field(default="", max_length=1000)


class PayrollRef(_In):
    run_id: uuid.UUID


class PayPayrollRun(PayrollRef):
    paid_on: dt.date | None = None


class CancelPayrollRun(PayrollRef):
    reason: str = Field(min_length=3, max_length=500)


class PayStatutory(_In):
    """Record a PF, ESI, professional tax or TDS payment for a month's payroll."""

    kind: Literal["pf", "esi", "pt", "tds"]
    period: dt.date
    amount: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    paid_on: dt.date | None = None
    reference: str = Field(default="", max_length=60)


class GiveAdvance(_EmpRef):
    """Pay a salary advance or loan, recovered by ``emi`` a month from payroll starting in
    ``start_period`` (any date in the month; the month it is given by default)."""

    kind: Literal["advance", "loan"] = "advance"
    amount: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    emi: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    given_on: dt.date | None = None
    start_period: dt.date | None = None
    reason: str = Field(min_length=3, max_length=500)


class CancelAdvance(_In):
    loan_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=500)


class SettleFullFinal(_EmpRef):
    """Settle a leaver: ``carried_leave_days`` is earned leave brought forward from earlier
    years as per your records; ``notice_short_days`` are notice days not served, recovered at
    the monthly gross / 30."""

    date: dt.date | None = None
    carried_leave_days: Decimal = Field(default=Decimal("0"), ge=0, le=300, max_digits=5, decimal_places=1)
    notice_short_days: int = Field(default=0, ge=0, le=180)
    notes: str = Field(default="", max_length=500)


class PayFullFinal(_In):
    settlement_id: uuid.UUID
    paid_on: dt.date | None = None
    reference: str = Field(default="", max_length=60)
