"""GST command inputs (also the tool schemas agents call)."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..o2c.gst import STATE_CODES, valid_gstin

PERIOD = r"^20\d{2}-(0[1-9]|1[0-2])$"
Money = Field(default=Decimal("0"), ge=0, max_digits=16, decimal_places=2)


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class InvoiceRef(_In):
    invoice_id: uuid.UUID


class CancelEInvoice(InvoiceRef):
    # The four reasons the IRP accepts for cancelling an IRN.
    reason: Literal["duplicate", "data_entry_mistake", "order_cancelled", "other"]
    remark: str = Field(min_length=3, max_length=100)


class RecordInwardInvoice(_In):
    """A supplier's tax invoice for the purchase register."""

    supplier_gstin: str = Field(min_length=15, max_length=15)
    supplier_name: str = Field(min_length=2, max_length=200)
    number: str = Field(min_length=1, max_length=40)
    date: dt.date
    place_of_supply: str | None = Field(default=None, min_length=2, max_length=2)
    taxable: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    igst: Decimal = Money
    cgst: Decimal = Money
    sgst: Decimal = Money
    cess: Decimal = Money
    reverse_charge: bool = False
    itc_eligible: bool = True
    reference: str = Field(default="", max_length=80)
    journal_entry: str | None = Field(default=None, max_length=40)
    notes: str = Field(default="", max_length=1000)

    @field_validator("supplier_gstin")
    @classmethod
    def _gstin(cls, v: str) -> str:
        v = v.upper()
        if not valid_gstin(v):
            raise ValueError("not a valid GSTIN (the check character does not match)")
        return v

    @model_validator(mode="after")
    def _tax(self) -> RecordInwardInvoice:
        if self.place_of_supply and self.place_of_supply not in STATE_CODES:
            raise ValueError(f"{self.place_of_supply} is not a state code")
        if self.igst > 0 and (self.cgst > 0 or self.sgst > 0):
            raise ValueError("an invoice carries either IGST or CGST and SGST, not both")
        if abs(self.cgst - self.sgst) > Decimal("0.01"):
            raise ValueError("CGST and SGST should be equal")
        return self


class ImportGstr2b(_In):
    """A GSTR-2B statement as downloaded from the GST portal (JSON)."""

    data: dict[str, Any]
    file_name: str = Field(default="", max_length=200)


class Resolve2bLine(_In):
    line_id: uuid.UUID
    action: Literal["link", "accept_difference", "ignore"]
    inward_id: uuid.UUID | None = None
    note: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def _note(self) -> Resolve2bLine:
        if self.action in ("accept_difference", "ignore") and len(self.note) < 3:
            raise ValueError("say why in the note")
        return self


class MarkReturnFiled(_In):
    kind: Literal["gstr1", "gstr3b"]
    period: str = Field(pattern=PERIOD)
    filed_on: dt.date
    arn: str = Field(default="", max_length=20, pattern=r"^[A-Z0-9]*$")
