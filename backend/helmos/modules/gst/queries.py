"""Read models for GST: e-invoices, GSTR-1, the purchase register, GSTR-2B, returns and TDS."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, NotFound
from ..ledger import service as gl
from ..o2c.models import Customer, Item, Payment, SalesInvoice
from . import einvoice as ei
from . import service as svc
from .models import EInvoice, Gstr2bImport, Gstr2bLine, GstReturn, InwardInvoice

Z = Decimal("0")
OUT_HEADS = ("igst", "cgst", "sgst")


def _f(v: Decimal) -> float:
    return float(v.quantize(Decimal("0.01")))


def _check_period(period: str) -> None:
    try:
        svc.bounds(period)
    except (ValueError, IndexError) as exc:
        raise InvalidInput("period must look like 2026-11") from exc


# ------------------------------------------------------------------ e-invoices


def einvoices(ctx: Ctx, *, status: str | None = None, days: int = 60) -> dict[str, Any]:
    """Posted B2B invoices of the last ``days`` days and where each stands with the IRP."""
    since = ctx.today - timedelta(days=days)
    rows = ctx.session.execute(
        select(SalesInvoice, Customer, EInvoice)
        .join(Customer, Customer.id == SalesInvoice.customer_id)
        .outerjoin(EInvoice, EInvoice.invoice_id == SalesInvoice.id)
        .where(
            SalesInvoice.date >= since,
            Customer.gstin.is_not(None),
            SalesInvoice.status.in_((*svc.POSTED, "cancelled")),
        )
        .order_by(SalesInvoice.date.desc(), SalesInvoice.number.desc())
    ).all()
    out, counts = [], defaultdict(int)
    for inv, cust, e in rows:
        if inv.status == "cancelled" and e is None:
            continue
        st = e.status if e else "not_prepared"
        counts[st] += 1
        if status and st != status:
            continue
        by = svc.report_by(ctx, inv.date)
        out.append(
            {
                "invoice_id": str(inv.id),
                "number": inv.number,
                "date": inv.date,
                "customer": cust.name,
                "customer_gstin": cust.gstin,
                "grand_total": inv.grand_total,
                "invoice_status": inv.status,
                "status": st,
                "errors": e.errors if e else [],
                "irn": e.irn if e else None,
                "ack_no": e.ack_no if e else None,
                "ack_at": e.ack_at if e else None,
                "report_by": by if st in ("not_prepared", "ready", "invalid") else None,
                "days_left": (by - ctx.today).days if by and st in ("not_prepared", "ready", "invalid") else None,
            }
        )
    return {
        "enabled": svc.einvoice_on(ctx),
        "mode": ctx.config.gst.einvoice.mode,
        "report_within_days": ctx.config.gst.einvoice.report_within_days,
        "counts": dict(counts),
        "invoices": out,
    }


def einvoice_detail(ctx: Ctx, invoice_id: uuid.UUID) -> dict[str, Any]:
    inv = ctx.session.get(SalesInvoice, invoice_id)
    if inv is None:
        raise NotFound("invoice not found")
    e = svc.einvoice_of(ctx, invoice_id)
    cust = ctx.session.get(Customer, inv.customer_id)
    can_cancel_until = None
    if e and e.status == "generated" and e.ack_at:
        can_cancel_until = e.ack_at + timedelta(hours=ctx.config.gst.einvoice.cancel_within_hours)
    return {
        "invoice_id": str(inv.id),
        "number": inv.number,
        "date": inv.date,
        "customer": cust.name if cust else None,
        "grand_total": inv.grand_total,
        "status": e.status if e else "not_prepared",
        "mode": e.mode if e else ctx.config.gst.einvoice.mode,
        "errors": e.errors if e else [],
        "payload": e.payload if e else None,
        "irn": e.irn if e else None,
        "ack_no": e.ack_no if e else None,
        "ack_at": e.ack_at if e else None,
        "qr_data": e.qr_data if e else None,
        "cancelled_at": e.cancelled_at if e else None,
        "cancel_reason": e.cancel_reason if e else None,
        "cancel_until": can_cancel_until,
        "report_by": svc.report_by(ctx, inv.date),
    }


# ------------------------------------------------------------------ GSTR-1


def gstr1(ctx: Ctx, period: str) -> dict[str, Any]:
    """GSTR-1 for a month in the portal's JSON layout, with section totals and a ledger check."""
    _check_period(period)
    start, end = svc.bounds(period)
    co = ctx.config.company
    home = co.state_code
    invs = list(
        ctx.session.execute(
            select(SalesInvoice)
            .where(SalesInvoice.date >= start, SalesInvoice.date <= end, SalesInvoice.status != "draft")
            .order_by(SalesInvoice.number)
        ).scalars()
    )
    custs = {c.id: c for c in ctx.session.execute(select(Customer)).scalars()}
    items = {i.id: i for i in ctx.session.execute(select(Item)).scalars()}
    live = [i for i in invs if i.status in svc.POSTED]
    b2b: dict[str, list[dict[str, Any]]] = defaultdict(list)
    b2cl: dict[str, list[dict[str, Any]]] = defaultdict(list)
    b2cs: dict[tuple[str, str, Decimal], dict[str, Decimal]] = {}
    hsn: dict[str, dict[tuple[str, Decimal, str], dict[str, Any]]] = {"b2b": {}, "b2c": {}}
    totals: dict[str, dict[str, Any]] = {
        k: {"count": 0, "taxable": Z, "igst": Z, "cgst": Z, "sgst": Z} for k in ("b2b", "b2cl", "b2cs")
    }

    def itms(inv: SalesInvoice, inter_only: bool = False) -> list[dict[str, Any]]:
        by_rate: dict[Decimal, dict[str, Decimal]] = {}
        for ln in inv.lines:
            r = by_rate.setdefault(ln.gst_rate, {"txval": Z, "iamt": Z, "camt": Z, "samt": Z})
            r["txval"] += ln.taxable
            r["iamt"] += ln.igst
            r["camt"] += ln.cgst
            r["samt"] += ln.sgst
        out = []
        for n, (rate, v) in enumerate(sorted(by_rate.items()), start=1):
            det: dict[str, Any] = {"txval": _f(v["txval"]), "rt": float(rate), "iamt": _f(v["iamt"])}
            if not inter_only:
                det |= {"camt": _f(v["camt"]), "samt": _f(v["samt"])}
            det["csamt"] = 0.0
            out.append({"num": n, "itm_det": det})
        return out

    for inv in live:
        cust = custs[inv.customer_id]
        inter = inv.place_of_supply != home
        if cust.gstin:
            sec = "b2b"
            b2b[cust.gstin].append(
                {
                    "inum": inv.number,
                    "idt": inv.date.strftime("%d-%m-%Y"),
                    "val": _f(inv.grand_total),
                    "pos": inv.place_of_supply,
                    "rchrg": "N",
                    "inv_typ": "R",
                    "itms": itms(inv),
                }
            )
        elif inter and inv.grand_total > ctx.config.gst.b2cl_threshold:
            sec = "b2cl"
            b2cl[inv.place_of_supply].append(
                {
                    "inum": inv.number,
                    "idt": inv.date.strftime("%d-%m-%Y"),
                    "val": _f(inv.grand_total),
                    "itms": itms(inv, inter_only=True),
                }
            )
        else:
            sec = "b2cs"
            for ln in inv.lines:
                k = ("INTER" if inter else "INTRA", inv.place_of_supply, ln.gst_rate)
                agg = b2cs.setdefault(k, {"txval": Z, "iamt": Z, "camt": Z, "samt": Z})
                agg["txval"] += ln.taxable
                agg["iamt"] += ln.igst
                agg["camt"] += ln.cgst
                agg["samt"] += ln.sgst
        t = totals[sec]
        t["count"] += 1
        t["taxable"] += inv.subtotal
        t["igst"] += inv.igst
        t["cgst"] += inv.cgst
        t["sgst"] += inv.sgst
        bucket = hsn["b2b" if cust.gstin else "b2c"]
        for ln in inv.lines:
            it = items.get(ln.item_id)
            unit = ei.uqc(it.uom) if it else "OTH"
            h = bucket.setdefault(
                (ln.hsn, ln.gst_rate, unit),
                {
                    "desc": (it.name if it else ln.description)[:30],
                    "qty": Z,
                    "txval": Z,
                    "iamt": Z,
                    "camt": Z,
                    "samt": Z,
                },
            )
            h["qty"] += ln.qty
            h["txval"] += ln.taxable
            h["iamt"] += ln.igst
            h["camt"] += ln.cgst
            h["samt"] += ln.sgst

    def hsn_rows(b: dict[tuple[str, Decimal, str], dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            {
                "num": n,
                "hsn_sc": k[0],
                "desc": v["desc"],
                "uqc": k[2],
                "qty": float(v["qty"]),
                "rt": float(k[1]),
                "txval": _f(v["txval"]),
                "iamt": _f(v["iamt"]),
                "camt": _f(v["camt"]),
                "samt": _f(v["samt"]),
                "csamt": 0.0,
            }
            for n, (k, v) in enumerate(sorted(b.items()), start=1)
        ]

    numbered = [i for i in invs if not i.number.startswith("DRAFT-")]
    docs = []
    if numbered:
        nums = sorted(i.number for i in numbered)
        cancelled = sum(1 for i in numbered if i.status == "cancelled")
        docs = [
            {
                "num": 1,
                "from": nums[0],
                "to": nums[-1],
                "totnum": len(nums),
                "cancel": cancelled,
                "net_issue": len(nums) - cancelled,
            }
        ]
    payload: dict[str, Any] = {
        "gstin": co.gstin or "",
        "fp": svc.fp(period),
        "b2b": [{"ctin": g, "inv": v} for g, v in sorted(b2b.items())],
        "b2cl": [{"pos": p, "inv": v} for p, v in sorted(b2cl.items())],
        "b2cs": [
            {
                "sply_ty": k[0],
                "pos": k[1],
                "typ": "OE",
                "rt": float(k[2]),
                "txval": _f(v["txval"]),
                "iamt": _f(v["iamt"]),
                "camt": _f(v["camt"]),
                "samt": _f(v["samt"]),
                "csamt": 0.0,
            }
            for k, v in sorted(b2cs.items())
        ],
        "hsn": {"hsn_b2b": hsn_rows(hsn["b2b"]), "hsn_b2c": hsn_rows(hsn["b2c"])},
        "doc_issue": {"doc_det": [{"doc_num": 1, "doc_typ": "Invoices for outward supply", "docs": docs}]}
        if docs
        else {"doc_det": []},
    }
    tax = sum((inv.igst + inv.cgst + inv.sgst for inv in live), Z)
    m = ctx.config.coa.mapping
    out_codes = [m[f"{h}_out"] for h in OUT_HEADS]
    ledger = -sum(gl.balances(ctx, start=start, end=end, codes=out_codes, source_type="invoice").values(), Z)
    filed = ctx.session.execute(
        select(GstReturn).where(GstReturn.kind == "gstr1", GstReturn.period == period)
    ).scalar_one_or_none()
    reported = {
        e.invoice_id
        for e in ctx.session.execute(
            select(EInvoice).where(EInvoice.invoice_id.in_([i.id for i in live]), EInvoice.status == "generated")
        ).scalars()
    }
    not_reported = (
        [i.number for i in live if custs[i.customer_id].gstin and i.id not in reported] if svc.einvoice_on(ctx) else []
    )
    return {
        "period": period,
        "due_on": svc.due_date(ctx, "gstr1", period),
        "filed": {"on": filed.filed_on, "arn": filed.arn} if filed else None,
        "sections": totals,
        "hsn_rows": len(payload["hsn"]["hsn_b2b"]) + len(payload["hsn"]["hsn_b2c"]),
        "documents": docs[0] if docs else None,
        "check": {"return_tax": tax, "ledger_tax": ledger, "difference": tax - ledger},
        "einvoice_missing": not_reported,
        "json": payload,
    }


# ------------------------------------------------------------------ purchase register and 2B


def _latest_imports(ctx: Ctx) -> dict[str, Gstr2bImport]:
    latest: dict[str, Gstr2bImport] = {}
    for imp in ctx.session.execute(select(Gstr2bImport).order_by(Gstr2bImport.created_at)).scalars():
        latest[imp.period] = imp
    return latest


def _register_links(ctx: Ctx) -> dict[uuid.UUID, tuple[str, str]]:
    """Register invoice id -> (2B period, line status) from the latest import of each period."""
    ids = [i.id for i in _latest_imports(ctx).values()]
    if not ids:
        return {}
    out: dict[uuid.UUID, tuple[str, str]] = {}
    for inward_id, status, period in ctx.session.execute(
        select(Gstr2bLine.inward_id, Gstr2bLine.status, Gstr2bImport.period)
        .join(Gstr2bImport, Gstr2bImport.id == Gstr2bLine.import_id)
        .where(Gstr2bLine.import_id.in_(ids), Gstr2bLine.inward_id.is_not(None))
    ).all():
        out[inward_id] = (period, status)
    return out


def _inward_row(r: InwardInvoice, link: tuple[str, str] | None) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "supplier_gstin": r.supplier_gstin,
        "supplier_name": r.supplier_name,
        "number": r.number,
        "date": r.date,
        "taxable": r.taxable,
        "igst": r.igst,
        "cgst": r.cgst,
        "sgst": r.sgst,
        "cess": r.cess,
        "total": r.total,
        "itc": r.igst + r.cgst + r.sgst + r.cess,
        "itc_eligible": r.itc_eligible,
        "reverse_charge": r.reverse_charge,
        "reference": r.reference,
        "gstr2b_period": link[0] if link else None,
        "gstr2b_status": link[1] if link else None,
    }


