"""GST commands.

E-invoice lifecycle: (none) -> ready | invalid -> generated -> cancelled. Preparing builds the
IRP payload and checks it; it changes nothing outside Helmos, so agents may do it on their own.
Reporting (``gst.generate_irn``) is the step the IRP sees, so it is a commit-stage command.

The purchase register and GSTR-2B reconciliation never post to the ledger: the bills are
booked where they are paid (and later by purchasing). They decide how much input tax credit is
safe to claim.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import select

from ...kernel.commands import command
from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState, NotFound
from ..ledger.models import JournalEntry
from ..o2c.gst import valid_gstin
from ..o2c.models import CreditNote, Customer, SalesInvoice
from . import einvoice as ei
from . import recon
from . import schemas as S
from . import service as svc
from .models import EInvoice, Gstr2bImport, Gstr2bLine, GstReturn, InwardInvoice

Z = Decimal("0")
CANCEL_CODES = {"duplicate": "1", "data_entry_mistake": "2", "order_cancelled": "3", "other": "4"}


def _invoice(ctx: Ctx, invoice_id: uuid.UUID) -> SalesInvoice:
    inv = ctx.session.execute(select(SalesInvoice).where(SalesInvoice.id == invoice_id)).scalar_one_or_none()
    if inv is None:
        raise NotFound("invoice not found")
    return inv


def _require_einvoice(ctx: Ctx) -> None:
    if not svc.einvoice_on(ctx):
        raise InvalidState("e-invoicing is off for this company; turn it on in the GST settings")


def _prepare(ctx: Ctx, inv: SalesInvoice) -> EInvoice:
    if inv.status not in svc.POSTED:
        raise InvalidState(f"invoice {inv.number} is {inv.status}; only posted invoices are e-invoiced")
    cust = ctx.session.get(Customer, inv.customer_id)
    if cust is None or not cust.gstin:
        raise InvalidState(
            f"{cust.name if cust else 'the customer'} is not GST registered; e-invoices are for B2B sales"
        )
    e = svc.einvoice_of(ctx, inv.id, lock=True)
    if e is not None and e.status in ("generated", "cancelled"):
        raise InvalidState(f"the e-invoice for {inv.number} is already {e.status}")
    payload, errors = svc.build_for(ctx, inv)
    if e is None:
        e = EInvoice(tenant_id=ctx.tenant_id, invoice_id=inv.id, prepared_by=ctx.actor.key)
        ctx.session.add(e)
    e.payload, e.errors = payload, errors
    e.status = "invalid" if errors else "ready"
    e.mode = ctx.config.gst.einvoice.mode
    ctx.session.flush()
    return e


def _e_result(inv: SalesInvoice, e: EInvoice) -> dict[str, Any]:
    out: dict[str, Any] = {"id": str(e.id), "number": inv.number, "status": e.status}
    if e.errors:
        out["errors"] = e.errors
    if e.irn:
        out |= {"irn": e.irn, "ack_no": e.ack_no, "ack_at": e.ack_at.isoformat() if e.ack_at else None}
    return out


@command("gst.prepare_einvoice", stage="draft", doc_type="invoice")
def prepare_einvoice(ctx: Ctx, inp: S.InvoiceRef) -> dict[str, Any]:
    """Build the IRP e-invoice JSON for a posted B2B invoice and check it. Nothing is sent."""
    _require_einvoice(ctx)
    inv = _invoice(ctx, inp.invoice_id)
    return _e_result(inv, _prepare(ctx, inv))


def _inv_title(verb: str) -> Any:
    def title(ctx: Ctx, inp: S.InvoiceRef) -> str:
        inv = ctx.session.get(SalesInvoice, inp.invoice_id)
        return f"{verb} {inv.number}" if inv else verb

    return title


def _inv_total(ctx: Ctx, inp: S.InvoiceRef) -> Decimal | None:
    inv = ctx.session.get(SalesInvoice, inp.invoice_id)
    return inv.grand_total if inv else None


@command(
    "gst.generate_irn",
    stage="commit",
    effect="external",
    doc_type="invoice",
    amount=_inv_total,
    title=_inv_title("Get the e-invoice number for"),
)
def generate_irn(ctx: Ctx, inp: S.InvoiceRef) -> dict[str, Any]:
    """Report an invoice to the Invoice Registration Portal and record its IRN (sandbox: simulated)."""
    _require_einvoice(ctx)
    cfg = ctx.config.gst.einvoice
    if cfg.mode != "sandbox":
        raise InvalidState("the live IRP connection is not set up yet; e-invoices work in sandbox mode only")
    inv = _invoice(ctx, inp.invoice_id)
    e = _prepare(ctx, inv)
    if e.status == "invalid":
        raise InvalidState(f"the e-invoice for {inv.number} has problems: " + "; ".join(e.errors))
    deadline = svc.report_by(ctx, inv.date)
    if deadline is not None and ctx.today > deadline:
        raise InvalidState(
            f"the IRP takes invoices only within {cfg.report_within_days} days of their date; "
            f"{inv.number} was due by {deadline.isoformat()}"
        )
    _issue(ctx, e, inv.number, inv.date)
    return _e_result(inv, e) | {"mode": e.mode}


def _issue(ctx: Ctx, e: EInvoice, number: str, on: date) -> None:
    """Give a checked e-invoice its IRN and simulated acknowledgement (sandbox)."""
    co = ctx.config.company
    assert co.gstin is not None
    typ = e.payload["DocDtls"]["Typ"]
    e.irn = ei.irn(co.gstin, ei.fy_label(on, co.fiscal_year_start_month), typ, number)
    if ctx.session.execute(select(EInvoice.id).where(EInvoice.irn == e.irn, EInvoice.id != e.id)).first():
        raise InvalidState(f"IRN for {number} already exists: a duplicate document number")
    e.ack_no = ei.sandbox_ack_no(e.irn)
    e.ack_at = ctx.now
    e.qr_data = ei.qr_data(e.payload, e.irn, ctx.now)
    e.status = "generated"
    ctx.session.flush()


@command(
    "gst.cancel_einvoice",
    stage="commit",
    effect="destructive",
    doc_type="invoice",
    amount=_inv_total,
    title=_inv_title("Cancel the IRN of"),
)
def cancel_einvoice(ctx: Ctx, inp: S.CancelEInvoice) -> dict[str, Any]:
    """Cancel an e-invoice's IRN. The IRP allows this only within 24 hours of reporting."""
    _require_einvoice(ctx)
    inv = _invoice(ctx, inp.invoice_id)
    e = svc.einvoice_of(ctx, inv.id, lock=True)
    if e is None or e.status != "generated":
        raise InvalidState(f"{inv.number} has no IRN to cancel")
    hours = ctx.config.gst.einvoice.cancel_within_hours
    assert e.ack_at is not None
    if (ctx.now - e.ack_at).total_seconds() > hours * 3600:
        raise InvalidState(
            f"the IRN of {inv.number} is more than {hours} hours old and can no longer be cancelled; "
            "issue a credit note instead"
        )
    e.status = "cancelled"
    e.cancelled_at = ctx.now
    e.cancel_reason = f"{CANCEL_CODES[inp.reason]}: {inp.remark}"
    return _e_result(inv, e)


