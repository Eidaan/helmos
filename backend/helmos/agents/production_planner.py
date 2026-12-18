"""The production planner: what to make today, and what is in the way.

It reads the production plan (open sales orders against stock and open work orders) and
drafts a work order for each order that cannot be covered. A draft moves nothing: the
production manager releases it. Alongside, it flags components the stores cannot cover,
work orders past their due date, and finished work orders still holding cost in work in
progress. It never buys anything.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import ClassVar

from sqlalchemy import select

from ..kernel.models import InboxItem
from ..kernel.money import inr
from ..kernel.text import count
from ..modules.inv.service import fmt_qty
from ..modules.mfg import queries as MQ
from ..modules.mfg import service as mf
from ..modules.mfg.models import WorkOrder
from ..modules.o2c.models import Item
from .base import AgentCtx, Flag, Plan, Proposal, register

Z = Decimal("0")


def _open_keys(actx: AgentCtx, name: str) -> set[str]:
    return set(
        actx.ctx.session.execute(
            select(InboxItem.doc_id).where(
                InboxItem.status == "open", InboxItem.source == name, InboxItem.doc_id.is_not(None)
            )
        ).scalars()
    )


class ProductionPlanner:
    name: ClassVar[str] = "production_planner"
    reads_untrusted: ClassVar[bool] = False

    def plan(self, actx: AgentCtx) -> Plan:
        ctx = actx.ctx
        plan = Plan()
        if not mf.enabled(ctx):
            plan.summary = "manufacturing is off for this company"
            return plan
        horizon = int(actx.setting("horizon_days", 14))
        seen = _open_keys(actx, self.name)
        p = MQ.plan(ctx, horizon_days=horizon)

        for s in p["make"]:
            qty: Decimal = s["qty"]
            if s["kind"] == "order":
                due = s["due_date"]
                payload = {
                    "sku": s["sku"],
                    "qty": str(qty),
                    "sales_order_id": s["sales_order_id"],
                    "notes": f"For {s['sales_order']} ({s['customer']})",
                }
                if due is not None:
                    payload["due_date"] = (max(due - timedelta(days=1), ctx.today)).isoformat()
                when = f", due {due.isoformat()}" if due else ""
                covered = f"; stock and open work orders cover {fmt_qty(s['covered'])}" if s["covered"] else ""
                plan.proposals.append(
                    Proposal(
                        "mfg.create_work_order",
                        payload,
                        confidence=0.9,
                        reason=(
                            f"{s['sales_order']} for {s['customer']} needs {fmt_qty(s['ordered'])} {s['uom']} of "
                            f"{s['sku']}{when}{covered}"
                        ),
                        title=f"Make {fmt_qty(qty)} {s['uom']} of {s['sku']} for {s['sales_order']}",
                        evidence={k: s[k] for k in ("sku", "bom", "sales_order", "customer", "ordered", "covered")}
                        | {"due_date": due.isoformat() if due else None},
                    )
                )
            else:
                plan.proposals.append(
                    Proposal(
                        "mfg.create_work_order",
                        {"sku": s["sku"], "qty": str(qty), "notes": "Back up to the reorder level"},
                        confidence=0.85,
                        reason=(
                            f"{s['sku']} is at {fmt_qty(s['on_hand'])} {s['uom']} with nothing on order, "
                            f"below its reorder level of {fmt_qty(s['reorder_level'])}"
                        ),
                        title=f"Make {fmt_qty(qty)} {s['uom']} of {s['sku']} for stock",
                        evidence={k: s[k] for k in ("sku", "bom", "on_hand", "reorder_level")},
                    )
                )

        for b in p["buy"]:
            if b["short_now"] <= 0 or b["made_here"]:
                continue
            key = f"component:{b['sku']}"
            if key in seen:
                continue
            lead = b["lead_time_days"]
            lead_txt = f" It usually takes {lead} days to arrive." if lead else ""
            plan.flags.append(
                Flag(
                    f"Order {fmt_qty(b['short_now'])} {b['uom']} of {b['sku']} for production",
                    f"Open work orders still need {fmt_qty(b['needed_open'])} {b['uom']} of {b['name']} and the "
                    f"stores hold {fmt_qty(b['on_hand'])}.{lead_txt}",
                    0.9,
                    {k: b[k] for k in ("sku", "needed_open", "needed_planned", "on_hand", "short_now", "short")},
                    "item",
                    key,
                )
            )

        items = {i.id: i for i in ctx.session.execute(select(Item)).scalars()}
        for wo in ctx.session.execute(select(WorkOrder).where(WorkOrder.status.in_(mf.OPEN))).scalars():
            if wo.due_date is None or wo.due_date >= ctx.today:
                continue
            key = f"late:{wo.id}"
            if key in seen:
                continue
            it = items[wo.item_id]
            days = (ctx.today - wo.due_date).days
            plan.flags.append(
                Flag(
                    f"{wo.number} is {days} day{'s' if days != 1 else ''} late",
                    f"{fmt_qty(wo.qty_done)} of {fmt_qty(wo.qty)} {it.uom} of {it.sku} made; it was due on "
                    f"{wo.due_date.isoformat()}.",
                    1.0,
                    {"work_order": wo.number, "due_date": wo.due_date.isoformat(), "qty": wo.qty, "done": wo.qty_done},
                    "work_order",
                    key,
                )
            )
        for wo in ctx.session.execute(select(WorkOrder).where(WorkOrder.status == "completed")).scalars():
            key = f"close:{wo.id}"
            if key in seen or wo.date > ctx.today - timedelta(days=1):
                continue
            left = wo.wip
            it = items[wo.item_id]
            tail = f" {inr(left)} of material cost is still in work in progress." if left else ""
            plan.flags.append(
                Flag(
                    f"Close {wo.number}",
                    f"All {fmt_qty(wo.qty)} {it.uom} of {it.sku} are made.{tail} Return any unused parts, then close it.",
                    0.9,
                    {"work_order": wo.number, "wip": left},
                    "work_order",
                    key,
                )
            )
        n_make, n_flag = len(plan.proposals), len(plan.flags)
        plan.summary = f"{count(n_make, 'work order')} drafted, {count(n_flag, 'thing')} flagged"
        return plan


register(ProductionPlanner())