def inward(ctx: Ctx, *, period: str | None = None, q: str | None = None) -> dict[str, Any]:
    stmt = select(InwardInvoice).order_by(InwardInvoice.date.desc(), InwardInvoice.number)
    if period:
        _check_period(period)
        start, end = svc.bounds(period)
        stmt = stmt.where(InwardInvoice.date >= start, InwardInvoice.date <= end)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(
            InwardInvoice.supplier_name.ilike(like)
            | InwardInvoice.number.ilike(like)
            | InwardInvoice.supplier_gstin.ilike(like)
        )
    links = _register_links(ctx)
    rows = [_inward_row(r, links.get(r.id)) for r in ctx.session.execute(stmt.limit(1000)).scalars()]
    itc = sum((r["itc"] for r in rows if r["itc_eligible"] and not r["reverse_charge"]), Z)
    return {"period": period, "invoices": rows, "itc": itc}


def missing_in_2b(ctx: Ctx, period: str) -> list[dict[str, Any]]:
    """Register invoices of a period whose 2B is loaded but which no 2B line matched: credit at risk."""
    if period not in _latest_imports(ctx):
        return []
    start, end = svc.bounds(period)
    links = _register_links(ctx)
    rows = ctx.session.execute(
        select(InwardInvoice)
        .where(InwardInvoice.date >= start, InwardInvoice.date <= end, InwardInvoice.itc_eligible.is_(True))
        .order_by(InwardInvoice.date)
    ).scalars()
    return [_inward_row(r, None) for r in rows if r.id not in links]