# ------------------------------------------------------------------ credit notes


def _note(ctx: Ctx, credit_note_id: uuid.UUID) -> CreditNote:
    cn = ctx.session.execute(select(CreditNote).where(CreditNote.id == credit_note_id)).scalar_one_or_none()
    if cn is None:
        raise NotFound("credit note not found")
    return cn


def _prepare_note(ctx: Ctx, cn: CreditNote) -> EInvoice:
    if cn.status not in ("open", "applied"):
        raise InvalidState(f"credit note {cn.number} is {cn.status}; only posted credit notes are e-invoiced")
    cust = ctx.session.get(Customer, cn.customer_id)
    if cust is None or not cust.gstin:
        raise InvalidState(
            f"{cust.name if cust else 'the customer'} is not GST registered; e-invoices are for B2B documents"
        )
    e = svc.einvoice_of_note(ctx, cn.id, lock=True)
    if e is not None and e.status in ("generated", "cancelled"):
        raise InvalidState(f"the e-invoice for {cn.number} is already {e.status}")
    payload, errors = svc.build_for_note(ctx, cn)
    if e is None:
        e = EInvoice(tenant_id=ctx.tenant_id, credit_note_id=cn.id, prepared_by=ctx.actor.key)
        ctx.session.add(e)
    e.payload, e.errors = payload, errors
    e.status = "invalid" if errors else "ready"
    e.mode = ctx.config.gst.einvoice.mode
    ctx.session.flush()
    return e


