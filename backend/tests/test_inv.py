"""Inventory: receipts, issues, valuation, batches, transfers, counts, cancels and the books."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import select, text

from helmos import provisioning
from helmos.agents import Trigger, run_agent
from helmos.kernel import commands as bus
from helmos.kernel.errors import Forbidden, InvalidInput, InvalidState
from helmos.kernel.settings import update_overrides
from helmos.modules.inv import queries as IQ
from helmos.modules.inv.models import StockMove
from helmos.modules.ledger import service as gl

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


def entry(company, who="admin", today=TODAY, submit=True, **payload):  # type: ignore[no-untyped-def]
    se = do(company, who, "inv.create_stock_entry", payload, today)
    if submit:
        return do(company, who, "inv.submit_stock_entry", {"entry_id": se["id"]}, today)
    return se


def receive(company, on, *lines, wh=None, today=TODAY):  # type: ignore[no-untyped-def]
    p = {"kind": "receipt", "date": on, "supplier": "Assam Leaf Co", "lines": list(lines)}
    if wh:
        p["warehouse"] = wh
    return entry(company, today=today, **p)


def summary(company, sku, wh=None):  # type: ignore[no-untyped-def]
    rows = IQ.stock_summary(ctx(company), warehouse=wh, q=sku)["items"]
    return next(r for r in rows if r["sku"] == sku)


@pytest.fixture
def items(company):  # type: ignore[no-untyped-def]
    do(
        company,
        "admin",
        "o2c.create_item",
        {"sku": "TEA-500", "name": "Assam tea", "hsn": "0902", "rate": "240", "gst_rate": "5"},
    )
    do(
        company,
        "admin",
        "o2c.create_item",
        {"sku": "GT-100", "name": "Green tea", "hsn": "0902", "rate": "150", "gst_rate": "5"},
    )
    do(company, "admin", "inv.set_item_stock", {"sku": "GT-100", "has_batch": True, "shelf_life_days": 180})
    do(
        company,
        "admin",
        "o2c.create_item",
        {"sku": "SVC-1", "name": "Tasting session", "hsn": "998599", "rate": "5000", "gst_rate": "18"},
    )
    return company


def test_warehouse_seeded_and_services_are_not_stocked(items):
    whs = IQ.warehouses(ctx(items))
    assert [(w["code"], w["is_default"]) for w in whs] == [("MAIN", True)]
    assert summary(items, "TEA-500")["status"] == "out"
    assert "SVC-1" not in [r["sku"] for r in IQ.stock_summary(ctx(items))["items"]]


def test_service_items_cannot_be_received(items):
    with pytest.raises(InvalidInput, match="not a stocked item"):
        run(
            items,
            "admin",
            "inv.create_stock_entry",
            {"kind": "receipt", "lines": [{"sku": "SVC-1", "qty": "1", "rate": "1"}]},
        )


def test_receipt_posts_inventory_against_goods_received(items):
    receive(items, "2026-06-01", {"sku": "TEA-500", "qty": "100", "rate": "150"})
    s = summary(items, "TEA-500")
    assert (s["qty"], s["value"], s["avg_cost"]) == (D("100"), D("15000"), D("150"))
    bal = gl.balances(ctx(items), codes=["1400", "2350"])
    assert bal == {"1400": D("15000"), "2350": D("-15000")}
    assert IQ.valuation_check(ctx(items))["difference"] == 0


def test_moving_average_cost_of_goods_sold(items):
    receive(items, "2026-06-01", {"sku": "TEA-500", "qty": "100", "rate": "150"})
    receive(items, "2026-06-05", {"sku": "TEA-500", "qty": "100", "rate": "170"})
    c = do(items, "admin", "o2c.create_customer", {"name": "Konkan Retail LLP", "state_code": "27"})
    inv = do(
        items,
        "admin",
        "o2c.create_invoice",
        {"customer_id": c["id"], "date": "2026-06-10", "lines": [{"sku": "TEA-500", "qty": "50"}]},
    )
    out = do(items, "admin", "o2c.submit_invoice", {"invoice_id": inv["id"]})
    assert D(out["cost"]) == D("8000")  # 50 at the average of 160
    bal = gl.balances(ctx(items), codes=["1400", "5000"])
    assert bal == {"1400": D("24000"), "5000": D("8000")}
    assert IQ.valuation_check(ctx(items))["difference"] == 0


def test_fifo_takes_the_oldest_lot_first(items):
    update_overrides(ctx(items), {"inventory": {"valuation": "fifo"}}, "test")
    receive(items, "2026-06-01", {"sku": "TEA-500", "qty": "100", "rate": "150"})
    receive(items, "2026-06-05", {"sku": "TEA-500", "qty": "100", "rate": "170"})
    c = do(items, "admin", "o2c.create_customer", {"name": "Konkan Retail LLP", "state_code": "27"})
    inv = do(
        items,
        "admin",
        "o2c.create_invoice",
        {"customer_id": c["id"], "date": "2026-06-10", "lines": [{"sku": "TEA-500", "qty": "120"}]},
    )
    out = do(items, "admin", "o2c.submit_invoice", {"invoice_id": inv["id"]})
    assert D(out["cost"]) == D("18400")  # 100 at 150 and 20 at 170
    assert summary(items, "TEA-500")["value"] == D("13600")


def test_cannot_issue_more_than_on_hand(items):
    receive(items, "2026-06-01", {"sku": "TEA-500", "qty": "10", "rate": "150"})
    c = do(items, "admin", "o2c.create_customer", {"name": "Konkan Retail LLP", "state_code": "27"})
    inv = do(
        items,
        "admin",
        "o2c.create_invoice",
        {"customer_id": c["id"], "date": "2026-06-10", "lines": [{"sku": "TEA-500", "qty": "11"}]},
    )
    with pytest.raises(InvalidState, match="only 10"):
        run(items, "admin", "o2c.submit_invoice", {"invoice_id": inv["id"]})


def test_moves_must_be_in_date_order(items):
    receive(items, "2026-06-10", {"sku": "TEA-500", "qty": "10", "rate": "150"})
    with pytest.raises(InvalidState):
        receive(items, "2026-06-01", {"sku": "TEA-500", "qty": "10", "rate": "150"})


def test_no_future_dated_entries(items):
    with pytest.raises(InvalidInput, match="future"):
        receive(items, "2026-06-20", {"sku": "TEA-500", "qty": "10", "rate": "150"})


def test_batches_need_numbers_and_ship_earliest_expiry_first(items):
    with pytest.raises(InvalidInput, match="batch"):
        receive(items, "2026-06-01", {"sku": "GT-100", "qty": "10", "rate": "90"})
    receive(
        items,
        "2026-06-01",
        {"sku": "GT-100", "qty": "30", "rate": "90", "batch_no": "B-LATE", "expiry_date": "2027-01-01"},
    )
    receive(
        items,
        "2026-06-02",
        {"sku": "GT-100", "qty": "20", "rate": "95", "batch_no": "B-SOON", "expiry_date": "2026-09-01"},
    )
    c = do(items, "admin", "o2c.create_customer", {"name": "Konkan Retail LLP", "state_code": "27"})
    inv = do(
        items,
        "admin",
        "o2c.create_invoice",
        {"customer_id": c["id"], "date": "2026-06-10", "lines": [{"sku": "GT-100", "qty": "25"}]},
    )
    do(items, "admin", "o2c.submit_invoice", {"invoice_id": inv["id"]})
    left = {b["batch"]: b["qty"] for b in IQ.batch_list(ctx(items))["batches"]}
    assert left == {"B-LATE": D("25")}


def test_shelf_life_sets_expiry_and_expired_stock_does_not_ship(items):
    receive(
        items, "2025-11-01", {"sku": "GT-100", "qty": "10", "rate": "90", "batch_no": "OLD", "mfg_date": "2025-11-01"}
    )
    b = IQ.batch_list(ctx(items))["batches"][0]
    assert b["expiry_date"] == date(2026, 4, 30) and b["state"] == "expired"
    c = do(items, "admin", "o2c.create_customer", {"name": "Konkan Retail LLP", "state_code": "27"})
    inv = do(
        items,
        "admin",
        "o2c.create_invoice",
        {"customer_id": c["id"], "date": "2026-06-10", "lines": [{"sku": "GT-100", "qty": "1"}]},
    )
    with pytest.raises(InvalidState):
        run(items, "admin", "o2c.submit_invoice", {"invoice_id": inv["id"]})
    # A write-off may take it out.
    entry(
        items,
        kind="adjustment",
        warehouse="MAIN",
        reason="Expired batch OLD",
        lines=[{"sku": "GT-100", "batch_no": "OLD", "qty": "-10"}],
    )
    assert summary(items, "GT-100")["qty"] == 0
    assert gl.balances(ctx(items), codes=["5100"]) == {"5100": D("900")}


def test_transfer_moves_stock_at_cost_without_touching_the_books(items):
    do(items, "admin", "inv.create_warehouse", {"code": "DEPOT", "name": "Bhiwandi depot"})
    receive(items, "2026-06-01", {"sku": "TEA-500", "qty": "100", "rate": "150"})
    before = gl.balances(ctx(items))
    entry(
        items,
        kind="transfer",
        date="2026-06-03",
        from_warehouse="MAIN",
        to_warehouse="DEPOT",
        lines=[{"sku": "TEA-500", "qty": "40"}],
    )
    s = summary(items, "TEA-500")
    assert {w["code"]: (w["qty"], w["value"]) for w in s["warehouses"]} == {
        "DEPOT": (D("40"), D("6000")),
        "MAIN": (D("60"), D("9000")),
    }
    assert gl.balances(ctx(items)) == before


def test_count_adjustment_gain_and_loss(items):
    receive(items, "2026-06-01", {"sku": "TEA-500", "qty": "100", "rate": "150"})
    entry(
        items,
        kind="adjustment",
        date="2026-06-05",
        warehouse="MAIN",
        reason="Monthly count",
        lines=[{"sku": "TEA-500", "counted_qty": "97"}],
    )
    assert summary(items, "TEA-500")["qty"] == D("97")
    assert gl.balances(ctx(items), codes=["5100"]) == {"5100": D("450")}
    entry(
        items,
        kind="adjustment",
        date="2026-06-06",
        warehouse="MAIN",
        reason="Found a carton",
        lines=[{"sku": "TEA-500", "qty": "5"}],
    )
    assert summary(items, "TEA-500")["qty"] == D("102")
    assert gl.balances(ctx(items), codes=["5100"]) == {"5100": D("-300")}
    with pytest.raises(InvalidState, match="changes nothing"):
        entry(
            items,
            kind="adjustment",
            date="2026-06-07",
            warehouse="MAIN",
            reason="Recount after audit",
            lines=[{"sku": "TEA-500", "counted_qty": "102"}],
        )
    assert IQ.valuation_check(ctx(items))["difference"] == 0


def test_large_write_off_and_opening_stock_need_the_finance_head(items):
    receive(items, "2026-06-01", {"sku": "TEA-500", "qty": "100", "rate": "150"})
    se = do(
        items,
        "admin",
        "inv.create_stock_entry",
        {
            "kind": "adjustment",
            "date": "2026-06-05",
            "warehouse": "MAIN",
            "reason": "Water damage in the store",
            "lines": [{"sku": "TEA-500", "qty": "-80"}],
        },
    )
    out = run(items, "admin", "inv.submit_stock_entry", {"entry_id": se["id"]})
    assert out.status == "pending_approval" and "stock_write_off" in out.rules
    se = do(
        items,
        "admin",
        "inv.create_stock_entry",
        {
            "kind": "receipt",
            "purpose": "opening",
            "date": "2026-06-05",
            "lines": [{"sku": "TEA-500", "qty": "1", "rate": "150"}],
        },
    )
    out = run(items, "admin", "inv.submit_stock_entry", {"entry_id": se["id"]})
    assert out.status == "pending_approval" and "opening_stock" in out.rules
    do(items, "admin", "inv.submit_stock_entry", {"entry_id": se["id"]}, approvals=[fh2(items)])
    assert gl.balances(ctx(items), codes=["3900"]) == {"3900": D("-150")}


def test_cancel_reverses_only_while_nothing_has_moved_since(items):
    r = receive(items, "2026-06-01", {"sku": "TEA-500", "qty": "100", "rate": "150"})
    r2 = receive(items, "2026-06-02", {"sku": "TEA-500", "qty": "10", "rate": "160"})
    with pytest.raises(InvalidState, match="moved since"):
        do(
            items,
            "admin",
            "inv.cancel_stock_entry",
            {"entry_id": r["id"], "reason": "Wrong supplier"},
            approvals=[fh2(items)],
        )
    do(
        items,
        "admin",
        "inv.cancel_stock_entry",
        {"entry_id": r2["id"], "reason": "Duplicate receipt"},
        approvals=[fh2(items)],
    )
    assert summary(items, "TEA-500")["qty"] == D("100")
    assert gl.balances(ctx(items), codes=["1400"]) == {"1400": D("15000")}
    # A draft is simply discarded.
    d = do(
        items,
        "admin",
        "inv.create_stock_entry",
        {"kind": "receipt", "date": "2026-06-03", "lines": [{"sku": "TEA-500", "qty": "1", "rate": "1"}]},
    )
    out = do(items, "admin", "inv.cancel_stock_entry", {"entry_id": d["id"], "reason": "Not needed"})
    assert out["status"] == "cancelled"


def test_stock_ledger_is_append_only(items):
    receive(items, "2026-06-01", {"sku": "TEA-500", "qty": "10", "rate": "150"})
    s = items.session
    with pytest.raises(Exception, match=r"append.only"), s.begin_nested():
        s.execute(text("UPDATE stock_moves SET qty = 1"))


def test_manual_journals_cannot_touch_the_stock_account(items):
    with pytest.raises(InvalidInput, match="stock ledger"):
        run(
            items,
            "admin",
            "gl.post_journal",
            {
                "date": "2026-06-01",
                "memo": "Stock top-up by hand",
                "lines": [{"account": "1400", "debit": "100"}, {"account": "1200", "credit": "100"}],
            },
        )


def test_locked_period_blocks_stock_entries(items):
    receive(items, "2026-05-10", {"sku": "TEA-500", "qty": "10", "rate": "150"})
    do(items, "admin", "gl.lock_period", {"through": "2026-05-31", "reason": "May close"}, approvals=[fh2(items)])
    with pytest.raises(InvalidState):
        receive(items, "2026-05-31", {"sku": "TEA-500", "qty": "10", "rate": "150"})


def test_storekeeper_role_and_row_level_security(make_company, items):
    s = items.session
    u = provisioning.ensure_user(s, f"store-{items.tenant_id.hex[:6]}@x.test", "Meera Nair", "correct-horse-battery")
    provisioning.add_member(s, items.tenant_id, u, ["storekeeper"])
    items.users["storekeeper"] = u.id
    receive(items, "2026-06-01", {"sku": "TEA-500", "qty": "10", "rate": "150"})
    entry(
        items,
        who="storekeeper",
        kind="adjustment",
        date="2026-06-02",
        warehouse="MAIN",
        reason="Torn pack",
        lines=[{"sku": "TEA-500", "qty": "-1"}],
    )
    with pytest.raises(Forbidden):
        run(
            items,
            "storekeeper",
            "gl.post_journal",
            {
                "date": "2026-06-02",
                "memo": "Not allowed here",
                "lines": [{"account": "6900", "debit": "1"}, {"account": "1200", "credit": "1"}],
            },
        )
    other = make_company()
    assert other.session.execute(select(StockMove)).scalars().all() == []


def test_inventory_off_for_services_pack(make_company):
    svc = make_company(pack="services")
    with pytest.raises(InvalidState, match="does not keep inventory"):
        run(svc, "admin", "inv.create_warehouse", {"code": "X1", "name": "Somewhere"})


def test_reorder_and_expiry_agents_draft_but_do_not_submit(items):
    do(items, "admin", "inv.create_warehouse", {"code": "DEPOT", "name": "Bhiwandi depot"})
    receive(items, "2026-06-01", {"sku": "TEA-500", "qty": "100", "rate": "150"})
    entry(
        items,
        kind="transfer",
        date="2026-06-02",
        from_warehouse="MAIN",
        to_warehouse="DEPOT",
        lines=[{"sku": "TEA-500", "qty": "80"}],
    )
    do(items, "admin", "inv.set_item_stock", {"sku": "TEA-500", "reorder_level": "30", "reorder_qty": "25"})
    receive(
        items, "2026-06-03", {"sku": "GT-100", "qty": "12", "rate": "90", "batch_no": "X1", "expiry_date": "2026-06-10"}
    )
    res = run_agent(ctx(items), "reorder_planner", Trigger("schedule"))
    assert [d["decision"] for d in res.decisions] == ["executed"]
    res = run_agent(ctx(items), "expiry_watcher", Trigger("schedule"))
    assert [d["decision"] for d in res.decisions] == ["executed"]
    drafts = IQ.list_entries(ctx(items), status="draft")
    assert sorted(d["kind"] for d in drafts) == ["adjustment", "transfer"]
    # Nothing moved: drafts wait for a person.
    assert summary(items, "TEA-500", "MAIN")["qty"] == D("20")
    # A second run does not draft again.
    res = run_agent(ctx(items), "reorder_planner", Trigger("schedule"))
    assert res.decisions == []
