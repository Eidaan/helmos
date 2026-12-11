"""Manufacturing command inputs (also the tool schemas agents call)."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CODE = r"^[A-Z0-9][A-Z0-9_-]{0,19}$"
BOM_CODE = r"^[A-Za-z0-9][A-Za-z0-9_/-]{0,39}$"
Qty = Decimal


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class _ItemRef(_In):
    item_id: uuid.UUID | None = None
    sku: str | None = Field(default=None, max_length=40)

    @model_validator(mode="after")
    def _ref(self):  # type: ignore[no-untyped-def]
        if (self.item_id is None) == (self.sku is None):
            raise ValueError("give exactly one of item_id or sku")
        return self


class BomLineIn(_ItemRef):
    qty: Decimal = Field(gt=0, max_digits=15, decimal_places=3)
    scrap_pct: Decimal = Field(default=Decimal("0"), ge=0, lt=100, max_digits=5, decimal_places=2)


class CreateBom(_ItemRef):
    """A bill of materials: the components that make ``output_qty`` of an item.

    ``conversion_cost`` is the labour and overhead for that batch, in rupees; it is added to
    the cost of the finished goods. ``scrap_pct`` on a line raises what is issued for losses.
    The first BOM of an item becomes its default unless ``make_default`` is false.
    """

    code: str | None = Field(default=None, pattern=BOM_CODE)
    output_qty: Decimal = Field(default=Decimal("1"), gt=0, max_digits=15, decimal_places=3)
    conversion_cost: Decimal = Field(default=Decimal("0"), ge=0, max_digits=16, decimal_places=2)
    lines: list[BomLineIn] = Field(min_length=1, max_length=100)
    make_default: bool | None = None
    notes: str = Field(default="", max_length=1000)


class SetBomStatus(_In):
    code: str = Field(pattern=BOM_CODE)
    is_default: bool | None = None
    is_active: bool | None = None
    reason: str = Field(min_length=3, max_length=500)

    @model_validator(mode="after")
    def _something(self) -> SetBomStatus:
        if self.is_default is None and self.is_active is None:
            raise ValueError("give is_default or is_active")
        if self.is_default and self.is_active is False:
            raise ValueError("an inactive BOM cannot be the default")
        return self


class CreateWorkOrder(_ItemRef):
    """Plan to make ``qty`` of an item. Uses the item's default BOM unless ``bom`` names one.

    Materials needed are worked out from the BOM, with scrap. Nothing moves until materials
    are issued. Link ``sales_order_id`` when the order is made for a customer order.
    """

    qty: Decimal = Field(gt=0, max_digits=15, decimal_places=3)
    bom: str | None = Field(default=None, pattern=BOM_CODE)
    date: dt.date | None = None
    due_date: dt.date | None = None
    materials_warehouse: str | None = Field(default=None, pattern=CODE)
    finished_warehouse: str | None = Field(default=None, pattern=CODE)
    sales_order_id: uuid.UUID | None = None
    notes: str = Field(default="", max_length=1000)


class WorkOrderRef(_In):
    work_order_id: uuid.UUID


class MaterialQty(_ItemRef):
    qty: Decimal = Field(gt=0, max_digits=15, decimal_places=3)
    batch_no: str | None = Field(default=None, min_length=1, max_length=40)


class IssueMaterials(_In):
    """Move components from the materials warehouse into work in progress.

    Leave ``lines`` out to issue everything the order still needs. A line may go above the
    BOM by the company's over-issue allowance, for example to replace a damaged part.
    """

    work_order_id: uuid.UUID
    lines: list[MaterialQty] | None = Field(default=None, min_length=1, max_length=100)
    date: dt.date | None = None


class ReturnMaterials(_In):
    """Bring unused components back from work in progress to the materials warehouse."""

    work_order_id: uuid.UUID
    lines: list[MaterialQty] = Field(min_length=1, max_length=100)
    date: dt.date | None = None


class CompleteWorkOrder(_In):
    """Receive finished goods into the finished warehouse.

    Their cost is the share of materials in work in progress for this quantity plus the
    BOM's conversion cost. With backflush on, components this quantity still needs are
    issued first. Give ``batch_no`` (and dates) when the item is tracked by batch.
    """

    work_order_id: uuid.UUID
    qty: Decimal = Field(gt=0, max_digits=15, decimal_places=3)
    date: dt.date | None = None
    batch_no: str | None = Field(default=None, min_length=1, max_length=40, pattern=r"^[A-Za-z0-9._/-]+$")
    mfg_date: dt.date | None = None
    expiry_date: dt.date | None = None


class CloseWorkOrder(_In):
    """Close a work order. What is left in work in progress is written off as a production
    variance; return unused components first if they can go back on the shelf."""

    work_order_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=500)
    date: dt.date | None = None


class CancelWorkOrder(_In):
    work_order_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=500)