def _note_result(cn: CreditNote, e: EInvoice) -> dict[str, Any]:
    out: dict[str, Any] = {"id": str(e.id), "number": cn.number, "status": e.status}
    if e.errors:
        out["errors"] = e.errors
    if e.irn:
        out |= {"irn": e.irn, "ack_no": e.ack_no, "ack_at": e.ack_at.isoformat() if e.ack_at else None}
    return out


@command("gst.prepare_credit_note_einvoice", stage="draft", doc_type="credit_note")
def prepare_credit_note_einvoice(ctx: Ctx, inp: S.CreditNoteRef) -> dict[str, Any]:
    """Build the IRP e-invoice JSON (type CRN) for a posted credit note to a registered buyer and check it."""
    _require_einvoice(ctx)
    cn = _note(ctx, inp.credit_note_id)
    return _note_result(cn, _prepare_note(ctx, cn))


def _note_title(ctx: Ctx, inp: S.CreditNoteRef) -> str:
    cn = ctx.session.get(CreditNote, inp.credit_note_id)
    return f"Get the e-invoice number for credit note {cn.number}" if cn else "Get a credit note's e-invoice number"


@command(
    "gst.generate_credit_note_irn",
    stage="commit",
    effect="external",
    doc_type="credit_note",
    amount=lambda ctx, inp: cn.grand_total if (cn := ctx.session.get(CreditNote, inp.credit_note_id)) else None,
    title=_note_title,
)
def generate_credit_note_irn(ctx: Ctx, inp: S.CreditNoteRef) -> dict[str, Any]:
    """Report a credit note to the Invoice Registration Portal and record its IRN (sandbox: simulated).

    A posted credit note cannot be cancelled in Helmos, so its IRN is not cancelled either: a
    wrong note is corrected with a debit note.
    """
    _require_einvoice(ctx)
    cfg = ctx.config.gst.einvoice
    if cfg.mode != "sandbox":
        raise InvalidState("the live IRP connection is not set up yet; e-invoices work in sandbox mode only")
    cn = _note(ctx, inp.credit_note_id)
    e = _prepare_note(ctx, cn)
    if e.status == "invalid":
        raise InvalidState(f"the e-invoice for {cn.number} has problems: " + "; ".join(e.errors))
    deadline = svc.report_by(ctx, cn.date)
    if deadline is not None and ctx.today > deadline:
        raise InvalidState(
            f"the IRP takes documents only within {cfg.report_within_days} days of their date; "
            f"{cn.number} was due by {deadline.isoformat()}"
        )
    _issue(ctx, e, cn.number, cn.date)
    return _note_result(cn, e) | {"mode": e.mode}


# ------------------------------------------------------------------ purchase register


def _inward_title(ctx: Ctx, inp: S.RecordInwardInvoice) -> str:
    return f"Add {inp.supplier_name} invoice {inp.number} to the purchase register"


