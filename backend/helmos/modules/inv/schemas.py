"""Inventory command inputs (also the tool schemas agents call)."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CODE = r"^[A-Z0-9][A-Z0-9_-]{0,19}$"
QtyField = Field(max_digits=15, decimal_places=3)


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
    a ``reason``, and per line either a signed ``qty`` change or the ``counted_qty``.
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
    lines: list[EntryLineIn] = Field(min_length=1, max_length=200)


class EntryRef(_In):
    entry_id: uuid.UUID


class CancelStockEntry(_In):
    entry_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=500)
    date: dt.date | None = None
