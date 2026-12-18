"""E-way bills for goods leaving on a sales invoice (rule 138 of the CGST Rules, 2017).

* Part A is the consignment (invoice, value, HSN, distance, destination PIN); Part B the vehicle
  or, for rail, air and ship, the transport document.
* Validity starts when Part B is first filled: one day per ``km_per_day`` (200 km for normal
  cargo), part of it counting as a full day. A day ends at midnight IST, so a bill made at 10 AM
  for 150 km is good until 11:59:59 PM the next day.
* The vehicle can change while the bill is valid (breakdown, transhipment); each one is kept.
* A bill can be extended from 8 hours before to 8 hours after it runs out, for the distance left.
* A bill can be cancelled within 24 hours of generation. An invoice with a live bill cannot be
  cancelled; once the bill's window has passed the goods have moved, so issue a credit note.

In ``sandbox`` mode numbers are simulated (12 digits) and the JSON follows the portal's layout.
"""

from __future__ import annotations

import hashlib
import math
import uuid
from datetime import UTC, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from ...kernel.commands import command
from ...kernel.context import Ctx
from ...kernel.errors import InvalidState, NotFound
from ..o2c.models import Customer, Item, SalesInvoice
from . import schemas as S
from . import service as svc
from .models import EWayBill

IST = timezone(timedelta(hours=5, minutes=30), "IST")
MODE_CODE = {"road": "1", "rail": "2", "air": "3", "ship": "4"}


def valid_until(start: datetime, km: int, per_day: int) -> datetime:
    """The end of validity for a journey of ``km`` begun at ``start``: midnight IST of the last day."""
    days = max(1, math.ceil(km / per_day))
    day = start.astimezone(IST).date() + timedelta(days=days)
    return datetime.combine(day, time(23, 59, 59), IST).astimezone(UTC)


def state(e: EWayBill, now: datetime) -> str:
    """part_a, active, expired or cancelled."""
    if e.status == "active" and e.valid_until and now > e.valid_until:
        return "expired"
    return e.status


def live_bill(ctx: Ctx, invoice_id: Any, *, lock: bool = False) -> EWayBill | None:
    q = select(EWayBill).where(EWayBill.invoice_id == invoice_id, EWayBill.status != "cancelled")
    if lock:
        q = q.with_for_update()
    return ctx.session.execute(q).scalars().first()


def _cfg(ctx: Ctx) -> Any:
    cfg = ctx.config.gst.eway_bill
    if not cfg.enabled:
        raise InvalidState("e-way bills are switched off in configuration")
    return cfg


def _bill(ctx: Ctx, eway_bill_id: uuid.UUID) -> EWayBill:
    e = ctx.session.get(EWayBill, eway_bill_id, with_for_update=True)
    if e is None:
        raise NotFound("e-way bill not found")
    return e


def _number(ctx: Ctx, inv: SalesInvoice) -> str:
    seed = f"{ctx.tenant_id}:{inv.id}:{ctx.now.isoformat()}"
    for i in range(20):
        h = int(hashlib.sha256(f"{seed}:{i}".encode()).hexdigest(), 16)
        n = str(10**11 + h % (9 * 10**11))
        if ctx.session.execute(select(EWayBill.id).where(EWayBill.number == n)).first() is None:
            return n
    raise InvalidState("could not find a free e-way bill number")  # pragma: no cover


def _d(v: Decimal) -> float:
    return float(v.quantize(Decimal("0.01")))