@command(
    "gst.record_inward_invoice",
    stage="commit",
    doc_type="inward_invoice",
    amount=lambda ctx, inp: inp.taxable + inp.igst + inp.cgst + inp.sgst + inp.cess,
    title=_inward_title,
)
def record_inward_invoice(ctx: Ctx, inp: S.RecordInwardInvoice) -> dict[str, Any]:
    """Add a supplier's tax invoice to the purchase register, where GSTR-2B is matched against it."""
    if inp.date > ctx.today:
        raise InvalidInput("the invoice date is in the future")
    co = ctx.config.company
    if co.gstin and inp.supplier_gstin == co.gstin:
        raise InvalidInput("that is this company's own GSTIN")
    pos = inp.place_of_supply or co.state_code
    intra = inp.supplier_gstin[:2] == pos
    if intra and inp.igst > 0:
        raise InvalidInput("the supplier is in the same state as the place of supply; expected CGST and SGST")
    if not intra and (inp.cgst > 0 or inp.sgst > 0):
        raise InvalidInput("the supplier is in another state; expected IGST")
    key = recon.number_key(inp.number)
    if not key:
        raise InvalidInput("the invoice number has no letters or digits")
    clash = ctx.session.execute(
        select(InwardInvoice.number).where(
            InwardInvoice.supplier_gstin == inp.supplier_gstin, InwardInvoice.number_key == key
        )
    ).scalar_one_or_none()
    if clash:
        raise InvalidState(f"invoice {clash} from {inp.supplier_gstin} is already in the register")
    je_id = None
    if inp.journal_entry:
        je_id = ctx.session.execute(
            select(JournalEntry.id).where(JournalEntry.number == inp.journal_entry)
        ).scalar_one_or_none()
        if je_id is None:
            raise NotFound(f"journal entry {inp.journal_entry} not found")
    total = inp.taxable + inp.igst + inp.cgst + inp.sgst + inp.cess
    row = InwardInvoice(
        tenant_id=ctx.tenant_id,
        supplier_gstin=inp.supplier_gstin,
        supplier_name=inp.supplier_name,
        number=inp.number,
        number_key=key,
        date=inp.date,
        place_of_supply=pos,
        taxable=inp.taxable,
        igst=inp.igst,
        cgst=inp.cgst,
        sgst=inp.sgst,
        cess=inp.cess,
        total=total,
        reverse_charge=inp.reverse_charge,
        itc_eligible=inp.itc_eligible,
        reference=inp.reference,
        journal_entry_id=je_id,
        notes=inp.notes,
        created_by=ctx.actor.key,
    )
    ctx.session.add(row)
    ctx.session.flush()
    return {"id": str(row.id), "number": row.number, "status": "recorded", "total": str(total)}


# ------------------------------------------------------------------ GSTR-2B


def _dec(v: Any) -> Decimal:
    try:
        return Decimal(str(v if v not in (None, "") else 0)).quantize(Decimal("0.01"))
    except InvalidOperation as exc:
        raise InvalidInput(f"not a number in the 2B file: {v!r}") from exc


def _date(v: Any) -> date:
    try:
        return datetime.strptime(str(v), "%d-%m-%Y").date()
    except ValueError as exc:
        raise InvalidInput(f"not a dd-mm-yyyy date in the 2B file: {v!r}") from exc


