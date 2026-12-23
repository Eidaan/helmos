"""Ask: answers questions about sales and receivables from the books. Read-only.

It picks one of a few well-defined queries, so every number it gives comes from the same
code the reports use. It never proposes a change, and it answers only what the person asking
may read on the reports themselves.
"""

from __future__ import annotations

import re
import uuid
from datetime import date, timedelta
from typing import Any, ClassVar

from ..kernel.money import inr
from ..kernel.text import count
from ..modules.o2c import queries as Q
from .base import AgentCtx, Plan, register


def _month_range(today: date, back: int) -> tuple[date, date]:
    y, m = today.year, today.month - back
    while m <= 0:
        m += 12
        y -= 1
    start = date(y, m, 1)
    nxt = date(y + (m == 12), m % 12 + 1, 1)
    return start, min(nxt - timedelta(days=1), today)


def _rs(v: Any) -> str:
    return f"{inr(round(float(v)))}"


def _not_yours(what: str) -> Plan:
    return Plan(
        answer={
            "text": f"Your role can't see {what}, so I can't answer that. Someone in accounts can.",
            "intent": "not_allowed",
        },
        summary="not allowed",
    )


class Ask:
    name: ClassVar[str] = "ask"
    reads_untrusted: ClassVar[bool] = False

    def plan(self, actx: AgentCtx) -> Plan:
        ctx = actx.ctx
        q = (actx.trigger.text or "").lower()
        today = ctx.today

        may = actx.asker.can

        # Without that right a customer's name is not even looked up, so the answer never tells
        # whether such a customer exists.
        customers = Q.list_customers(ctx) if may("read:o2c.customers") else []
        named = None
        for c in customers:
            names = [c["name"].lower(), *(a.lower() for a in c.get("aliases") or [])]
            first = c["name"].lower().split()[0]
            if any(n in q for n in names) or (len(first) >= 5 and re.search(rf"\b{re.escape(first)}\b", q)):
                named = c
                break

        if named:
            c = Q.get_customer(ctx, uuid.UUID(named["id"]))
            open_inv = c.get("open_invoices", [])
            text = (
                f"{c['name']} owes {_rs(c['exposure'])} in total exposure, with {count(len(open_inv), 'open invoice')}."
                + (" They are on credit hold." if c.get("credit_hold") else "")
            )
            return Plan(answer={"text": text, "intent": "customer", "data": c}, summary="customer")

        if re.search(r"overdue|ageing|aging|receivable|outstanding|owe", q):
            if not may("read:reports.ageing"):
                return _not_yours("what customers owe")
            rep = Q.ageing(ctx)
            late = sum(rep["totals"][b] for b in rep["buckets"] if b != "current")
            top = Q.top_overdue(ctx, 3)
            text = f"Receivables are {_rs(rep['total'])}, of which {_rs(late)} is past due."
            if top:
                text += " Oldest: " + "; ".join(f"{t['number']} ({t['customer_name']})" for t in top) + "."
            return Plan(
                answer={"text": text, "intent": "ageing", "data": {"ageing": rep, "top": top}}, summary="ageing"
            )

        if re.search(r"sale|revenue|invoic|billing|collect", q):
            if not may("read:reports.sales"):
                return _not_yours("sales figures")
            back = 1 if "last month" in q else 0
            start, end = _month_range(today, back)
            s = Q.sales_summary(ctx, start, end)
            text = (
                f"From {start:%d %b} to {end:%d %b}: {count(s['invoices'], 'invoice')}, {_rs(s['gross'])} billed "
                f"including {_rs(s['gst'])} GST, and {_rs(s['collected'])} collected."
            )
            return Plan(answer={"text": text, "intent": "sales", "data": s}, summary="sales")

        return Plan(
            answer={
                "text": "I can answer questions about sales, collections, overdue invoices and a "
                'named customer\'s balance. Try: "what is overdue?"',
                "intent": "help",
            },
            summary="help",
        )


register(Ask())
