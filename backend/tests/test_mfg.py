"""Manufacturing: BOMs, work orders, issue, finish, return, close, costing, the plan and its agent."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from helmos.agents import Trigger, run_agent
from helmos.kernel import commands as bus
from helmos.kernel.errors import InvalidInput, InvalidState
from helmos.modules.ledger import service as gl
from helmos.modules.mfg import queries as MQ

TODAY = date(2026, 6, 15)


def ctx(company, who="admin", today=TODAY):  # type: ignore[no-untyped-def]
    c = company.ctx(who)
    c.now = datetime(today.year, today.month, today.day, 9, 30, tzinfo=UTC)
    return c


def run(company, who, name, payload, today=TODAY, **kw):  # type: ignore[no-untyped-def]
    return bus.execute(ctx(company, who, today), name, payload, **kw)


def do(company, who, name, payload, today=TODAY, **kw):  # type: ignore[no-untyped-def]
    out = run(company, who, name, payload, today, **kw)
    assert out.status == "done", out
    return out.result


def fh2(company) -> bus.Approval:  # type: ignore[no-untyped-def]
    return bus.Approval(str(company.users["finance_head_2"]), "Second Finance", ["finance_head"])


def receive(company, *lines, on="2026-06-01"):  # type: ignore[no-untyped-def]
    payload = {"kind": "receipt", "date": on, "warehouse": "STORES", "lines": list(lines)}
    se = do(company, "admin", "inv.create_stock_entry", payload)
    return do(company, "admin", "inv.submit_stock_entry", {"entry_id": se["id"]})


def item(company, sku, name, rate, hsn="2101"):  # type: ignore[no-untyped-def]
    return do(
        company, "admin", "o2c.create_item", {"sku": sku, "name": name, "hsn": hsn, "rate": rate, "gst_rate": "5"}
    )


def wip(company) -> D:  # type: ignore[no-untyped-def]
    return gl.balances(ctx(company), codes=["1450"]).get("1450", D("0"))


@pytest.fixture
def plant(make_company):  # type: ignore[no-untyped-def]
    """A gift box made of tea leaf and a tin, with stock of both in the stores."""
    c = make_company("manufacturing")
    item(c, "LEAF", "Tea leaf, kg", "400", hsn="0902")
    item(c, "TIN", "Gift tin", "60", hsn="7310")
    item(c, "BOX", "Tea gift box", "900")
    receive(c, {"sku": "LEAF", "qty": "100", "rate": "200"}, {"sku": "TIN", "qty": "50", "rate": "40"})
    do(
        c,
        "admin",
        "mfg.create_bom",
        {
            "sku": "BOX",
            "conversion_cost": "30",
            "lines": [{"sku": "LEAF", "qty": "0.5"}, {"sku": "TIN", "qty": "1"}],
        },
    )
    return c


def wo(company, qty, **kw):  # type: ignore[no-untyped-def]
    w = do(company, "admin", "mfg.create_work_order", {"sku": "BOX", "qty": qty, **kw})
    do(company, "admin", "mfg.release_work_order", {"work_order_id": w["id"]})
    return w


def test_trading_company_has_manufacturing_off(company):
    company.do("admin", "o2c.create_item", {"sku": "AB", "name": "Ab", "hsn": "0902", "rate": "1", "gst_rate": "5"})
    with pytest.raises(InvalidState, match="not switched on"):
        company.run("admin", "mfg.create_bom", {"sku": "AB", "lines": [{"sku": "AB", "qty": "1"}]})


def test_bom_costs_roll_up(plant):
    d = MQ.bom_detail(ctx(plant), "BOM-0001")
    assert d["cost"]["unit_cost"] == D("170")  # 0.5 x 200 + 40 + 30
    assert [b["item"]["sku"] for b in MQ.list_boms(ctx(plant))] == ["BOX"]
    assert d["where_used"] == []


def test_bom_refuses_a_cycle_and_itself(plant):
    with pytest.raises(InvalidInput, match="component of itself"):
        do(plant, "admin", "mfg.create_bom", {"sku": "LEAF", "lines": [{"sku": "LEAF", "qty": "1"}]})
    with pytest.raises(InvalidInput, match="inside its own"):
        do(plant, "admin", "mfg.create_bom", {"sku": "TIN", "lines": [{"sku": "BOX", "qty": "1"}]})


def test_work_order_full_cycle_keeps_books_and_wip_square(plant):
    w = wo(plant, "10")
    r = do(plant, "admin", "mfg.issue_materials", {"work_order_id": w["id"]})
    assert D(r["issued_value"]) == D("1400") and wip(plant) == D("1400")

    r = do(plant, "admin", "mfg.complete_work_order", {"work_order_id": w["id"], "qty": "4"})
    assert r["status"] == "in_progress"
    assert wip(plant) == D("840")

    r = do(plant, "admin", "mfg.complete_work_order", {"work_order_id": w["id"], "qty": "6"})
    assert r["status"] == "completed" and wip(plant) == D("0")

    bal = gl.balances(ctx(plant), codes=["1400", "5300"])
    # 22000 received, 1400 issued out, 10 boxes in at 170 each.
    assert bal == {"1400": D("22300"), "5300": D("-300")}
    assert MQ.wip_check(ctx(plant))["difference"] == D("0")

    r = do(plant, "admin", "mfg.close_work_order", {"work_order_id": w["id"], "reason": "All made"})
    assert r["status"] == "closed" and D(r["variance"]) == D("0")
    d = MQ.get_work_order(ctx(plant), plant_uuid(w))
    assert [e["kind"] for e in d["log"]] == ["issue", "issue", "finish", "finish", "close"]


def plant_uuid(w):  # type: ignore[no-untyped-def]
    import uuid

    return uuid.UUID(w["id"])


def test_backflush_issues_what_the_finish_needs(plant):
    w = wo(plant, "2")
    r = do(plant, "admin", "mfg.complete_work_order", {"work_order_id": w["id"], "qty": "2"})
    assert r["status"] == "completed"
    assert wip(plant) == D("0")
    assert gl.balances(ctx(plant), codes=["5300"]) == {"5300": D("-60")}


def test_over_issue_cap_and_return(plant):
    w = wo(plant, "10")
    with pytest.raises(InvalidState, match="allowance"):
        do(plant, "admin", "mfg.issue_materials", {"work_order_id": w["id"], "lines": [{"sku": "LEAF", "qty": "6"}]})
    do(plant, "admin", "mfg.issue_materials", {"work_order_id": w["id"], "lines": [{"sku": "LEAF", "qty": "5.5"}]})
    assert wip(plant) == D("1100")
    r = do(plant, "admin", "mfg.return_materials", {"work_order_id": w["id"], "lines": [{"sku": "LEAF", "qty": "0.5"}]})
    assert D(r["returned_value"]) == D("100") and wip(plant) == D("1000")
    with pytest.raises(InvalidState, match="was issued"):
        do(plant, "admin", "mfg.return_materials", {"work_order_id": w["id"], "lines": [{"sku": "TIN", "qty": "1"}]})


def test_short_close_posts_variance_and_big_ones_need_approval(plant):
    item(plant, "GOLD", "Gold leaf pack", "12000")
    item(plant, "LUX", "Luxury box", "40000")
    receive(plant, {"sku": "GOLD", "qty": "10", "rate": "10000"})
    do(plant, "admin", "mfg.create_bom", {"sku": "LUX", "lines": [{"sku": "GOLD", "qty": "1"}]})
    w = do(plant, "admin", "mfg.create_work_order", {"sku": "LUX", "qty": "5"})
    do(plant, "admin", "mfg.release_work_order", {"work_order_id": w["id"]})
    do(plant, "admin", "mfg.issue_materials", {"work_order_id": w["id"]})
    do(plant, "admin", "mfg.complete_work_order", {"work_order_id": w["id"], "qty": "2"})
    assert wip(plant) == D("30000")

    payload = {"work_order_id": w["id"], "reason": "Three spoiled in finishing"}
    out = run(plant, "admin", "mfg.close_work_order", payload)
    assert out.status == "pending_approval" and "production_variance" in out.rules
    r = do(plant, "admin", "mfg.close_work_order", payload, approvals=[fh2(plant)])
    assert D(r["variance"]) == D("30000") and r["status"] == "closed"
    assert wip(plant) == D("0")
    assert gl.balances(ctx(plant), codes=["5200"]) == {"5200": D("30000")}


def test_cancel_only_before_anything_moves(plant):
    w = wo(plant, "2")
    do(plant, "admin", "mfg.issue_materials", {"work_order_id": w["id"]})
    with pytest.raises(InvalidState):
        do(plant, "admin", "mfg.cancel_work_order", {"work_order_id": w["id"], "reason": "Not needed"})
    w2 = wo(plant, "1")
    assert (
        do(plant, "admin", "mfg.cancel_work_order", {"work_order_id": w2["id"], "reason": "Not needed"})["status"]
        == "cancelled"
    )


def test_production_log_is_append_only(plant):
    w = wo(plant, "1")
    do(plant, "admin", "mfg.issue_materials", {"work_order_id": w["id"]})
    s = plant.session
    with pytest.raises(Exception, match=r"append.only"), s.begin_nested():
        s.execute(text("UPDATE production_logs SET qty = 1"))


def _order(plant, qty, due="2026-06-25"):  # type: ignore[no-untyped-def]
    from tests.conftest import gstin

    cust = do(plant, "admin", "o2c.create_customer", {"name": "Mansi Gifts", "gstin": gstin("27")})
    so = do(
        plant,
        "admin",
        "o2c.create_sales_order",
        {"customer_id": cust["id"], "delivery_date": due, "lines": [{"sku": "BOX", "qty": qty}]},
    )
    do(plant, "admin", "o2c.submit_sales_order", {"sales_order_id": so["id"]})
    return so


def test_plan_suggests_making_for_open_orders(plant):
    _order(plant, "120")
    p = MQ.plan(ctx(plant))
    assert [(m["sku"], m["qty"], m["kind"]) for m in p["make"]] == [("BOX", D("120"), "order")]
    buy = {b["sku"]: b for b in p["buy"]}
    # 120 boxes need 60 kg of leaf (100 held) and 120 tins (50 held).
    assert buy["TIN"]["short"] == D("70") and "LEAF" not in buy


def test_production_planner_drafts_work_orders_once(plant):
    _order(plant, "20")
    res = run_agent(ctx(plant), "production_planner", Trigger("schedule"))
    assert [d["decision"] for d in res.decisions] == ["executed"]
    drafts = MQ.list_work_orders(ctx(plant), status="draft")
    assert [(d["item"]["sku"], d["qty"]) for d in drafts] == [("BOX", D("20"))]
    res = run_agent(ctx(plant), "production_planner", Trigger("schedule"))
    assert res.decisions == []
