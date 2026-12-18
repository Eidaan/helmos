"""Production depth: work centres, routings, operation confirmations, cost comparison and capacity."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest

from helmos.kernel import commands as bus
from helmos.kernel.errors import InvalidInput, InvalidState
from helmos.modules.ledger import service as gl
from helmos.modules.ledger.models import JournalEntry
from helmos.modules.mfg import queries as MQ
from helmos.modules.mfg.models import OperationConfirmation

TODAY = date(2026, 6, 15)


def ctx(company, who="admin", today=TODAY):  # type: ignore[no-untyped-def]
    c = company.ctx(who)
    c.now = datetime(today.year, today.month, today.day, 9, 30, tzinfo=UTC)
    return c


def run(company, name, payload, who="admin", today=TODAY):  # type: ignore[no-untyped-def]
    return bus.execute(ctx(company, who, today), name, payload)


def do(company, name, payload, who="admin", today=TODAY):  # type: ignore[no-untyped-def]
    out = run(company, name, payload, who, today)
    assert out.status == "done", out
    return out.result


def wip(company) -> D:  # type: ignore[no-untyped-def]
    return gl.balances(ctx(company), codes=["1450"]).get("1450", D("0"))


@pytest.fixture
def plant(make_company):  # type: ignore[no-untyped-def]
    """Tea gift boxes: weighed and filled on the assembly line, then checked and packed."""
    c = make_company("manufacturing")
    for sku, name, rate, hsn in (
        ("LEAF", "Tea leaf, kg", "400", "0902"),
        ("TIN", "Gift tin", "60", "7310"),
        ("BOX", "Tea gift box", "900", "2101"),
    ):
        do(c, "o2c.create_item", {"sku": sku, "name": name, "hsn": hsn, "rate": rate, "gst_rate": "5"})
    se = do(
        c,
        "inv.create_stock_entry",
        {
            "kind": "receipt",
            "date": "2026-06-01",
            "warehouse": "STORES",
            "lines": [{"sku": "LEAF", "qty": "100", "rate": "200"}, {"sku": "TIN", "qty": "200", "rate": "40"}],
        },
    )
    do(c, "inv.submit_stock_entry", {"entry_id": se["id"]})
    do(
        c,
        "mfg.create_bom",
        {
            "sku": "BOX",
            "lines": [{"sku": "LEAF", "qty": "0.5"}, {"sku": "TIN", "qty": "1"}],
            "operations": [
                # ASSY costs 220 + 150 = 370 an hour; QC 260 + 60 = 320.
                {"work_centre": "ASSY", "description": "Weigh and fill", "setup_minutes": "30", "run_minutes": "6"},
                {"work_centre": "QC", "description": "Check and seal", "run_minutes": "3"},
            ],
        },
    )
    return c


def new_wo(company, qty="20", **kw):  # type: ignore[no-untyped-def]
    w = do(company, "mfg.create_work_order", {"sku": "BOX", "qty": qty, **kw})
    do(company, "mfg.release_work_order", {"work_order_id": w["id"]})
    return w


def test_pack_seeds_work_centres_and_routing_costs_the_conversion(plant) -> None:  # type: ignore[no-untyped-def]
    wcs = {r["code"]: r for r in MQ.list_work_centres(ctx(plant))["rows"]}
    assert set(wcs) == {"CUT", "ASSY", "QC", "PACK"}
    assert wcs["ASSY"]["rate"] == D("370") and wcs["ASSY"]["cost_centre"] == "PROD"
    assert wcs["ASSY"]["weekly_hours"] == D("48")
    b = MQ.bom_detail(ctx(plant), MQ.list_boms(ctx(plant))[0]["code"])
    # One box: 0.5 h setup + 0.1 h run at 370, and 0.05 h at 320.
    assert [o["seq"] for o in b["operations"]] == [10, 20]
    assert b["cost"]["conversion_per_unit"] == D("0.5") * 370 + D("0.1") * 370 + D("0.05") * 320
    assert b["cost"]["material_per_unit"] == D("140.00")


def test_confirmations_charge_hours_to_wip_and_flow_through_operations(plant) -> None:  # type: ignore[no-untyped-def]
    w = new_wo(plant)
    wid = w["id"]
    d = MQ.get_work_order(ctx(plant), wid)
    ops = d["operations"]
    assert ops[0]["planned_setup_hours"] == D("0.500") and ops[0]["planned_run_hours"] == D("2.000")
    assert d["cost"]["planned_conversion"] == D("2.5") * 370 + D("1") * 320
    assert d["cost"]["planned_material"] == D("2800.00")
    do(plant, "mfg.issue_materials", {"work_order_id": wid})
    # Operation 20 cannot run before 10 has passed anything on.
    with pytest.raises(InvalidState, match="can take 0"):
        run(plant, "mfg.confirm_operation", {"work_order_id": wid, "seq": 20, "qty_good": "5"})
    c = do(plant, "mfg.confirm_operation", {"work_order_id": wid, "seq": 10, "qty_good": "12", "operator": "Eidaan"})
    # Standard time for 12: setup 0.5 h + 1.2 h run, at 370.
    assert D(c["hours"]) == D("1.700") and D(c["cost"]) == D("629.00")
    conf = plant.session.get(OperationConfirmation, uuid.UUID(c["id"]))
    je = plant.session.get(JournalEntry, conf.journal_entry_id)
    credit = next(ln for ln in je.lines if ln.credit)
    assert credit.account_code == "5300" and credit.cost_centre == "PROD"
    assert wip(plant) == D("2800.00") + D("629.00") == MQ.wip_check(ctx(plant))["work_orders"]
    # A second report on the same step books no setup again, and its own hours when given.
    do(
        plant,
        "mfg.confirm_operation",
        {
            "work_order_id": wid,
            "seq": 10,
            "qty_good": "7",
            "qty_scrap": "1",
            "scrap_reason": "Tin dented",
            "run_hours": "1.1",
            "final": True,
        },
    )
    with pytest.raises(InvalidInput, match="why"):
        run(plant, "mfg.confirm_operation", {"work_order_id": wid, "seq": 20, "qty_scrap": "1"})
    with pytest.raises(InvalidState, match="can take 19"):
        run(plant, "mfg.confirm_operation", {"work_order_id": wid, "seq": 20, "qty_good": "20"})
    do(plant, "mfg.confirm_operation", {"work_order_id": wid, "seq": 20, "qty_good": "15"})
    # Only what the last step passed as good can be received.
    with pytest.raises(InvalidState, match="passed 15"):
        run(plant, "mfg.complete_work_order", {"work_order_id": wid, "qty": "16"})
    out = do(plant, "mfg.complete_work_order", {"work_order_id": wid, "qty": "15"})
    d = MQ.get_work_order(ctx(plant), wid)
    assert d["scrap_qty"] == D("1.000")
    assert MQ.wip_check(ctx(plant))["difference"] == 0
    conv = d["cost"]["conversion_confirmed"]
    assert D(out["value"]) > 0 and d["cost"]["conversion_absorbed"] == (conv * 15 / 20).quantize(D("0.01"))
    do(plant, "mfg.confirm_operation", {"work_order_id": wid, "seq": 20, "qty_good": "4", "final": True})
    do(plant, "mfg.complete_work_order", {"work_order_id": wid, "qty": "4"})
    closed = do(plant, "mfg.close_work_order", {"work_order_id": wid, "reason": "One box short, tin dented"})
    # The scrapped box's materials and hours are what is left: they become the variance.
    assert D(closed["variance"]) > 0
    assert wip(plant) == 0 and MQ.wip_check(ctx(plant))["difference"] == 0


def test_cancel_a_confirmation_takes_its_hours_back(plant) -> None:  # type: ignore[no-untyped-def]
    wid = new_wo(plant, "10")["id"]
    c1 = do(plant, "mfg.confirm_operation", {"work_order_id": wid, "seq": 10, "qty_good": "10", "final": True})
    c2 = do(plant, "mfg.confirm_operation", {"work_order_id": wid, "seq": 20, "qty_good": "4"})
    # Operation 10's units have moved on, so its confirmation cannot be taken back yet.
    with pytest.raises(InvalidState, match="moved on"):
        run(plant, "mfg.cancel_confirmation", {"confirmation_id": c1["id"], "reason": "Booked twice"})
    before = wip(plant)
    do(plant, "mfg.cancel_confirmation", {"confirmation_id": c2["id"], "reason": "Wrong order"})
    assert wip(plant) == before - D(c2["cost"])
    with pytest.raises(InvalidState, match="already cancelled"):
        run(plant, "mfg.cancel_confirmation", {"confirmation_id": c2["id"], "reason": "Again"})
    d = MQ.get_work_order(ctx(plant), wid)
    op20 = d["operations"][1]
    assert op20["qty_good"] == 0 and op20["status"] == "pending" and op20["cost"] == 0
    assert [c["cancelled"] for c in d["confirmations"]] == [False, True, False]
    do(plant, "mfg.cancel_confirmation", {"confirmation_id": c1["id"], "reason": "Booked on the wrong day"})
    assert wip(plant) == 0 and d["operations"][0]["status"] == "done"
    assert MQ.get_work_order(ctx(plant), wid)["operations"][0]["status"] == "pending"


def test_cost_comparison_splits_quantity_price_and_efficiency(plant) -> None:  # type: ignore[no-untyped-def]
    wid = new_wo(plant, "10")["id"]
    do(
        plant,
        "mfg.issue_materials",
        {"work_order_id": wid, "lines": [{"sku": "LEAF", "qty": "5.5"}, {"sku": "TIN", "qty": "10"}]},
    )
    do(
        plant,
        "mfg.confirm_operation",
        {"work_order_id": wid, "seq": 10, "qty_good": "10", "run_hours": "1.5", "final": True},
    )
    do(plant, "mfg.confirm_operation", {"work_order_id": wid, "seq": 20, "qty_good": "10", "final": True})
    do(plant, "mfg.complete_work_order", {"work_order_id": wid, "qty": "10"})
    cmp_ = MQ.get_work_order(ctx(plant), wid)["comparison"]
    rows = {r["label"].split()[0]: r for r in cmp_["rows"]}
    # Half a kilo of leaf over the BOM at 200 a kilo.
    assert rows["LEAF"]["quantity_variance"] == D("100.00") and rows["LEAF"]["price_variance"] == 0
    # Weigh and fill took 1.5 h against 1.0 h standard (setup was booked at its standard 0.5 h).
    assert rows["10"]["target_qty"] == D("1.500") and rows["10"]["actual_qty"] == D("2.000")
    assert rows["10"]["efficiency_variance"] == D("185.00")
    assert rows["20"]["efficiency_variance"] == 0
    assert cmp_["variance"] == D("285.00")
    assert cmp_["actual"] == cmp_["target"] + D("285.00")


def test_capacity_and_queue(plant) -> None:  # type: ignore[no-untyped-def]
    due = TODAY + timedelta(days=8)
    firm = new_wo(plant, "40", due_date=due.isoformat())
    do(plant, "mfg.create_work_order", {"sku": "BOX", "qty": "20", "due_date": due.isoformat()})
    cap = MQ.capacity(ctx(plant), weeks=4)
    assy = next(r for r in cap["rows"] if r["code"] == "ASSY")
    week = (due - (TODAY - timedelta(days=TODAY.weekday()))).days // 7
    assert assy["weeks"][week]["firm"] == D("4.500")  # 0.5 setup + 40 x 0.1
    assert assy["weeks"][week]["draft"] == D("2.500")
    assert assy["weeks"][week]["capacity"] == D("48")
    q = MQ.dispatch(ctx(plant), "ASSY")
    assert [r["number"] for r in q["rows"]] == [firm["number"]]  # drafts are not on the shop floor yet
    assert q["rows"][0]["ready_qty"] == D("40")
    qc = MQ.dispatch(ctx(plant), "QC")
    assert qc["rows"][0]["ready_qty"] == 0


def test_work_centre_master_and_routing_changes(plant) -> None:  # type: ignore[no-untyped-def]
    do(
        plant,
        "mfg.create_work_centre",
        {
            "code": "LASER",
            "name": "Laser engraver",
            "cost_centre": "PROD",
            "labour_rate": "200",
            "overhead_rate": "500",
        },
    )
    with pytest.raises(InvalidState, match="already exists"):
        run(plant, "mfg.create_work_centre", {"code": "LASER", "name": "Another"})
    with pytest.raises(InvalidInput, match="unknown cost centre"):
        run(plant, "mfg.create_work_centre", {"code": "X1", "name": "Nowhere", "cost_centre": "NOPE"})
    with pytest.raises(InvalidState, match="routes through ASSY"):
        run(plant, "mfg.update_work_centre", {"code": "ASSY", "is_active": False})
    do(plant, "mfg.update_work_centre", {"code": "LASER", "labour_rate": "250"})
    code = MQ.list_boms(ctx(plant))[0]["code"]
    out = do(
        plant,
        "mfg.set_bom_routing",
        {
            "code": code,
            "operations": [{"work_centre": "LASER", "description": "Engrave the lid", "run_minutes": "2"}],
            "reason": "Lids are engraved now",
        },
    )
    assert out["operations"] == 1
    # A work order raised earlier keeps its two steps; a new one gets the new routing.
    with pytest.raises(InvalidInput, match="takes no time"):
        run(
            plant,
            "mfg.set_bom_routing",
            {"code": code, "operations": [{"work_centre": "QC", "description": "Look"}], "reason": "test"},
        )
    flat = do(
        plant,
        "mfg.set_bom_routing",
        {"code": code, "operations": [], "conversion_cost": "30", "reason": "Back to flat"},
    )
    assert flat["operations"] == 0 and D(flat["conversion_per_unit"]) == D("30.00")
    w = new_wo(plant, "5")
    with pytest.raises(InvalidState, match="no routing"):
        run(plant, "mfg.confirm_operation", {"work_order_id": w["id"], "seq": 10, "qty_good": "5"})
    # Without a routing the old flow still works: finish straight away with backflush.
    do(plant, "mfg.complete_work_order", {"work_order_id": w["id"], "qty": "5"})
    assert MQ.wip_check(ctx(plant))["difference"] == 0
