"""Books watch: a daily look over the ledger, the way a careful accountant would.

It flags manual journals worth a second look (round sums, suspense, weekend dates, late
backdating, memos that say nothing), checks that the control accounts agree with their
documents, and once last month is clean it suggests closing it. It never posts anything:
the only command it may propose is ``gl.lock_period``, and that always waits for a person.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any, ClassVar

from sqlalchemy import func, select
from sqlalchemy.orm import aliased

from ..kernel.models import InboxItem
from ..kernel.money import inr as _money
from ..kernel.text import count
from ..modules.gl import queries as GQ
from ..modules.gl.commands import MANUAL
from ..modules.inv import queries as IQ
from ..modules.ledger import service as gl
from ..modules.ledger.models import JournalEntry, JournalLine
from ..modules.o2c.models import SalesInvoice
from .base import AgentCtx, Flag, Plan, Proposal, register

VAGUE = {
    "adj",
    "adjustment",
    "adjustments",
    "balancing",
    "balancing figure",
    "correction",
    "entry",
    "jv",
    "misc",
    "misc entry",
    "as discussed",
    "as per instructions",
    "various",
    "transfer",
}
ZERO = Decimal("0")


class BooksWatch:
    name: ClassVar[str] = "books_watch"
    reads_untrusted: ClassVar[bool] = False

    def plan(self, actx: AgentCtx) -> Plan:
        ctx = actx.ctx
        lookback = int(actx.setting("lookback_days", 30))
        round_at = Decimal(str(actx.setting("round_amount_threshold", 50000)))
        backdate_days = int(actx.setting("backdate_days", 7))
        close_after = int(actx.setting("close_after_day", 7))
        plan = Plan()
        seen = set(
            ctx.session.execute(
                select(InboxItem.doc_id).where(
                    InboxItem.status == "open", InboxItem.source == self.name, InboxItem.doc_id.is_not(None)
                )
            ).scalars()
        )
        suspense = ctx.config.coa.mapping.get("suspense")

        def flag(title: str, summary: str, conf: float, doc_type: str, doc_id: str, ev: dict[str, Any]) -> None:
            if doc_id not in seen:
                plan.flags.append(Flag(title, summary, conf, ev, doc_type, doc_id))
                seen.add(doc_id)

        # 1. Manual journals worth a second look.
        rev = aliased(JournalEntry)
        rows = ctx.session.execute(
            select(JournalEntry, func.sum(JournalLine.debit))
            .join(JournalLine, JournalLine.entry_id == JournalEntry.id)
            .outerjoin(rev, rev.reverses_id == JournalEntry.id)
            .where(
                JournalEntry.source_type == MANUAL,
                JournalEntry.reverses_id.is_(None),
                rev.id.is_(None),
                JournalEntry.date >= ctx.today - timedelta(days=lookback),
            )
            .group_by(JournalEntry.id)
            .order_by(JournalEntry.date)
        ).all()
        for je, total in rows:
            accounts = {ln.account_code for ln in je.lines}
            reasons: list[str] = []
            if suspense and suspense in accounts:
                reasons.append("it posts to suspense")
            if je.date.weekday() == 6:
                reasons.append("it is dated on a Sunday")
            late = (je.created_at.date() - je.date).days
            if late > backdate_days:
                reasons.append(f"it was entered {late} days after its date")
            memo = je.memo.split(" (ref ")[0].strip().lower().rstrip(".")
            if memo in VAGUE or len(memo) < 8:
                reasons.append(f'the memo "{je.memo}" does not say what it is for')
            # A round sum alone is common (salaries, rent); it only adds weight to another reason.
            if reasons and total >= round_at and total % 1000 == 0:
                reasons.insert(0, f"a round sum of {_money(total)}")
            if reasons:
                flag(
                    f"Check journal {je.number}",
                    f"{je.number} for {_money(total)} stands out: " + "; ".join(reasons) + ".",
                    min(0.5 + 0.15 * len(reasons), 0.95),
                    "journal",
                    str(je.id),
                    {"number": je.number, "date": je.date, "total": total, "memo": je.memo, "reasons": reasons},
                )

        # 2. Control accounts against their documents.
        problems = 0
        ar = GQ.receivables_check(ctx)
        if ar["difference"] != 0:
            problems += 1
            flag(
                "Receivables do not match the customer ledger",
                f"Account {ar['account']} shows {_money(ar['ledger'])} but open invoices less advances come to "
                f"{_money(ar['subledger'])}, a difference of {_money(ar['difference'])}.",
                0.95,
                "check",
                "check:receivables",
                ar,
            )
        tax = GQ.output_gst_check(ctx)
        if tax["difference"] != 0:
            problems += 1
            flag(
                "Output GST does not match the invoices",
                f"The output GST accounts hold {_money(tax['ledger'])} but invoices less GST paid come to "
                f"{_money(tax['expected'])}, a difference of {_money(tax['difference'])}. A manual entry may "
                "have touched them.",
                0.9,
                "check",
                "check:output_gst",
                tax,
            )
        if suspense:
            bal = gl.balances(ctx, codes=[suspense]).get(suspense, ZERO)
            if bal != 0:
                problems += 1
                flag(
                    f"Suspense holds {_money(abs(bal))}",
                    "Suspense should be empty before a period is closed. Move the amount to the right account.",
                    0.9,
                    "check",
                    "check:suspense",
                    {"account": suspense, "balance": bal},
                )
        if ctx.config.inventory.enabled:
            inv = IQ.valuation_check(ctx)
            if inv["difference"] != 0:
                problems += 1
                flag(
                    "Inventory account does not match the stock ledger",
                    f"Account {inv['account']} shows {_money(inv['ledger'])} but the stock on hand is valued at "
                    f"{_money(inv['stock'])}, a difference of {_money(inv['difference'])}.",
                    0.95,
                    "check",
                    "check:inventory",
                    inv,
                )

        # 3. Suggest closing last month once it is clean.
        if ctx.today.day > close_after:
            month_end = ctx.today.replace(day=1) - timedelta(days=1)
            lock = gl.locked_through(ctx)
            pending = ctx.session.execute(
                select(func.count())
                .select_from(InboxItem)
                .where(InboxItem.status == "open", InboxItem.command == "gl.lock_period")
            ).scalar_one()
            if (lock is None or lock < month_end) and not pending:
                drafts = ctx.session.execute(
                    select(func.count())
                    .select_from(SalesInvoice)
                    .where(SalesInvoice.status == "draft", SalesInvoice.date <= month_end)
                ).scalar_one()
                label = f"{month_end:%B %Y}"
                if drafts:
                    flag(
                        f"{count(drafts, 'draft invoice')} hold up closing {label}",
                        f"Submit or redate them, then {label} can be closed.",
                        0.9,
                        "period",
                        f"close:{month_end.isoformat()}",
                        {"month_end": month_end, "draft_invoices": drafts},
                    )
                elif problems:
                    plan.summary = f"{label} is not ready to close: {count(problems, 'check')} need attention"
                else:
                    plan.proposals.append(
                        Proposal(
                            "gl.lock_period",
                            {"through": month_end.isoformat(), "reason": f"Month-end close for {label}"},
                            confidence=0.9,
                            reason=f"{label} has no drafts left and the control accounts agree",
                            title=f"Close the books for {label}",
                            evidence={"month_end": month_end, "current_lock": lock},
                        )
                    )
        if not plan.summary:
            plan.summary = f"{count(len(plan.flags), 'flag')}, {count(len(plan.proposals), 'suggestion')}"
        return plan


register(BooksWatch())