def gstr2b_periods(ctx: Ctx) -> list[dict[str, Any]]:
    return [
        {
            "id": str(imp.id),
            "period": p,
            "generated_on": imp.generated_on,
            "imported_at": imp.created_at,
            "file_name": imp.file_name,
            **imp.summary,
        }
        for p, imp in sorted(_latest_imports(ctx).items(), reverse=True)
    ]


def gstr2b(ctx: Ctx, period: str) -> dict[str, Any]:
    _check_period(period)
    imp = _latest_imports(ctx).get(period)
    if imp is None:
        return {"period": period, "imported": False, "lines": [], "missing_in_2b": [], "itc": None}
    inward_by_id = {
        r.id: r
        for r in ctx.session.execute(
            select(InwardInvoice).where(InwardInvoice.id.in_([ln.inward_id for ln in imp.lines if ln.inward_id]))
        ).scalars()
    }
    lines = []
    for ln in imp.lines:
        bk = inward_by_id.get(ln.inward_id) if ln.inward_id else None
        lines.append(
            {
                "id": str(ln.id),
                "supplier_gstin": ln.supplier_gstin,
                "supplier_name": ln.supplier_name,
                "number": ln.number,
                "date": ln.date,
                "taxable": ln.taxable,
                "itc": ln.igst + ln.cgst + ln.sgst + ln.cess,
                "total": ln.total,
                "reverse_charge": ln.reverse_charge,
                "itc_available": ln.itc_available,
                "itc_reason": ln.itc_reason,
                "status": ln.status,
                "diff": ln.diff,
                "note": ln.note,
                "resolved_by": ln.resolved_by,
                "books": {"id": str(bk.id), "number": bk.number, "date": bk.date, "total": bk.total} if bk else None,
            }
        )
    missing = missing_in_2b(ctx, period)
    start, end = svc.bounds(period)
    books_itc = sum(
        (
            r.igst + r.cgst + r.sgst + r.cess
            for r in ctx.session.execute(
                select(InwardInvoice).where(
                    InwardInvoice.date >= start,
                    InwardInvoice.date <= end,
                    InwardInvoice.itc_eligible.is_(True),
                    InwardInvoice.reverse_charge.is_(False),
                )
            ).scalars()
        ),
        Z,
    )
    portal_itc = sum((ln["itc"] for ln in lines if ln["itc_available"] and not ln["reverse_charge"]), Z)
    safe = sum((ln["itc"] for ln in lines if ln["status"] in ("matched", "accepted")), Z)
    return {
        "period": period,
        "imported": True,
        "import_id": str(imp.id),
        "generated_on": imp.generated_on,
        "imported_at": imp.created_at,
        "summary": imp.summary,
        "itc": {
            "books": books_itc,
            "gstr2b": portal_itc,
            "matched": safe,
            "at_risk": sum((r["itc"] for r in missing), Z),
        },
        "lines": lines,
        "missing_in_2b": missing,
    }