def parse_2b(raw: dict[str, Any]) -> tuple[str, str, date | None, list[dict[str, Any]]]:
    """GSTIN, period (YYYY-MM), generation date and B2B invoices from the portal's GSTR-2B JSON."""
    d = raw.get("data", raw)
    if not isinstance(d, dict):
        raise InvalidInput("this does not look like a GSTR-2B file")
    gstin = str(d.get("gstin", "")).upper()
    prd = str(d.get("rtnprd", ""))
    if len(prd) != 6 or not prd.isdigit() or not 1 <= int(prd[:2]) <= 12:
        raise InvalidInput("the 2B file has no return period (rtnprd as MMYYYY)")
    period = f"{prd[2:]}-{prd[:2]}"
    gen = _date(d["gendt"]) if d.get("gendt") else None
    rows: list[dict[str, Any]] = []
    for sup in (d.get("docdata") or {}).get("b2b") or []:
        ctin = str(sup.get("ctin", "")).upper()
        if not valid_gstin(ctin):
            raise InvalidInput(f"supplier GSTIN {ctin!r} in the 2B file is not valid")
        filed = _date(sup["supfildt"]) if sup.get("supfildt") else None
        for inv in sup.get("inv") or []:
            items = inv.get("items") or []

            def head(k: str, inv: dict[str, Any] = inv, items: list[dict[str, Any]] = items) -> Decimal:
                if k in inv:
                    return _dec(inv[k])
                return sum((_dec(i.get(k)) for i in items), Decimal("0"))

            if not inv.get("inum"):
                raise InvalidInput(f"an invoice from {ctin} has no number")
            row = {
                "gstin": ctin,
                "name": str(sup.get("trdnm", ""))[:200],
                "number": str(inv["inum"])[:40],
                "date": _date(inv.get("dt")),
                "taxable": head("txval"),
                "igst": head("igst"),
                "cgst": head("cgst"),
                "sgst": head("sgst"),
                "cess": head("cess"),
                "reverse_charge": str(inv.get("rev", "N")).upper() == "Y",
                "itc_available": str(inv.get("itcavl", "Y")).upper() != "N",
                "itc_reason": str(inv.get("rsn", ""))[:40],
                "filed_on": filed,
            }
            row["total"] = (
                _dec(inv["val"])
                if inv.get("val") not in (None, "")
                else (row["taxable"] + row["igst"] + row["cgst"] + row["sgst"] + row["cess"])
            )
            rows.append(row)
    if len(rows) > 10000:
        raise InvalidInput("the 2B file has more than 10,000 invoices; split it by supplier")
    return gstin, period, gen, rows


def _linked_elsewhere(ctx: Ctx, period: str) -> set[uuid.UUID]:
    """Register invoices already matched by the latest import of another period."""
    latest: dict[str, uuid.UUID] = {}
    for imp_id, prd in ctx.session.execute(
        select(Gstr2bImport.id, Gstr2bImport.period).order_by(Gstr2bImport.created_at)
    ).all():
        latest[prd] = imp_id
    others = [i for p, i in latest.items() if p != period]
    if not others:
        return set()
    return set(
        ctx.session.execute(
            select(Gstr2bLine.inward_id).where(Gstr2bLine.import_id.in_(others), Gstr2bLine.inward_id.is_not(None))
        ).scalars()
    )


def summarize(lines: list[Gstr2bLine]) -> dict[str, Any]:
    counts: dict[str, int] = {}
    itc = Z
    for ln in lines:
        counts[ln.status] = counts.get(ln.status, 0) + 1
        if ln.itc_available and not ln.reverse_charge:
            itc += ln.igst + ln.cgst + ln.sgst + ln.cess
    return {"lines": len(lines), "counts": counts, "itc_available": str(itc)}