def payload(ctx: Ctx, inv: SalesInvoice, inp: S.GenerateEWayBill) -> dict[str, Any]:
    """Part A and B in the e-way bill portal's JSON layout."""
    co = ctx.config.company
    cust = ctx.session.get(Customer, inv.customer_id)
    assert cust is not None
    items = {
        i.id: i
        for i in ctx.session.execute(select(Item).where(Item.id.in_([ln.item_id for ln in inv.lines]))).scalars()
    }
    taxable = inv.subtotal
    return {
        "supplyType": "O",
        "subSupplyType": "1",
        "docType": "INV",
        "docNo": inv.number,
        "docDate": inv.date.strftime("%d/%m/%Y"),
        "fromGstin": co.gstin,
        "fromTrdName": co.legal_name,
        "fromPlace": inp.from_place,
        "fromStateCode": int(co.state_code),
        "actFromStateCode": int(co.state_code),
        "toGstin": cust.gstin or "URP",
        "toTrdName": cust.name,
        "toPlace": inp.to_place,
        "toPincode": int(inp.to_pincode),
        "toStateCode": int(inv.place_of_supply),
        "actToStateCode": int(inv.place_of_supply),
        "transactionType": 1,
        "totalValue": _d(taxable),
        "cgstValue": _d(inv.cgst),
        "sgstValue": _d(inv.sgst),
        "igstValue": _d(inv.igst),
        "cessValue": 0,
        "otherValue": _d(inv.round_off),
        "totInvValue": _d(inv.grand_total),
        "transMode": MODE_CODE[inp.transport_mode],
        "transDistance": str(inp.distance_km),
        "transporterId": inp.transporter_gstin or "",
        "transporterName": inp.transporter_name,
        "transDocNo": inp.transport_doc_no or "",
        "transDocDate": inp.transport_doc_date.strftime("%d/%m/%Y") if inp.transport_doc_date else "",
        "vehicleNo": inp.vehicle_no or "",
        "vehicleType": "R",
        "itemList": [
            {
                "itemNo": n,
                "productName": items[ln.item_id].name,
                "productDesc": ln.description or items[ln.item_id].name,
                "hsnCode": int(ln.hsn) if ln.hsn.isdigit() else ln.hsn,
                "quantity": float(ln.qty),
                "qtyUnit": items[ln.item_id].uom,
                "taxableAmount": _d(ln.taxable),
                "igstRate": float(ln.gst_rate) if ln.igst else 0,
                "cgstRate": float(ln.gst_rate / 2) if ln.cgst else 0,
                "sgstRate": float(ln.gst_rate / 2) if ln.sgst else 0,
                "cessRate": 0,
            }
            for n, ln in enumerate(inv.lines, start=1)
        ],
    }


def result(ctx: Ctx, e: EWayBill) -> dict[str, Any]:
    inv = ctx.session.get(SalesInvoice, e.invoice_id)
    return {
        "id": str(e.id),
        "number": e.number,
        "invoice_id": str(e.invoice_id),
        "invoice": inv.number if inv else None,
        "status": state(e, ctx.now),
        "valid_from": e.valid_from,
        "valid_until": e.valid_until,
        "vehicle_no": e.vehicle_no,
    }


def _inv_of(ctx: Ctx, inp: Any) -> SalesInvoice | None:
    return ctx.session.get(SalesInvoice, inp.invoice_id)


def _gen_title(ctx: Ctx, inp: S.GenerateEWayBill) -> str:
    inv = _inv_of(ctx, inp)
    return f"E-way bill for {inv.number if inv else 'an invoice'}, {inp.distance_km} km"


def _gen_amount(ctx: Ctx, inp: S.GenerateEWayBill) -> Decimal | None:
    inv = _inv_of(ctx, inp)
    return inv.grand_total if inv else None


