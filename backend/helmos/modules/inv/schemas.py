"""Inventory command inputs (also the tool schemas agents call)."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CODE = r"^[A-Z0-9][A-Z0-9_-]{0,19}$"
QtyField = Field(max_digits=15, decimal_places=3)
ReasonCode = Literal["count", "damaged", "expired", "lost", "found", "other"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CreateWarehouse(_In):
    code: str = Field(pattern=CODE)
    name: str = Field(min_length=2, max_length=120)
    address: str = Field(default="", max_length=500)


class UpdateWarehouse(_In):
    code: str = Field(pattern=CODE)
    name: str | None = Field(default=None, min_length=2, max_length=120)
    address: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None

    @model_validator(mode="after")
    def _something(self) -> UpdateWarehouse:
        if self.name is None and self.address is None and self.is_active is None:
            raise ValueError("give at least one of name, address or is_active")
        return self


class SetItemStock(_In):
    """Stock settings for one item. Fields left out keep their value."""

    item_id: uuid.UUID | None = None
    sku: str | None = Field(default=None, max_length=40)
    is_stock_item: bool | None = None
    has_batch: bool | None = None
    shelf_life_days: int | None = Field(default=None, ge=1, le=3650)
    reorder_level: Decimal | None = Field(default=None, ge=0, max_digits=15, decimal_places=3)
    reorder_qty: Decimal | None = Field(default=None, ge=0, max_digits=15, decimal_places=3)
    lead_time_days: int | None = Field(default=None, ge=0, le=365)
    inspect_on_receipt: bool | None = None

    @model_validator(mode="after")
    def _ref(self) -> SetItemStock:
        if (self.item_id is None) == (self.sku is None):
            raise ValueError("give exactly one of item_id or sku")
        return self


class EntryLineIn(_In):
    item_id: uuid.UUID | None = None
    sku: str | None = Field(default=None, max_length=40)
    qty: Decimal | None = Field(default=None, max_digits=15, decimal_places=3)
    counted_qty: Decimal | None = Field(default=None, ge=0, max_digits=15, decimal_places=3)
    rate: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=4)
    batch_no: str | None = Field(default=None, min_length=1, max_length=40, pattern=r"^[A-Za-z0-9._/-]+$")
    mfg_date: dt.date | None = None
    expiry_date: dt.date | None = None

    @model_validator(mode="after")
    def _shape(self) -> EntryLineIn:
        if (self.item_id is None) == (self.sku is None):
            raise ValueError("give exactly one of item_id or sku")
        if (self.qty is None) == (self.counted_qty is None):
            raise ValueError("give exactly one of qty or counted_qty")
        if self.qty is not None and self.qty == 0:
            raise ValueError("qty cannot be zero")
        if self.mfg_date and self.expiry_date and self.expiry_date <= self.mfg_date:
            raise ValueError("expiry_date must be after mfg_date")
        return self


class CreateStockEntry(_In):
    """A receipt into a warehouse, a transfer between two, or an adjustment after a count.

    Receipts need ``warehouse``, a positive ``qty`` and a ``rate`` (unit cost) per line, and a
    ``purpose``: ``purchase`` (goods received, the supplier bill comes later) or ``opening``.
    Transfers need ``from_warehouse`` and ``to_warehouse``. Adjustments need ``warehouse``,
    a ``reason``, a ``reason_code`` (damaged, expired and lost stock posts as written off;
    count, found and other as a stock adjustment), and per line either a signed ``qty``
    change or the ``counted_qty``.
    """

    kind: Literal["receipt", "transfer", "adjustment"]
    date: dt.date | None = None
    purpose: Literal["purchase", "opening"] | None = None
    warehouse: str | None = Field(default=None, pattern=CODE)
    from_warehouse: str | None = Field(default=None, pattern=CODE)
    to_warehouse: str | None = Field(default=None, pattern=CODE)
    supplier: str = Field(default="", max_length=200)
    reference: str = Field(default="", max_length=80)
    reason: str = Field(default="", max_length=500)
    reason_code: ReasonCode | None = None
    lines: list[EntryLineIn] = Field(min_length=1, max_length=200)


class EntryRef(_In):
    entry_id: uuid.UUID


class CancelStockEntry(_In):
    entry_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=500)
    date: dt.date | None = None


# ------------------------------------------------------------------ quality inspection


class InspectionCheck(_In):
    name: str = Field(min_length=2, max_length=60)
    result: Literal["pass", "fail"]
    note: str = Field(default="", max_length=200)


class RecordInspection(_In):
    """The decision on an inspection lot: how much is accepted into free stock and how much
    is rejected (blocked, to be returned to the supplier or scrapped). The two must add up to
    the lot's quantity."""

    lot_id: uuid.UUID
    accepted_qty: Decimal = Field(ge=0, max_digits=15, decimal_places=3)
    rejected_qty: Decimal = Field(ge=0, max_digits=15, decimal_places=3)
    checks: list[InspectionCheck] = Field(default_factory=list, max_length=20)
    defect: str = Field(default="", max_length=40)
    notes: str = Field(default="", max_length=500)


class ScrapRejected(_In):
    """Write off stock an inspection rejected, instead of returning it to the supplier."""

    lot_id: uuid.UUID
    qty: Decimal = Field(gt=0, max_digits=15, decimal_places=3)
    reason: str = Field(min_length=3, max_length=200)
    date: dt.date | None = None


# ------------------------------------------------------------------ physical counts


class CountItemIn(_In):
    item_id: uuid.UUID | None = None
    sku: str | None = Field(default=None, max_length=40)

    @model_validator(mode="after")
    def _ref(self) -> CountItemIn:
        if (self.item_id is None) == (self.sku is None):
            raise ValueError("give exactly one of item_id or sku")
        return self


class CreateStockCount(_In):
    """Open a physical count of one warehouse. The book quantity of each item (and batch) is
    frozen now; leave ``items`` out to count everything the warehouse holds."""

    warehouse: str | None = Field(default=None, pattern=CODE)
    date: dt.date | None = None
    items: list[CountItemIn] | None = Field(default=None, max_length=500)
    notes: str = Field(default="", max_length=500)


class CountLineIn(_In):
    line_id: uuid.UUID
    counted_qty: Decimal = Field(ge=0, max_digits=15, decimal_places=3)
    notes: str = Field(default="", max_length=200)


class EnterCounts(_In):
    """Record what was found on the shelves. Can be done in parts; the count is ready to post
    once every line has a quantity."""

    count_id: uuid.UUID
    lines: list[CountLineIn] = Field(min_length=1, max_length=500)


class CountRef(_In):
    count_id: uuid.UUID


class CancelStockCount(_In):
    count_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=500)
