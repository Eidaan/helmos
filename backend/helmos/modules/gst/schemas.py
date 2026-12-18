"""GST command inputs (also the tool schemas agents call)."""

from __future__ import annotations

import datetime as dt
import re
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


class CreditNoteRef(_In):
    credit_note_id: uuid.UUID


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


VEHICLE = r"^[A-Z]{2}[0-9]{1,2}[A-Z]{0,3}[0-9]{4}$|^TMP[A-Z0-9]{4,12}$"


def _vehicle(v: str | None) -> str | None:
    return v.replace(" ", "").replace("-", "").upper() if v else v


class GenerateEWayBill(_In):
    """Part A of an e-way bill for a posted invoice, with Part B when the vehicle is known."""

    invoice_id: uuid.UUID
    distance_km: int = Field(ge=1, le=4000)
    transport_mode: Literal["road", "rail", "air", "ship"] = "road"
    vehicle_no: str | None = Field(default=None, max_length=15)
    transporter_gstin: str | None = Field(default=None, min_length=15, max_length=15)
    transporter_name: str = Field(default="", max_length=120)
    transport_doc_no: str | None = Field(default=None, max_length=30)
    transport_doc_date: dt.date | None = None
    from_place: str = Field(default="", max_length=80)
    to_place: str = Field(default="", max_length=80)
    to_pincode: str = Field(pattern=r"^[1-9][0-9]{5}$")

    @field_validator("vehicle_no", mode="before")
    @classmethod
    def _norm(cls, v: str | None) -> str | None:
        return _vehicle(v)

    @model_validator(mode="after")
    def _check(self) -> GenerateEWayBill:
        if self.vehicle_no and not re.match(VEHICLE, self.vehicle_no):
            raise ValueError("vehicle number should look like MH12AB1234")
        if self.transporter_gstin and not valid_gstin(self.transporter_gstin):
            raise ValueError("transporter GSTIN is not valid")
        if self.transport_mode != "road" and not self.transport_doc_no:
            raise ValueError(
                "rail, air and ship need the transport document number (RR, airway bill or bill of lading)"
            )
        if self.transport_mode == "road" and not self.vehicle_no and not self.transporter_gstin:
            raise ValueError("give the vehicle number, or the transporter's GSTIN so they can fill Part B")
        return self


class EWayBillRef(_In):
    eway_bill_id: uuid.UUID


class UpdateEWayVehicle(EWayBillRef):
    vehicle_no: str = Field(max_length=15)
    reason: Literal["first_time", "breakdown", "transhipment", "others"] = "first_time"
    place: str = Field(min_length=2, max_length=80)
    remark: str = Field(default="", max_length=100)

    @field_validator("vehicle_no", mode="before")
    @classmethod
    def _norm(cls, v: str) -> str:
        return _vehicle(v) or ""

    @field_validator("vehicle_no")
    @classmethod
    def _valid(cls, v: str) -> str:
        if not re.match(VEHICLE, v):
            raise ValueError("vehicle number should look like MH12AB1234")
        return v


class ExtendEWayBill(EWayBillRef):
    remaining_km: int = Field(ge=1, le=4000)
    place: str = Field(min_length=2, max_length=80)
    reason: Literal["natural_calamity", "law_and_order", "transhipment", "accident", "others"]
    remark: str = Field(default="", max_length=100)


class CancelEWayBill(EWayBillRef):
    reason: Literal["duplicate", "order_cancelled", "data_entry_mistake", "others"]
    remark: str = Field(min_length=3, max_length=100)