# ------------------------------------------------------------------ returns and TDS


def returns(ctx: Ctx, months: int = 6) -> list[dict[str, Any]]:
    filed = {(r.kind, r.period): r for r in ctx.session.execute(select(GstReturn)).scalars()}
    out = []
    period = svc.prev_period(svc.period_of(ctx.today))
    for _ in range(months):
        for kind in ("gstr1", "gstr3b"):
            due = svc.due_date(ctx, kind, period)
            r = filed.get((kind, period))
            out.append(
                {
                    "kind": kind,
                    "period": period,
                    "due_on": due,
                    "filed_on": r.filed_on if r else None,
                    "arn": r.arn if r else None,
                    "status": "filed" if r else ("overdue" if ctx.today > due else "due"),
                    "days_late": max((r.filed_on - due).days, 0) if r else max((ctx.today - due).days, 0),
                }
            )
        period = svc.prev_period(period)
    return out


def _fy_bounds(ctx: Ctx, fy: str | None) -> tuple[str, date, date]:
    start_month = ctx.config.company.fiscal_year_start_month
    label = fy or ei.fy_label(ctx.today, start_month)
    try:
        first = int(label.split("-")[0])
    except ValueError as exc:
        raise InvalidInput("fy must look like 2026-27") from exc
    start = date(first, start_month, 1)
    end = date(first + 1, start_month, 1) - timedelta(days=1)
    return label, start, end


