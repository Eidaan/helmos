"""Read models for GST: e-invoices, GSTR-1, the purchase register, GSTR-2B, returns and TDS."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from sqlalchemy import select

from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, NotFound
from ..ledger import service as gl
from ..ledger.models import JournalEntry
from ..o2c.models import CreditNote, Customer, Item, Payment, SalesInvoice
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
    notes = ctx.session.execute(
        select(CreditNote, Customer, EInvoice)
        .join(Customer, Customer.id == CreditNote.customer_id)
        .outerjoin(EInvoice, EInvoice.credit_note_id == CreditNote.id)
        .where(CreditNote.date >= since, Customer.gstin.is_not(None), CreditNote.status.in_(("open", "applied")))
    ).all()
    out, counts = [], defaultdict(int)
    for cn, cust, e in notes:
        st = e.status if e else "not_prepared"
        counts[st] += 1
        if status and st != status:
            continue
        by = svc.report_by(ctx, cn.date)
        pending = st in ("not_prepared", "ready", "invalid")
        out.append(
            {
                "invoice_id": str(cn.id),
                "kind": "credit_note",
                "number": cn.number,
                "date": cn.date,
                "customer": cust.name,
                "customer_gstin": cust.gstin,
                "grand_total": cn.grand_total,
                "invoice_status": cn.status,
                "status": st,
                "errors": e.errors if e else [],
                "irn": e.irn if e else None,
                "ack_no": e.ack_no if e else None,
                "ack_at": e.ack_at if e else None,
                "report_by": by if pending else None,
                "days_left": (by - ctx.today).days if by and pending else None,
            }
        )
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
                "kind": inv.doc_kind,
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
                "cancel_until": (
                    e.ack_at + timedelta(hours=ctx.config.gst.einvoice.cancel_within_hours)
                    if e and st == "generated" and e.ack_at
                    else None
                ),
                "report_by": by if st in ("not_prepared", "ready", "invalid") else None,
                "days_left": (by - ctx.today).days if by and st in ("not_prepared", "ready", "invalid") else None,
            }
        )
    out.sort(key=lambda r: (r["date"], r["number"]), reverse=True)
    return {
        "enabled": svc.einvoice_on(ctx),
        "mode": ctx.config.gst.einvoice.mode,
        "report_within_days": ctx.config.gst.einvoice.report_within_days,
        "counts": dict(counts),
        "invoices": out,
    }


def einvoice_detail(ctx: Ctx, invoice_id: uuid.UUID) -> dict[str, Any]:
    """The e-invoice of an invoice, debit note or credit note, found by the document's id."""
    inv: SalesInvoice | CreditNote | None = ctx.session.get(SalesInvoice, invoice_id)
    kind = inv.doc_kind if isinstance(inv, SalesInvoice) else "credit_note"
    ref = None
    if inv is None:
        inv = ctx.session.get(CreditNote, invoice_id)
        if inv is None:
            raise NotFound("invoice not found")
        e = svc.einvoice_of_note(ctx, invoice_id)
        orig = ctx.session.get(SalesInvoice, inv.invoice_id)
        ref = {"id": str(orig.id), "number": orig.number, "date": orig.date} if orig else None
    else:
        e = svc.einvoice_of(ctx, invoice_id)
        if inv.against_invoice_id:
            orig = ctx.session.get(SalesInvoice, inv.against_invoice_id)
            ref = {"id": str(orig.id), "number": orig.number, "date": orig.date} if orig else None
    cust = ctx.session.get(Customer, inv.customer_id)
    can_cancel_until = None
    if e and e.status == "generated" and e.ack_at and kind != "credit_note":
        can_cancel_until = e.ack_at + timedelta(hours=ctx.config.gst.einvoice.cancel_within_hours)
    return {
        "invoice_id": str(inv.id),
        "kind": kind,
        "against": ref,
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


def _main_lines(inv: SalesInvoice, orig: SalesInvoice | None) -> dict[Decimal, Any]:
    """The biggest goods line at each GST rate: freight and packing are reported under its HSN."""
    main: dict[Decimal, Any] = {}
    for ln in list(inv.lines) or (list(orig.lines) if orig else []):
        if ln.gst_rate not in main or ln.taxable > main[ln.gst_rate].taxable:
            main[ln.gst_rate] = ln
    return main


def gstr1(ctx: Ctx, period: str) -> dict[str, Any]:
    """GSTR-1 for a month in the portal's JSON layout, with section totals and a ledger check.

    Invoices go to B2B, B2CL or B2CS. Debit notes and credit notes go to CDNR for registered
    customers, CDNUR when the original was a large inter-state B2C invoice, and are netted into
    B2CS otherwise, as the portal expects. Freight and packing charged on an invoice are part of
    the taxable value (section 15), so they sit in the same rows under the main goods' HSN.
    """
    _check_period(period)
    start, end = svc.bounds(period)
    co = ctx.config.company
    home = co.state_code
    threshold = ctx.config.gst.b2cl_threshold
    invs = list(
        ctx.session.execute(
            select(SalesInvoice)
            .where(SalesInvoice.date >= start, SalesInvoice.date <= end, SalesInvoice.status != "draft")
            .order_by(SalesInvoice.number)
        ).scalars()
    )
    notes = list(
        ctx.session.execute(
            select(CreditNote)
            .where(CreditNote.date >= start, CreditNote.date <= end, CreditNote.status.in_(("open", "applied")))
            .order_by(CreditNote.number)
        ).scalars()
    )
    custs = {c.id: c for c in ctx.session.execute(select(Customer)).scalars()}
    items = {i.id: i for i in ctx.session.execute(select(Item)).scalars()}
    orig_ids = {i.against_invoice_id for i in invs if i.against_invoice_id} | {n.invoice_id for n in notes}
    origs = (
        {o.id: o for o in ctx.session.execute(select(SalesInvoice).where(SalesInvoice.id.in_(orig_ids))).scalars()}
        if orig_ids
        else {}
    )
    live = [i for i in invs if i.status in svc.POSTED]
    b2b: dict[str, list[dict[str, Any]]] = defaultdict(list)
    b2cl: dict[str, list[dict[str, Any]]] = defaultdict(list)
    cdnr: dict[str, list[dict[str, Any]]] = defaultdict(list)
    cdnur: list[dict[str, Any]] = []
    b2cs: dict[tuple[str, str, Decimal], dict[str, Decimal]] = {}
    hsn: dict[str, dict[tuple[str, Decimal, str], dict[str, Any]]] = {"b2b": {}, "b2c": {}}
    totals: dict[str, dict[str, Any]] = {
        k: {"count": 0, "taxable": Z, "igst": Z, "cgst": Z, "sgst": Z} for k in ("b2b", "b2cl", "b2cs", "cdnr", "cdnur")
    }

    def rows(doc: Any, orig: SalesInvoice | None) -> list[dict[str, Any]]:
        """One row per goods line or charge: hsn, rate, unit, desc, qty and the tax split."""
        out = []
        for ln in doc.lines:
            it = items.get(ln.item_id)
            out.append(
                {
                    "hsn": ln.hsn,
                    "rate": ln.gst_rate,
                    "unit": ei.uqc(it.uom) if it else "OTH",
                    "desc": (it.name if it else ln.description)[:30],
                    "qty": ln.qty,
                    "txval": ln.taxable,
                    "iamt": ln.igst,
                    "camt": ln.cgst,
                    "samt": ln.sgst,
                }
            )
        charges = getattr(doc, "charges", None) or []
        if charges:
            main = _main_lines(doc, orig)
            for c in charges:
                ml = main.get(c.gst_rate)
                it = items.get(ml.item_id) if ml else None
                out.append(
                    {
                        "hsn": ml.hsn if ml else "",
                        "rate": c.gst_rate,
                        "unit": ei.uqc(it.uom) if it else "OTH",
                        "desc": (it.name if it else c.description or c.kind)[:30],
                        "qty": Z,
                        "txval": c.taxable,
                        "iamt": c.igst,
                        "camt": c.cgst,
                        "samt": c.sgst,
                    }
                )
        return out

    def itms(rs: list[dict[str, Any]], inter_only: bool = False) -> list[dict[str, Any]]:
        by_rate: dict[Decimal, dict[str, Decimal]] = {}
        for r in rs:
            v = by_rate.setdefault(r["rate"], {"txval": Z, "iamt": Z, "camt": Z, "samt": Z})
            for k in v:
                v[k] += r[k]
        out = []
        for n, (rate, v) in enumerate(sorted(by_rate.items()), start=1):
            det: dict[str, Any] = {"txval": _f(v["txval"]), "rt": float(rate), "iamt": _f(v["iamt"])}
            if not inter_only:
                det |= {"camt": _f(v["camt"]), "samt": _f(v["samt"])}
            det["csamt"] = 0.0
            out.append({"num": n, "itm_det": det})
        return out

    def add(sec: str, doc: Any, rs: list[dict[str, Any]], registered: bool, sign: int) -> None:
        t = totals[sec]
        t["count"] += 1
        t["taxable"] += sign * sum((r["txval"] for r in rs), Z)
        t["igst"] += sign * doc.igst
        t["cgst"] += sign * doc.cgst
        t["sgst"] += sign * doc.sgst
        bucket = hsn["b2b" if registered else "b2c"]
        for r in rs:
            h = bucket.setdefault(
                (r["hsn"], r["rate"], r["unit"]),
                {"desc": r["desc"], "qty": Z, "txval": Z, "iamt": Z, "camt": Z, "samt": Z},
            )
            for k in ("qty", "txval", "iamt", "camt", "samt"):
                h[k] += sign * r[k]

    def to_b2cs(inter: bool, pos: str, rs: list[dict[str, Any]], sign: int) -> None:
        for r in rs:
            agg = b2cs.setdefault(
                ("INTER" if inter else "INTRA", pos, r["rate"]), {"txval": Z, "iamt": Z, "camt": Z, "samt": Z}
            )
            for k in agg:
                agg[k] += sign * r[k]

    def large_b2c(inv: SalesInvoice) -> bool:
        return inv.place_of_supply != home and inv.grand_total > threshold

    def note_entry(doc: Any, ntty: str, rs: list[dict[str, Any]], registered: bool) -> dict[str, Any]:
        e: dict[str, Any] = {
            "ntty": ntty,
            "nt_num": doc.number,
            "nt_dt": doc.date.strftime("%d-%m-%Y"),
            "val": _f(doc.grand_total),
            "pos": doc.place_of_supply,
        }
        if registered:
            e |= {"rchrg": "N", "inv_typ": "R"}
        e["itms"] = itms(rs, inter_only=not registered)
        return e

    def note(doc: Any, ntty: str, orig: SalesInvoice | None) -> None:
        cust = custs[doc.customer_id]
        inter = doc.place_of_supply != home
        rs = rows(doc, orig)
        sign = -1 if ntty == "C" else 1
        if cust.gstin:
            cdnr[cust.gstin].append(note_entry(doc, ntty, rs, True))
            add("cdnr", doc, rs, True, sign)
        elif orig is not None and large_b2c(orig):
            cdnur.append({"typ": "B2CL"} | note_entry(doc, ntty, rs, False))
            add("cdnur", doc, rs, False, sign)
        else:
            to_b2cs(inter, doc.place_of_supply, rs, sign)
            add("b2cs", doc, rs, False, sign)
            totals["b2cs"]["count"] -= 1  # a note adjusts the B2CS rows, it is not a supply of its own

    for inv in live:
        orig = origs.get(inv.against_invoice_id) if inv.against_invoice_id else None
        if inv.doc_kind == "debit_note":
            note(inv, "D", orig)
            continue
        cust = custs[inv.customer_id]
        inter = inv.place_of_supply != home
        rs = rows(inv, None)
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
                    "itms": itms(rs),
                }
            )
        elif large_b2c(inv):
            sec = "b2cl"
            b2cl[inv.place_of_supply].append(
                {
                    "inum": inv.number,
                    "idt": inv.date.strftime("%d-%m-%Y"),
                    "val": _f(inv.grand_total),
                    "itms": itms(rs, inter_only=True),
                }
            )
        else:
            sec = "b2cs"
            to_b2cs(inter, inv.place_of_supply, rs, 1)
        add(sec, inv, rs, bool(cust.gstin), 1)
    for cn in notes:
        note(cn, "C", origs.get(cn.invoice_id))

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
            if v["txval"] or v["qty"]
        ]

    def series(numbers: list[tuple[str, bool]]) -> dict[str, Any] | None:
        if not numbers:
            return None
        nums = sorted(n for n, _ in numbers)
        cancelled = sum(1 for _, c in numbers if c)
        return {
            "num": 1,
            "from": nums[0],
            "to": nums[-1],
            "totnum": len(nums),
            "cancel": cancelled,
            "net_issue": len(nums) - cancelled,
        }

    numbered = [i for i in invs if not i.number.startswith("DRAFT-")]
    doc_types = [
        (
            1,
            "Invoices for outward supply",
            [(i.number, i.status == "cancelled") for i in numbered if i.doc_kind == "invoice"],
        ),
        (4, "Debit Note", [(i.number, i.status == "cancelled") for i in numbered if i.doc_kind == "debit_note"]),
        (5, "Credit Note", [(n.number, False) for n in notes]),
    ]
    doc_det = []
    for num, typ, nums in doc_types:
        s = series(nums)
        if s:
            doc_det.append({"doc_num": num, "doc_typ": typ, "docs": [s]})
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
            if v["txval"]
        ],
        "cdnr": [{"ctin": g, "nt": v} for g, v in sorted(cdnr.items())],
        "cdnur": cdnur,
        "hsn": {"hsn_b2b": hsn_rows(hsn["b2b"]), "hsn_b2c": hsn_rows(hsn["b2c"])},
        "doc_issue": {"doc_det": doc_det},
    }
    tax = sum((inv.igst + inv.cgst + inv.sgst for inv in live), Z) - sum((n.igst + n.cgst + n.sgst for n in notes), Z)
    m = ctx.config.coa.mapping
    out_codes = [m[f"{h}_out"] for h in OUT_HEADS]
    ledger = -sum(
        (
            v
            for st in ("invoice", "credit_note")
            for v in gl.balances(ctx, start=start, end=end, codes=out_codes, source_type=st).values()
        ),
        Z,
    )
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
    invoice_docs = next((d["docs"][0] for d in doc_det if d["doc_num"] == 1), None)
    return {
        "period": period,
        "due_on": svc.due_date(ctx, "gstr1", period),
        "filed": {"on": filed.filed_on, "arn": filed.arn} if filed else None,
        "sections": totals,
        "hsn_rows": len(payload["hsn"]["hsn_b2b"]) + len(payload["hsn"]["hsn_b2c"]),
        "documents": invoice_docs,
        "notes": {"credit": len(notes), "debit": sum(1 for i in live if i.doc_kind == "debit_note")},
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


# ------------------------------------------------------------------ GSTR-3B


def _heads() -> dict[str, Decimal]:
    return {"txval": Z, "iamt": Z, "camt": Z, "samt": Z, "csamt": Z}


def _add(row: dict[str, Decimal], ln: Any, sign: int = 1) -> None:
    row["txval"] += sign * ln.taxable
    row["iamt"] += sign * ln.igst
    row["camt"] += sign * ln.cgst
    row["samt"] += sign * ln.sgst


def gstr3b(ctx: Ctx, period: str) -> dict[str, Any]:
    """GSTR-3B for a month: outward and reverse-charge supplies (3.1), inter-state supplies to
    unregistered buyers (3.2), input tax credit (4) and how the tax is paid (6.1).

    Supplies come from posted invoices, debit notes and credit notes of the month, line by line,
    so a 0% line lands in nil rated (3.1(c)). Credit comes from the purchase register: reverse
    charge in 4A(3), the rest in 4A(5), and credit that section 17(5) blocks is shown in 4A and
    reversed in 4B(1). Payment follows the books: once the month is paid, 6.1 shows the entry.
    """
    from ..gl.commands import SETTLEMENT, gst_position, rcm_due

    _check_period(period)
    start, end = svc.bounds(period)
    home = ctx.config.company.state_code
    custs = {c.id: c for c in ctx.session.execute(select(Customer)).scalars()}
    invs = ctx.session.execute(
        select(SalesInvoice).where(
            SalesInvoice.date >= start, SalesInvoice.date <= end, SalesInvoice.status.in_(svc.POSTED)
        )
    ).scalars()
    notes = ctx.session.execute(
        select(CreditNote).where(
            CreditNote.date >= start, CreditNote.date <= end, CreditNote.status.in_(("open", "applied"))
        )
    ).scalars()
    osup, nil = _heads(), _heads()
    unreg: dict[str, dict[str, Decimal]] = defaultdict(lambda: {"txval": Z, "iamt": Z})
    docs = 0

    def take(doc: Any, sign: int) -> None:
        cust = custs.get(doc.customer_id)
        for ln in [*doc.lines, *getattr(doc, "charges", [])]:
            _add(nil if ln.gst_rate == 0 else osup, ln, sign)
            if cust and not cust.gstin and doc.place_of_supply != home and ln.gst_rate:
                u = unreg[doc.place_of_supply]
                u["txval"] += sign * ln.taxable
                u["iamt"] += sign * ln.igst

    for inv in invs:
        take(inv, 1)
        docs += 1
    for cn in notes:
        take(cn, -1)
        docs += 1
    reg: list[Any] = list(
        ctx.session.execute(
            select(InwardInvoice).where(InwardInvoice.date >= start, InwardInvoice.date <= end)
        ).scalars()
    )
    # Reverse-charge bills from suppliers without a GSTIN are not in the register: take them from
    # the bills themselves (unregistered legal or transport services, for instance).
    from ..p2p.models import PurchaseBill, Supplier

    unreg_rcm = ctx.session.execute(
        select(PurchaseBill)
        .join(Supplier, Supplier.id == PurchaseBill.supplier_id)
        .where(
            PurchaseBill.reverse_charge.is_(True),
            PurchaseBill.status.in_(("unpaid", "partly_paid", "paid")),
            PurchaseBill.supplier_invoice_date >= start,
            PurchaseBill.supplier_invoice_date <= end,
            Supplier.gstin.is_(None),
        )
    ).scalars()
    for b in unreg_rcm:
        reg.append(
            SimpleNamespace(
                taxable=b.subtotal,
                igst=b.igst,
                cgst=b.cgst,
                sgst=b.sgst,
                cess=Z,
                reverse_charge=True,
                itc_eligible=b.itc_eligible,
            )
        )
    rev, itc_rcm, itc_oth, blocked = _heads(), _heads(), _heads(), _heads()
    for r in reg:
        if r.reverse_charge:
            rev["txval"] += r.taxable
        bucket = itc_rcm if r.reverse_charge else itc_oth
        for row in (bucket, *([blocked] if not r.itc_eligible else []), *([rev] if r.reverse_charge else [])):
            row["iamt"] += r.igst
            row["camt"] += r.cgst
            row["samt"] += r.sgst
            row["csamt"] += r.cess
    for row in (itc_rcm, itc_oth):
        row.pop("txval")
    blocked.pop("txval")
    net = {k: itc_rcm[k] + itc_oth[k] - blocked[k] for k in itc_rcm}

    paid = ctx.session.execute(
        select(JournalEntry).where(
            JournalEntry.source_type == SETTLEMENT,
            JournalEntry.source_id == f"gst:{end.isoformat()}",
            JournalEntry.reverses_id.is_(None),
        )
    ).scalar_one_or_none()
    m = ctx.config.coa.mapping
    heads = {"igst": "iamt", "cgst": "camt", "sgst": "samt"}
    if paid is not None:
        lines = list(paid.lines)

        def amt(code: str, side: str) -> Decimal:
            return sum((getattr(ln, side) for ln in lines if ln.account_code == code), Z)

        credit_codes = {m[f"{h}_in"] for h in heads if f"{h}_in" in m}
        bank = sum((ln.credit for ln in lines if ln.account_code not in credit_codes), Z)
        payment = {
            "status": "paid",
            "entry": {"id": str(paid.id), "number": paid.number, "date": paid.date},
            "tax": {h: amt(m[f"{h}_out"], "debit") for h in heads},
            "itc_used": {h: amt(m[f"{h}_in"], "credit") for h in heads},
            "reverse_charge_cash": amt(m["rcm_payable"], "debit") if "rcm_payable" in m else Z,
            "cash": bank,
        }
    else:
        pos = gst_position(ctx, end)
        rcm = rcm_due(ctx, end)
        payment = {
            "status": "due",
            "entry": None,
            "tax": pos.liability,
            "itc_used": pos.credit_used,
            "reverse_charge_cash": rcm,
            "cash": pos.cash_total + rcm,
            "carry_forward": pos.carry_forward,
            # What the ledger holds at month end; differs from table 4 when a bill is booked late.
            "credit_in_books": pos.credit,
        }

    # Table 6.1: for each tax head, how much each credit head paid and what was left for cash.
    # Replaying the set-off on the credit actually used gives the same split the payment made.
    from ..gl.gst import set_off

    so = set_off(
        {h: Decimal(str(payment["tax"].get(h, Z))) for h in heads},
        {h: Decimal(str(payment["itc_used"].get(h, Z))) for h in heads},
    )
    payment["rows"] = [
        {
            "head": t,
            "payable": so.liability[t],
            "by": {src: so.used.get((src, t), Z) for src in heads},
            "cash": so.cash[t],
        }
        for t in heads
    ]

    def j(row: dict[str, Decimal]) -> dict[str, float]:
        return {k: _f(v) for k, v in row.items()}

    filed = ctx.session.execute(
        select(GstReturn).where(GstReturn.kind == "gstr3b", GstReturn.period == period)
    ).scalar_one_or_none()
    co = ctx.config.company
    portal = {
        "gstin": co.gstin,
        "ret_period": svc.fp(period),
        "sup_details": {
            "osup_det": j(osup),
            "osup_zero": j({"txval": Z, "iamt": Z, "csamt": Z}),
            "osup_nil_exmp": {"txval": _f(nil["txval"])},
            "isup_rev": j(rev),
            "osup_nongst": {"txval": 0.0},
        },
        "inter_sup": {
            "unreg_details": [
                {"pos": pos_, "txval": _f(v["txval"]), "iamt": _f(v["iamt"])} for pos_, v in sorted(unreg.items())
            ],
            "comp_details": [],
            "uin_details": [],
        },
        "itc_elg": {
            "itc_avl": [
                {"ty": "IMPG", **j({"iamt": Z, "camt": Z, "samt": Z, "csamt": Z})},
                {"ty": "IMPS", **j({"iamt": Z, "camt": Z, "samt": Z, "csamt": Z})},
                {"ty": "ISRC", **j(itc_rcm)},
                {"ty": "ISD", **j({"iamt": Z, "camt": Z, "samt": Z, "csamt": Z})},
                {"ty": "OTH", **j(itc_oth)},
            ],
            "itc_rev": [{"ty": "RUL", **j(blocked)}, {"ty": "OTH", **j({"iamt": Z, "camt": Z, "samt": Z, "csamt": Z})}],
            "itc_net": j(net),
            "itc_inelg": [{"ty": "RUL", **j({"iamt": Z, "camt": Z, "samt": Z, "csamt": Z})}],
        },
    }
    return {
        "period": period,
        "due_on": svc.due_date(ctx, "gstr3b", period),
        "filed": {"on": filed.filed_on, "arn": filed.arn} if filed else None,
        "documents": docs,
        "outward": osup,
        "nil_rated": nil["txval"],
        "reverse_charge_inward": rev,
        "unregistered_inter_state": [{"pos": k, **v} for k, v in sorted(unreg.items())],
        "itc": {"reverse_charge": itc_rcm, "other": itc_oth, "reversed": blocked, "net": net},
        "payment": payment,
        "json": portal,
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