@command(
    "gst.generate_eway_bill",
    stage="commit",
    effect="external",
    doc_type="invoice",
    amount=_gen_amount,
    title=_gen_title,
)
def generate_eway_bill(ctx: Ctx, inp: S.GenerateEWayBill) -> dict[str, Any]:
    """Generate an e-way bill for a posted invoice. Without a vehicle it stays at Part A."""
    cfg = _cfg(ctx)
    inv = ctx.session.get(SalesInvoice, inp.invoice_id, with_for_update=True)
    if inv is None:
        raise NotFound("invoice not found")
    if inv.status not in svc.POSTED:
        raise InvalidState(f"{inv.number} is {inv.status}; only a posted invoice can move goods")
    if inv.doc_kind != "invoice" or not inv.lines:
        raise InvalidState(f"{inv.number} carries no goods, so it needs no e-way bill")
    if (old := live_bill(ctx, inv.id)) is not None:
        raise InvalidState(f"{inv.number} already has e-way bill {old.number}")
    if inp.transport_doc_date and inp.transport_doc_date < inv.date:
        raise InvalidState("the transport document cannot be dated before the invoice")
    now = ctx.now
    part_b = bool(inp.vehicle_no) or inp.transport_mode != "road"
    e = EWayBill(
        tenant_id=ctx.tenant_id,
        number=_number(ctx, inv),
        invoice_id=inv.id,
        status="active" if part_b else "part_a",
        mode=cfg.mode,
        value=inv.grand_total,
        distance_km=inp.distance_km,
        transport_mode=inp.transport_mode,
        transporter_gstin=inp.transporter_gstin,
        transporter_name=inp.transporter_name,
        transport_doc_no=inp.transport_doc_no,
        transport_doc_date=inp.transport_doc_date,
        vehicle_no=inp.vehicle_no,
        from_place=inp.from_place,
        to_place=inp.to_place,
        to_pincode=inp.to_pincode,
        generated_at=now,
        valid_from=now if part_b else None,
        valid_until=valid_until(now, inp.distance_km, cfg.km_per_day) if part_b else None,
        vehicles=(
            [{"vehicle_no": inp.vehicle_no, "reason": "first_time", "place": inp.from_place, "at": now.isoformat()}]
            if inp.vehicle_no
            else []
        ),
        extensions=[],
        payload=payload(ctx, inv, inp),
        created_by=ctx.actor.key,
    )
    ctx.session.add(e)
    ctx.session.flush()
    out = result(ctx, e)
    out["required"] = inv.grand_total > cfg.threshold
    return out


def _bill_title(verb: str) -> Any:
    def title(ctx: Ctx, inp: S.EWayBillRef) -> str:
        e = ctx.session.get(EWayBill, inp.eway_bill_id)
        return f"{verb} e-way bill {e.number if e else ''}".strip()

    return title


@command(
    "gst.update_eway_vehicle", stage="commit", effect="external", doc_type="invoice", title=_bill_title("Vehicle on")
)
def update_eway_vehicle(ctx: Ctx, inp: S.UpdateEWayVehicle) -> dict[str, Any]:
    """Fill Part B, or change the vehicle on the way. Validity starts the first time."""
    cfg = _cfg(ctx)
    e = _bill(ctx, inp.eway_bill_id)
    st = state(e, ctx.now)
    if st == "cancelled":
        raise InvalidState(f"e-way bill {e.number} is cancelled")
    if st == "expired":
        raise InvalidState(f"e-way bill {e.number} ran out; extend it first")
    if e.transport_mode != "road":
        raise InvalidState("only a road e-way bill carries a vehicle number")
    if st == "active" and inp.reason == "first_time":
        raise InvalidState("Part B is already filled; say why the vehicle changed")
    if inp.vehicle_no == e.vehicle_no:
        raise InvalidState(f"{inp.vehicle_no} is already the vehicle on this bill")
    e.vehicles = [
        *e.vehicles,
        {
            "vehicle_no": inp.vehicle_no,
            "reason": inp.reason,
            "place": inp.place,
            "remark": inp.remark,
            "at": ctx.now.isoformat(),
        },
    ]
    e.vehicle_no = inp.vehicle_no
    e.payload = {**e.payload, "vehicleNo": inp.vehicle_no}
    if st == "part_a":
        e.status = "active"
        e.valid_from = ctx.now
        e.valid_until = valid_until(ctx.now, e.distance_km, cfg.km_per_day)
    return result(ctx, e)