def tds(ctx: Ctx, fy: str | None = None) -> dict[str, Any]:
    """TDS customers deducted from receipts in a financial year, by quarter and section, against the ledger."""
    label, start, end = _fy_bounds(ctx, fy)
    rows = ctx.session.execute(
        select(Payment, Customer)
        .join(Customer, Customer.id == Payment.customer_id)
        .where(Payment.date >= start, Payment.date <= end, Payment.tds_amount > 0)
        .order_by(Payment.date)
    ).all()
    start_month = ctx.config.company.fiscal_year_start_month
    by_q: dict[str, Decimal] = defaultdict(lambda: Z)
    by_cust: dict[str, dict[str, Any]] = {}
    out = []
    for p, c in rows:
        q = f"Q{((p.date.month - start_month) % 12) // 3 + 1}"
        by_q[q] += p.tds_amount
        bc = by_cust.setdefault(
            c.name, {"customer": c.name, "pan": (c.gstin or "")[2:12] or None, "tds": Z, "receipts": 0}
        )
        bc["tds"] += p.tds_amount
        bc["receipts"] += 1
        out.append(
            {
                "payment_id": str(p.id),
                "number": p.number,
                "date": p.date,
                "quarter": q,
                "customer": c.name,
                "section": p.tds_section,
                "received": p.amount,
                "tds": p.tds_amount,
            }
        )
    total = sum(by_q.values(), Z)
    code = ctx.config.coa.mapping.get("tds_receivable")
    ledger = gl.balances(ctx, start=start, end=end, codes=[code]).get(code, Z) if code else None
    return {
        "fy": label,
        "total": total,
        "by_quarter": {f"Q{i}": by_q.get(f"Q{i}", Z) for i in range(1, 5)},
        "by_customer": sorted(by_cust.values(), key=lambda r: -r["tds"]),
        "receipts": out,
        "ledger": {"account": code, "debits_in_year": ledger},
    }


def overview(ctx: Ctx) -> dict[str, Any]:
    """What needs doing for GST right now."""
    e = einvoices(ctx, days=45)
    last = svc.prev_period(svc.period_of(ctx.today))
    imports = gstr2b_periods(ctx)
    latest = imports[0]["period"] if imports else None
    risk = missing_in_2b(ctx, latest) if latest else []
    return {
        "einvoice": {"enabled": e["enabled"], "mode": e["mode"], "counts": e["counts"]},
        "returns": [r for r in returns(ctx, months=2) if r["status"] != "filed"],
        "last_period": last,
        "gstr2b": {
            "latest_period": latest,
            "counts": imports[0]["counts"] if imports else {},
            "at_risk_count": len(risk),
            "at_risk_itc": sum((r["itc"] for r in risk), Z),
        },
        "tds": {"fy_total": tds(ctx)["total"]},
    }
