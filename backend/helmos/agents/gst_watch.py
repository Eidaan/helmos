"""The GST watch: keeps e-invoices, GSTR-2B credit and return due dates in view.

It prepares e-invoice JSON on its own (that sends nothing), and puts reporting to the IRP and
2B matches it is not sure of in the Inbox for a person. It never files a return, never claims
credit and never cancels an IRN.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any, ClassVar

from sqlalchemy import select

from ..kernel.models import InboxItem
from ..kernel.money import inr
from ..kernel.text import count, days
from ..modules.gst import queries as Q
from ..modules.gst import service as svc
from ..modules.gst.models import Gstr2bLine
from ..modules.o2c.models import SalesInvoice
from .base import AgentCtx, Flag, Plan, Proposal, register

Z = Decimal("0")
KIND = {"gstr1": "GSTR-1", "gstr3b": "GSTR-3B"}
FIELD = {"taxable": "taxable value", "igst": "IGST", "cgst": "CGST", "sgst": "SGST", "cess": "cess", "total": "total"}


def _open(actx: AgentCtx, name: str) -> tuple[set[str], set[tuple[str, str]]]:
    """Doc keys of open flags, and (command, target id) of open approvals, from this agent."""
    flags: set[str] = set()
    asks: set[tuple[str, str]] = set()
    for kind, doc_id, cmd, payload in actx.ctx.session.execute(
        select(InboxItem.kind, InboxItem.doc_id, InboxItem.command, InboxItem.payload).where(
            InboxItem.status == "open", InboxItem.source == name
        )
    ).all():
        if kind == "flag" and doc_id:
            flags.add(doc_id)
        elif cmd:
            target = (payload or {}).get("invoice_id") or (payload or {}).get("line_id")
            if target:
                asks.add((cmd, str(target)))
    return flags, asks


def _month(period: str) -> str:
    start, _ = svc.bounds(period)
    return f"{start:%B %Y}"


class GstWatch:
    name: ClassVar[str] = "gst_watch"
    reads_untrusted: ClassVar[bool] = False

    def plan(self, actx: AgentCtx) -> Plan:
        ctx = actx.ctx
        plan = Plan()
        seen, asked = _open(actx, self.name)
        lookback = int(actx.setting("lookback_days", 45))
        warn = int(actx.setting("irp_warn_days", 5))
        due_warn = int(actx.setting("return_warn_days", 5))
        prepared = reported = 0

        if svc.einvoice_on(ctx):
            for row in Q.einvoices(ctx, days=lookback)["invoices"]:
                st, iid = row["status"], row["invoice_id"]
                if st not in ("not_prepared", "ready", "invalid"):
                    continue
                if row["invoice_status"] not in svc.POSTED:
                    continue
                left = row["days_left"]
                if left is not None and left < 0:
                    key = f"einv-late:{iid}"
                    if key not in seen:
                        plan.flags.append(
                            Flag(
                                f"{row['number']} missed the IRP's {ctx.config.gst.einvoice.report_within_days}-day "
                                "window",
                                f"The e-invoice for {row['number']} to {row['customer']} was due at the IRP by "
                                f"{row['report_by']:%d %b}. The portal will not take it now; talk to your GST "
                                "advisor about how to correct it.",
                                1.0,
                                {"invoice": row["number"], "report_by": row["report_by"]},
                                "invoice",
                                key,
                            )
                        )
                    continue
                inv = ctx.session.get(SalesInvoice, uuid.UUID(iid))
                assert inv is not None
                _, errors = svc.build_for(ctx, inv)
                if st == "not_prepared" or sorted(errors) != sorted(row["errors"] or []):
                    plan.proposals.append(
                        Proposal(
                            "gst.prepare_einvoice",
                            {"invoice_id": iid},
                            confidence=0.95,
                            reason=f"{row['number']} is a B2B invoice with no e-invoice JSON yet"
                            if st == "not_prepared"
                            else f"re-checking the e-invoice for {row['number']}",
                            title=f"Prepare the e-invoice for {row['number']}",
                            evidence={"invoice": row["number"], "customer": row["customer"]},
                        )
                    )
                    prepared += 1
                if errors:
                    key = f"einv:{iid}"
                    if key not in seen:
                        by = f" It has to reach the IRP by {row['report_by']:%d %b}." if row["report_by"] else ""
                        plan.flags.append(
                            Flag(
                                f"Fix the e-invoice for {row['number']}",
                                "; ".join(errors) + "." + by,
                                1.0,
                                {"invoice": row["number"], "errors": errors, "report_by": row["report_by"]},
                                "invoice",
                                key,
                            )
                        )
                    continue
                if ("gst.generate_irn", iid) not in asked:
                    when = f"; it is due at the IRP by {row['report_by']:%d %b}" if row["report_by"] else ""
                    plan.proposals.append(
                        Proposal(
                            "gst.generate_irn",
                            {"invoice_id": iid},
                            confidence=0.9,
                            reason=f"The e-invoice for {row['number']} passed every check{when}",
                            title=f"Get the e-invoice number for {row['number']}",
                            evidence={
                                "invoice": row["number"],
                                "customer": row["customer"],
                                "grand_total": row["grand_total"],
                            },
                        )
                    )
                    reported += 1
                if left is not None and left <= warn and f"einv-due:{iid}" not in seen:
                    plan.flags.append(
                        Flag(
                            f"{row['number']} must reach the IRP by {row['report_by']:%d %b}",
                            f"{days(left)} left to report {row['number']} to {row['customer']}. "
                            "It is waiting in the Inbox for approval.",
                            1.0,
                            {"invoice": row["number"], "days_left": left},
                            "invoice",
                            f"einv-due:{iid}",
                        )
                    )

        # GSTR-2B: credit at risk, and lines that need a person.
        latest = next(iter(Q.gstr2b_periods(ctx)), None)
        if latest:
            period = latest["period"]
            for r in Q.missing_in_2b(ctx, period):
                key = f"2b-missing:{r['id']}"
                if key in seen or r["itc"] <= 0:
                    continue
                plan.flags.append(
                    Flag(
                        f"Credit at risk: {r['supplier_name']} invoice {r['number']}",
                        f"{r['supplier_name']} has not reported invoice {r['number']} of {r['date']:%d %b}, so its "
                        f"{inr(r['itc'])} input tax is not in your GSTR-2B for {_month(period)}. Ask them to file it "
                        "before you claim the credit.",
                        0.95,
                        {"supplier_gstin": r["supplier_gstin"], "number": r["number"], "itc": r["itc"]},
                        "inward_invoice",
                        key,
                    )
                )
            lines = ctx.session.execute(
                select(Gstr2bLine).where(
                    Gstr2bLine.import_id == uuid.UUID(latest["id"]),
                    Gstr2bLine.status.in_(("probable", "missing_in_books", "mismatch")),
                )
            ).scalars()
            for ln in lines:
                who = ln.supplier_name or ln.supplier_gstin
                itc = ln.igst + ln.cgst + ln.sgst + ln.cess
                if ln.status == "probable":
                    if ("gst.resolve_2b_line", str(ln.id)) in asked:
                        continue
                    books = (ln.diff or {}).get("number", {}).get("books", "a register invoice")
                    plan.proposals.append(
                        Proposal(
                            "gst.resolve_2b_line",
                            {"line_id": str(ln.id), "action": "link"},
                            confidence=0.8,
                            reason=f"{who} reported {ln.number}; the register has {books} with the same value",
                            title=f"Match {who} {ln.number} with {books}",
                            evidence={"gstr2b": ln.number, "books": books, "total": ln.total},
                        )
                    )
                    continue
                key = f"2b-line:{ln.id}"
                if key in seen:
                    continue
                if ln.status == "missing_in_books":
                    plan.flags.append(
                        Flag(
                            f"{who} invoice {ln.number} is in GSTR-2B but not in the register",
                            f"{who} reported a {inr(ln.total)} invoice of {ln.date:%d %b} with {inr(itc)} tax. "
                            "Add it to the purchase register if it is yours, or set it aside.",
                            0.9,
                            {"supplier_gstin": ln.supplier_gstin, "number": ln.number, "total": ln.total},
                            "gstr2b_line",
                            key,
                        )
                    )
                else:
                    gaps = "; ".join(
                        f"{FIELD.get(k, k)} {inr(Decimal(v['gstr2b']))} on the portal, {inr(Decimal(v['books']))} "
                        "in the books"
                        for k, v in (ln.diff or {}).items()
                        if k in FIELD and isinstance(v, dict) and "books" in v
                    )
                    gaps = gaps[:1].upper() + gaps[1:]
                    plan.flags.append(
                        Flag(
                            f"GSTR-2B differs from the register for {who} {ln.number}",
                            f"{gaps or 'The tax type differs'}. Check with {who} before claiming the credit.",
                            0.9,
                            {"number": ln.number, "diff": ln.diff},
                            "gstr2b_line",
                            key,
                        )
                    )

        # Returns due soon or late, for months that had sales.
        for r in Q.returns(ctx, months=2):
            if r["status"] == "filed":
                continue
            due = r["due_on"]
            if ctx.today < due - timedelta(days=due_warn):
                continue
            start, end = svc.bounds(r["period"])
            sold = ctx.session.execute(
                select(SalesInvoice.id).where(
                    SalesInvoice.date >= start, SalesInvoice.date <= end, SalesInvoice.status.in_(svc.POSTED)
                )
            ).first()
            if not sold:
                continue
            key = f"return:{r['kind']}:{r['period']}"
            if key in seen:
                continue
            name = KIND[r["kind"]]
            if ctx.today > due:
                title = f"{name} for {_month(r['period'])} is {days(r['days_late'])} late"
            elif ctx.today == due:
                title = f"{name} for {_month(r['period'])} is due today"
            else:
                title = f"{name} for {_month(r['period'])} is due on {due:%d %b}"
            notes: list[str] = []
            ev: dict[str, Any] = {"kind": r["kind"], "period": r["period"], "due_on": due}
            if r["kind"] == "gstr1":
                g = Q.gstr1(ctx, r["period"])
                if g["check"]["difference"]:
                    notes.append(f"Its tax differs from the ledger by {inr(g['check']['difference'])}.")
                if g["einvoice_missing"]:
                    notes.append(f"{count(len(g['einvoice_missing']), 'B2B invoice')} without an IRN yet.")
                ev |= {"check": g["check"], "einvoice_missing": g["einvoice_missing"][:20]}
            plan.flags.append(
                Flag(
                    title,
                    " ".join(["File it on the GST portal, then mark it filed in Helmos.", *notes]),
                    1.0,
                    ev,
                    "gst_return",
                    key,
                )
            )
        plan.summary = f"{count(prepared, 'e-invoice')} prepared, {reported} sent for approval, {count(len(plan.flags), 'item')} flagged"
        return plan


register(GstWatch())