@command("gst.import_gstr2b", stage="draft", doc_type="gstr2b")
def import_gstr2b(ctx: Ctx, inp: S.ImportGstr2b) -> dict[str, Any]:
    """Load a GSTR-2B statement and match it against the purchase register."""
    gstin, period, gen, rows = parse_2b(inp.data)
    co = ctx.config.company
    if co.gstin and gstin and gstin != co.gstin:
        raise InvalidInput(f"this 2B is for GSTIN {gstin}, not this company's {co.gstin}")
    previous = ctx.session.execute(
        select(Gstr2bImport).where(Gstr2bImport.period == period).order_by(Gstr2bImport.created_at.desc()).limit(1)
    ).scalar_one_or_none()
    kept: dict[tuple[str, str], Gstr2bLine] = {}
    if previous is not None:  # decisions a person made on the last import of this period carry over
        kept = {(ln.supplier_gstin, ln.number_key): ln for ln in previous.lines if ln.resolved_by}
    skip = _linked_elsewhere(ctx, period)
    register = [
        recon.Doc(r.id, r.supplier_gstin, r.number, r.date, r.taxable, r.igst, r.cgst, r.sgst, r.cess)
        for r in ctx.session.execute(select(InwardInvoice)).scalars()
        if r.id not in skip
    ]
    docs = [
        recon.Doc(
            None,
            r["gstin"],
            r["number"],
            r["date"],
            r["taxable"],
            r["igst"],
            r["cgst"],
            r["sgst"],
            r["cess"],
            r["itc_available"],
        )
        for r in rows
    ]
    results = recon.match(docs, register, ctx.config.gst.recon_tolerance)
    imp = Gstr2bImport(
        tenant_id=ctx.tenant_id,
        period=period,
        gstin=gstin or (co.gstin or ""),
        generated_on=gen,
        file_name=inp.file_name,
        imported_by=ctx.actor.key,
    )
    for n, (r, res) in enumerate(zip(rows, results, strict=True), start=1):
        key = recon.number_key(r["number"])
        ln = Gstr2bLine(
            tenant_id=ctx.tenant_id,
            line_no=n,
            supplier_gstin=r["gstin"],
            supplier_name=r["name"],
            number=r["number"],
            number_key=key,
            date=r["date"],
            taxable=r["taxable"],
            igst=r["igst"],
            cgst=r["cgst"],
            sgst=r["sgst"],
            cess=r["cess"],
            total=r["total"],
            reverse_charge=r["reverse_charge"],
            itc_available=r["itc_available"],
            itc_reason=r["itc_reason"],
            supplier_filed_on=r["filed_on"],
            status=res.status,
            inward_id=res.inward_id,
            diff=res.diff,
        )
        old = kept.get((r["gstin"], key))
        if old is not None and old.status in ("accepted", "ignored", "matched", "mismatch"):
            ln.status, ln.note, ln.resolved_by = old.status, old.note, old.resolved_by
            ln.inward_id = old.inward_id or ln.inward_id
        imp.lines.append(ln)
    ctx.session.add(imp)
    ctx.session.flush()
    imp.summary = summarize(imp.lines)
    return {"id": str(imp.id), "number": period, "status": "imported", **imp.summary}


def _line(ctx: Ctx, line_id: uuid.UUID) -> Gstr2bLine:
    ln = ctx.session.execute(select(Gstr2bLine).where(Gstr2bLine.id == line_id).with_for_update()).scalar_one_or_none()
    if ln is None:
        raise NotFound("2B line not found")
    return ln


def _resolve_vars(ctx: Ctx, inp: S.Resolve2bLine) -> dict[str, Any]:
    ln = ctx.session.get(Gstr2bLine, inp.line_id)
    gap = Z
    if ln is not None:
        for v in (ln.diff or {}).values():
            if isinstance(v, dict) and "difference" in v:
                gap = max(gap, abs(Decimal(v["difference"])))
    return {"action": inp.action, "difference": gap, "itc": (ln.igst + ln.cgst + ln.sgst) if ln else Z}


def _resolve_title(ctx: Ctx, inp: S.Resolve2bLine) -> str:
    ln = ctx.session.get(Gstr2bLine, inp.line_id)
    what = f"{ln.supplier_name or ln.supplier_gstin} invoice {ln.number}" if ln else "2B line"
    verb = {"link": "Match", "accept_difference": "Accept the difference on", "ignore": "Set aside"}[inp.action]
    return f"{verb} {what}"