@command("gst.extend_eway_bill", stage="commit", effect="external", doc_type="invoice", title=_bill_title("Extend"))
def extend_eway_bill(ctx: Ctx, inp: S.ExtendEWayBill) -> dict[str, Any]:
    """Extend a bill for the distance left, within the window around its expiry."""
    cfg = _cfg(ctx)
    e = _bill(ctx, inp.eway_bill_id)
    if e.status != "active" or e.valid_until is None:
        raise InvalidState(f"e-way bill {e.number} is {state(e, ctx.now)}; only a running bill can be extended")
    window = timedelta(hours=cfg.extend_window_hours)
    opens, closes = e.valid_until - window, e.valid_until + window
    if not opens <= ctx.now <= closes:
        when = opens.astimezone(IST).strftime("%d %b %I:%M %p")
        raise InvalidState(
            f"e-way bill {e.number} can be extended from {cfg.extend_window_hours} hours before to "
            f"{cfg.extend_window_hours} hours after it runs out (window opens {when} IST)"
        )
    new_until = valid_until(ctx.now, inp.remaining_km, cfg.km_per_day)
    e.extensions = [
        *e.extensions,
        {
            "at": ctx.now.isoformat(),
            "remaining_km": inp.remaining_km,
            "place": inp.place,
            "reason": inp.reason,
            "remark": inp.remark,
            "from": e.valid_until.isoformat(),
            "to": new_until.isoformat(),
        },
    ]
    e.valid_until = new_until
    return result(ctx, e)


@command("gst.cancel_eway_bill", stage="commit", effect="destructive", doc_type="invoice", title=_bill_title("Cancel"))
def cancel_eway_bill(ctx: Ctx, inp: S.CancelEWayBill) -> dict[str, Any]:
    """Cancel within 24 hours of generation, when the goods did not move or the bill was wrong."""
    cfg = _cfg(ctx)
    e = _bill(ctx, inp.eway_bill_id)
    if e.status == "cancelled":
        raise InvalidState(f"e-way bill {e.number} is already cancelled")
    if ctx.now - e.generated_at > timedelta(hours=cfg.cancel_within_hours):
        raise InvalidState(
            f"e-way bill {e.number} is more than {cfg.cancel_within_hours} hours old, so it cannot be cancelled"
        )
    e.status = "cancelled"
    e.cancelled_at = ctx.now
    e.cancel_reason = f"{inp.reason}: {inp.remark}"
    return result(ctx, e)


def before_invoice_cancel(ctx: Ctx, inv: SalesInvoice) -> None:
    """An invoice whose goods have an e-way bill cannot be cancelled until the bill is."""
    e = live_bill(ctx, inv.id, lock=True)
    if e is None:
        return
    hours = ctx.config.gst.eway_bill.cancel_within_hours
    if ctx.now - e.generated_at > timedelta(hours=hours):
        raise InvalidState(
            f"{inv.number} has e-way bill {e.number}, made more than {hours} hours ago, so the goods have moved; "
            "issue a credit note instead"
        )
    raise InvalidState(f"{inv.number} has e-way bill {e.number}; cancel the e-way bill first, then the invoice")


# ------------------------------------------------------------------ read side


