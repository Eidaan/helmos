from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal as D

from sqlalchemy import func, select

from helmos.db import get_engine, session_factory
from helmos.kernel import audit
from helmos.kernel.context import SYSTEM, Ctx
from helmos.kernel.models import AgentRun, InboxItem
from helmos.kernel.settings import load_config
from helmos.modules.gl import asset_queries as AQ
from helmos.modules.gl import controlling as CO
from helmos.modules.gl import queries as GQ
from helmos.modules.gst import eway as EWAY
from helmos.modules.gst import queries as GSTQ
from helmos.modules.hr import queries as HQ
from helmos.modules.inv import queries as IQ
from helmos.modules.ledger import service as gl
from helmos.modules.mfg import queries as MQ
from helmos.modules.o2c import queries
from helmos.modules.o2c.models import CustomerRefund
from helmos.modules.org import queries as OQ
from helmos.modules.p2p.models import PurchaseBill, PurchaseOrder, Supplier, SupplierRefund
from helmos.seed import seed_demo


def test_demo_seed_builds_a_believable_company() -> None:
    s = session_factory(get_engine())()
    try:
        demo = seed_demo(s, today=date(2026, 12, 11))
        tid = demo.tenant_id
        ctx = Ctx(s, tid, SYSTEM, load_config(s, tid))
        assert len(demo.users) == 6
        ageing = queries.ageing(ctx, as_of=date(2026, 12, 11))
        assert ageing["total"] and float(ageing["total"]) > 0
        assert s.scalar(select(func.count()).select_from(AgentRun)) >= 7
        pending = s.scalars(select(InboxItem).where(InboxItem.status == "open")).all()
        assert len(pending) >= 3
        flagged = [i for i in pending if i.kind == "flag"]
        assert flagged, "the injection email and the unknown sender should leave flags"
        assert audit.verify(s)["ok"]
        assert any("prompt injection" in i.title for i in flagged)
        assert not any("couldn't match" in i.title and "Ganga" in i.title for i in flagged)
        # The books: running costs, GST paid monthly, older months closed, and a journal to question.
        assert gl.locked_through(ctx) == date(2026, 10, 31)
        assert GQ.balance_sheet(ctx, date(2026, 12, 11))["balanced"]
        assert GQ.receivables_check(ctx)["difference"] == 0
        assert GQ.payables_check(ctx)["difference"] == 0
        assert GQ.output_gst_check(ctx)["difference"] == 0
        assert GQ.gst_summary(ctx, date(2026, 10, 1), date(2026, 10, 31))["paid"] is not None
        assert any(i.title.startswith("Check journal") for i in flagged)
        assert any(i.command == "gl.lock_period" for i in pending)
        # Fixed assets: capitalised from a bill, depreciated monthly, one sold, one waiting, all tied out.
        reg = AQ.asset_register(ctx)
        assert sorted(r["status"] for r in reg["rows"]) == ["active"] * 4 + ["disposed", "draft"]
        assert all(c["difference"] == 0 for c in reg["classes"]) and reg["clearing"]["balance"] == 18500
        assert [r["period_end"] for r in AQ.list_runs(ctx)] == [
            date(2026, 10, 31),
            date(2026, 9, 30),
            date(2026, 8, 31),
        ]
        month_end = AQ.month_end_status(ctx)
        assert month_end["depreciation"]["next_period"] == date(2026, 11, 30) and month_end["depreciation"]["can_run"]
        assert month_end["recurring"]["due"] == 0 and month_end["recurring"]["reversals_due"] == 0
        rec = {r["name"]: r for r in AQ.list_recurring(ctx)["rows"]}
        assert rec["Warehouse rent"]["posted_count"] == 5 and rec["Audit fee provision"]["posted_count"] == 2
        # The audit fee provision builds up month by month until the auditor bills.
        assert gl.balances(ctx, codes=["2360"]).get("2360", 0) == -30000
        # Controlling: costs land on centres, and a year's budget is approved with a revision in draft.
        centres = {r["code"]: r for r in CO.list_cost_centres(ctx, date(2026, 12, 11))["rows"]}
        assert centres["WH"]["expense"] > 0 and centres["SALES"]["expense"] > 0 and centres["ADMIN"]["expense"] > 0
        assert centres["TRADE"]["rollup_expense"] == sum(centres[c]["expense"] for c in ("ADMIN", "SALES", "WH"))
        bva = CO.budget_vs_actual(ctx, date(2026, 4, 1), date(2026, 11, 30))
        assert bva["budget"]["version"] == 1 and bva["budget"]["approved_by"] != bva["budget"]["prepared_by"]
        assert bva["draft"]["version"] == 2
        rows = {(r["account"], r["cost_centre"]): r for r in bva["rows"]}
        assert rows[("6500", "SALES")]["status"] == "over" and rows[("6100", "WH")]["status"] == "ok"
        # Stock: valued in step with the books, two warehouses, and the stock agents at work.
        assert IQ.valuation_check(ctx)["difference"] == 0
        assert {w["code"] for w in IQ.warehouses(ctx)} == {"MAIN", "BHW"}
        assert any(i.title.startswith("Reorder MUG-01") for i in flagged)
        assert any("expires in" in i.title for i in flagged)
        drafts = IQ.list_entries(ctx, status="draft")
        assert {d["kind"] for d in drafts} == {"transfer", "adjustment"}
        assert not any(i.kind == "approval" and i.command == "gl.post_journal" for i in pending)
        # GST: e-invoices reported, recent ones waiting for a person, 2B differences and a return due.
        assert GSTQ.einvoices(ctx)["counts"].get("generated", 0) >= 5
        assert any(i.command == "gst.generate_irn" for i in pending)
        assert any(i.title.startswith("Fix the e-invoice") and "PIN" in i.summary for i in flagged)
        assert any(i.title.startswith("Credit at risk") for i in flagged)
        assert any(i.command == "gst.resolve_2b_line" for i in pending)
        assert GSTQ.gstr1(ctx, "2026-11")["check"]["difference"] == 0
        assert GSTQ.tds(ctx, "2026-27")["total"] > 0
        # Making: one routed batch closed, one on the packing desk, and a draft for the hotel's order.
        assert MQ.wip_check(ctx)["difference"] == 0
        assert [w["status"] for w in MQ.list_work_orders(ctx)] == ["draft", "in_progress", "closed"]
        assert {w["code"] for w in MQ.list_work_centres(ctx)["rows"]} == {"PACK", "QC"}
        busy = MQ.list_work_orders(ctx, status="in_progress")[0]
        assert busy["routed"] and busy["scrap_qty"] == 1
        assert MQ.list_work_orders(ctx, status="draft")[0]["sales_order"]
        # People: November paid through payroll, PF and ESI due on the 15th, a leave request waiting.
        runs = HQ.list_runs(ctx)
        assert [(r["month"], r["status"], r["people"]) for r in runs] == [("November 2026", "paid", 5)]
        assert HQ.payroll_check(ctx)["ok"]
        assert any(i.title == "Pay Provident fund for November 2026" for i in flagged)
        assert any(i.title == "Decide Arjun Mehta's casual leave" for i in flagged)
        # Purchasing: orders in every state, a price exception and a held payment waiting for the
        # finance head, an MSME bill near its limit, a transporter's bill with TDS, and bill intake at work.
        orders = {o.status for o in s.scalars(select(PurchaseOrder))}
        assert {"draft", "open", "partly_received", "received", "closed"} <= orders
        bills = list(s.scalars(select(PurchaseBill)))
        assert any(b.status == "paid" for b in bills)
        assert any(b.tds_section == "194C" and b.tds_amount > 0 for b in bills)
        waiting = {i.source for i in pending if i.kind == "approval"}
        assert {"bill_match_exception", "payment_after_bank_change", "bill_intake", "payables_watch"} <= waiting
        assert any(i.title.startswith("Hold Nilgiri Packaging's payment") for i in flagged)
        assert any("is an MSME" in i.title for i in flagged)
        assert any(
            x.bank_changed_at is not None and len(x.extra.get("bank_history", [])) == 2
            for x in s.scalars(select(Supplier))
        )
        # Quality, counts and write-offs, with the stock ledger still agreeing with the books.
        lots = IQ.inspection_lots(ctx)
        assert [lt["status"] for lt in lots] == ["open", "decided"]
        assert lots[1]["returned_qty"] == 6 and lots[1]["rejected_left"] == 0
        ortho = next(r for r in IQ.stock_summary(ctx)["items"] if r["sku"] == "ORTHO-10KG")
        assert ortho["quality_qty"] == 40 and ortho["free_qty"] == 54
        counts = IQ.stock_counts(ctx)
        assert [(c["status"], c["differences"]) for c in counts] == [("posted", 2)]
        assert any(e["reason_code"] == "damaged" for e in IQ.list_entries(ctx, kind="adjustment"))
        assert IQ.valuation_check(ctx)["difference"] == 0
        # India compliance: a credit note with its own IRN, a truck on an e-way bill, refunds both ways.
        notes = [r for r in GSTQ.einvoices(ctx)["invoices"] if r["kind"] == "credit_note"]
        assert notes and notes[0]["status"] == "generated"
        ewb = EWAY.eway_bills(ctx)
        assert ewb["bills"][0]["vehicle_no"] == "MH12QW4821" and len(ewb["bills"]) > 1
        assert ewb["pending"] == []  # every consignment above the limit moved on a bill
        assert s.scalar(select(func.count()).select_from(CustomerRefund)) == 1
        assert s.scalar(select(func.count()).select_from(SupplierRefund)) == 1
        # HR depth: pay charged by centre, advances recovered, a leaver settled.
        adv = HQ.advances(ctx)
        assert adv["open"] == 1 and adv["settlements"][0]["status"] == "settled" and adv["to_settle"] == []
        assert D(adv["settlements"][0]["gratuity"]) > 0
        run_id = HQ.list_runs(ctx)[0]["id"]
        centres = {c["code"] for c in HQ.run_detail(ctx, uuid.UUID(run_id))["by_cost_centre"]}
        assert centres == {"ADMIN", "SALES", "WH"}
        assert HQ.payroll_check(ctx)["ok"]
        # Access: the finance head's supplier and payment clash is accepted against a call-back.
        review = OQ.access_review(ctx)
        vikram = next(p for p in review["people"] if p["name"] == "Vikram Rao")
        accepted = [c for c in vikram["conflicts"] if c["accepted"]]
        assert [c["rule_id"] for c in accepted] == ["supplier_master_payments"]
        assert {r["id"] for r in OQ.controls(ctx)["rows"]} >= {"audit_trail", "sod", "receivables"}
        r3b = GSTQ.gstr3b(ctx, "2026-10")
        assert r3b["payment"]["status"] == "paid"
        rows = r3b["payment"]["rows"]
        assert all(D(r["payable"]) == sum(D(v) for v in r["by"].values()) + D(r["cash"]) for r in rows)
        assert sum(D(r["cash"]) for r in rows) + D(r3b["payment"]["reverse_charge_cash"]) == D(r3b["payment"]["cash"])
    finally:
        s.rollback()
        s.close()