@command(
    "gst.resolve_2b_line",
    stage="commit",
    doc_type="gstr2b_line",
    rule_vars=_resolve_vars,
    title=_resolve_title,
)
def resolve_2b_line(ctx: Ctx, inp: S.Resolve2bLine) -> dict[str, Any]:
    """Settle a 2B line: link it to a register invoice, accept a difference, or set it aside."""
    ln = _line(ctx, inp.line_id)
    if inp.action == "link":
        target = inp.inward_id or ln.inward_id
        if target is None:
            raise InvalidInput("say which register invoice to link")
        inward = ctx.session.get(InwardInvoice, target)
        if inward is None:
            raise NotFound("register invoice not found")
        if inward.supplier_gstin != ln.supplier_gstin:
            raise InvalidInput("that register invoice is from another supplier")
        taken = ctx.session.execute(
            select(Gstr2bLine.number).where(
                Gstr2bLine.import_id == ln.import_id, Gstr2bLine.inward_id == inward.id, Gstr2bLine.id != ln.id
            )
        ).scalar_one_or_none()
        if taken:
            raise InvalidState(f"{inward.number} is already matched to 2B invoice {taken}")
        portal = recon.Doc(None, ln.supplier_gstin, ln.number, ln.date, ln.taxable, ln.igst, ln.cgst, ln.sgst, ln.cess)
        books = recon.Doc(
            inward.id,
            inward.supplier_gstin,
            inward.number,
            inward.date,
            inward.taxable,
            inward.igst,
            inward.cgst,
            inward.sgst,
            inward.cess,
        )
        ln.inward_id = inward.id
        ln.diff = recon.compare(portal, books, ctx.config.gst.recon_tolerance)
        ln.status = "mismatch" if ln.diff else ("matched" if ln.itc_available else "itc_not_available")
    elif inp.action == "accept_difference":
        if ln.status != "mismatch":
            raise InvalidState(f"this line is {ln.status}, not a mismatch")
        ln.status = "accepted"
    else:
        if ln.status in ("matched", "accepted"):
            raise InvalidState(f"this line is already {ln.status}")
        ln.status = "ignored"
    ln.note = inp.note or ln.note
    ln.resolved_by = ctx.actor.key
    imp = ctx.session.get(Gstr2bImport, ln.import_id)
    assert imp is not None
    ctx.session.flush()
    imp.summary = summarize(imp.lines)
    return {"id": str(ln.id), "number": ln.number, "status": ln.status}


# ------------------------------------------------------------------ returns


@command(
    "gst.mark_return_filed",
    stage="commit",
    doc_type="gst_return",
    title=lambda ctx, inp: f"Mark {inp.kind.upper()} for {inp.period} as filed",
)
def mark_return_filed(ctx: Ctx, inp: S.MarkReturnFiled) -> dict[str, Any]:
    """Record that a GST return was filed on the portal, with its acknowledgement (ARN)."""
    _, end = svc.bounds(inp.period)
    if inp.filed_on > ctx.today:
        raise InvalidInput("the filing date is in the future")
    if inp.filed_on <= end:
        raise InvalidInput(f"a return for {inp.period} can be filed only after the month ends")
    if ctx.session.execute(
        select(GstReturn.id).where(GstReturn.kind == inp.kind, GstReturn.period == inp.period)
    ).first():
        raise InvalidState(f"{inp.kind.upper()} for {inp.period} is already marked filed")
    r = GstReturn(
        tenant_id=ctx.tenant_id,
        kind=inp.kind,
        period=inp.period,
        filed_on=inp.filed_on,
        arn=inp.arn,
        filed_by=ctx.actor.key,
    )
    ctx.session.add(r)
    ctx.session.flush()
    late = (inp.filed_on - svc.due_date(ctx, inp.kind, inp.period)).days
    return {"id": str(r.id), "number": f"{inp.kind.upper()} {inp.period}", "status": "filed", "days_late": max(late, 0)}