def eway_bills(ctx: Ctx, *, days: int = 60) -> dict[str, Any]:
    """E-way bills of the last ``days`` days, and posted invoices above the threshold without one."""
    cfg = ctx.config.gst.eway_bill
    since = ctx.today - timedelta(days=days)
    rows = ctx.session.execute(
        select(EWayBill, SalesInvoice, Customer)
        .join(SalesInvoice, SalesInvoice.id == EWayBill.invoice_id)
        .join(Customer, Customer.id == SalesInvoice.customer_id)
        .where(EWayBill.generated_at >= datetime.combine(since, time(0), UTC))
        .order_by(EWayBill.generated_at.desc())
    ).all()
    bills, counts, covered = [], {"part_a": 0, "active": 0, "expired": 0, "cancelled": 0}, set()
    for e, inv, cust in rows:
        st = state(e, ctx.now)
        counts[st] += 1
        if st != "cancelled":
            covered.add(inv.id)
        left = (e.valid_until - ctx.now).total_seconds() / 3600 if e.valid_until and st == "active" else None
        bills.append(
            {
                "id": str(e.id),
                "number": e.number,
                "status": st,
                "invoice_id": str(inv.id),
                "invoice": inv.number,
                "customer": cust.name,
                "value": e.value,
                "distance_km": e.distance_km,
                "transport_mode": e.transport_mode,
                "vehicle_no": e.vehicle_no,
                "to_place": e.to_place,
                "generated_at": e.generated_at,
                "valid_until": e.valid_until,
                "hours_left": round(left, 1) if left is not None else None,
            }
        )
    pending_rows = ctx.session.execute(
        select(SalesInvoice, Customer)
        .join(Customer, Customer.id == SalesInvoice.customer_id)
        .where(
            SalesInvoice.date >= since,
            SalesInvoice.status.in_(svc.POSTED),
            SalesInvoice.doc_kind == "invoice",
            SalesInvoice.grand_total > cfg.threshold,
        )
        .order_by(SalesInvoice.date.desc())
    ).all()
    pending = [
        {
            "invoice_id": str(inv.id),
            "number": inv.number,
            "date": inv.date,
            "customer": cust.name,
            "place_of_supply": inv.place_of_supply,
            "grand_total": inv.grand_total,
        }
        for inv, cust in pending_rows
        if inv.id not in covered and inv.lines
    ]
    return {
        "enabled": cfg.enabled,
        "mode": cfg.mode,
        "threshold": cfg.threshold,
        "km_per_day": cfg.km_per_day,
        "counts": counts,
        "bills": bills,
        "pending": pending,
    }


def eway_detail(ctx: Ctx, eway_bill_id: uuid.UUID) -> dict[str, Any]:
    e = ctx.session.get(EWayBill, eway_bill_id)
    if e is None:
        raise NotFound("e-way bill not found")
    cfg = ctx.config.gst.eway_bill
    inv = ctx.session.get(SalesInvoice, e.invoice_id)
    cust = ctx.session.get(Customer, inv.customer_id) if inv else None
    st = state(e, ctx.now)
    window = timedelta(hours=cfg.extend_window_hours)
    can_extend = bool(
        e.valid_until and e.status == "active" and e.valid_until - window <= ctx.now <= e.valid_until + window
    )
    cancel_until = e.generated_at + timedelta(hours=cfg.cancel_within_hours)
    return {
        "id": str(e.id),
        "number": e.number,
        "status": st,
        "mode": e.mode,
        "invoice_id": str(e.invoice_id),
        "invoice": inv.number if inv else None,
        "invoice_date": inv.date if inv else None,
        "customer": cust.name if cust else None,
        "customer_gstin": cust.gstin if cust else None,
        "value": e.value,
        "distance_km": e.distance_km,
        "transport_mode": e.transport_mode,
        "transporter_gstin": e.transporter_gstin,
        "transporter_name": e.transporter_name,
        "transport_doc_no": e.transport_doc_no,
        "transport_doc_date": e.transport_doc_date,
        "vehicle_no": e.vehicle_no,
        "from_place": e.from_place,
        "to_place": e.to_place,
        "to_pincode": e.to_pincode,
        "generated_at": e.generated_at,
        "valid_from": e.valid_from,
        "valid_until": e.valid_until,
        "vehicles": e.vehicles,
        "extensions": e.extensions,
        "payload": e.payload,
        "cancelled_at": e.cancelled_at,
        "cancel_reason": e.cancel_reason,
        "created_by": e.created_by,
        "can_extend": can_extend,
        "extend_opens": e.valid_until - window if e.valid_until else None,
        "cancel_until": cancel_until if e.status != "cancelled" and ctx.now <= cancel_until else None,
    }


def invoice_bill(ctx: Ctx, invoice_id: Any) -> dict[str, Any] | None:
    """The live e-way bill of an invoice, for the invoice page."""
    e = live_bill(ctx, invoice_id)
    return result(ctx, e) if e else None
