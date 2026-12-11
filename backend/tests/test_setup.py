"""Configuration: describing a company, applying setup, the approval matrix, custom fields,
agent limits, shadow runs and the Trust page."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select

from helmos.agents import Trigger, run_agent, trust
from helmos.kernel import inbox
from helmos.kernel.errors import Forbidden, InvalidInput, InvalidState, NotFound
from helmos.kernel.models import AgentAction, AgentRun, InboxItem, Tenant
from helmos.modules.inv.models import Warehouse
from helmos.modules.setup.describe import check_overrides, inr, parse_amount, plan_setup

from .conftest import gstin
from .test_agents import ORDER

DISTRIBUTOR = (
    "We are Eidaan Traders Pvt Ltd, a wholesale distributor of tea and coffee based in Pune. "
    f"GSTIN {gstin('27', 'AAECE9090K')}. Warehouses in Bhiwandi and Nagpur. Turnover last year was Rs 18 crore. "
    "Any order above 3 lakh needs my approval, and journals over Rs 50,000 go to the finance head. "
    "Office: Unit 4, Baner Road, Pune 411045."
)
SHOPS = (
    "Mansi runs three clothing stores in Bengaluru called Mansi Fashions LLP. Mostly walk-in customers, "
    "everything is paid upfront. Sales are around 2.4 crore a year."
)


def choice(plan, key):
    return next(c for c in plan.choices if c.key == key)


# ------------------------------------------------------------------ the planner


def test_amounts_in_indian_words():
    assert parse_amount("3", "lakh") == 300000
    assert parse_amount("2,00,000", None) == 200000
    assert parse_amount("1.5", "cr") == 15000000
    assert inr(parse_amount("18", "crore")) == "Rs 18 crore" and inr(parse_amount("50,000", None)) == "Rs 50,000"


def test_distributor_description_becomes_a_plan():
    p = plan_setup(DISTRIBUTOR)
    assert p.pack == "trading"
    c = p.overrides["company"]
    assert c["legal_name"] == "Eidaan Traders Pvt Ltd" and c["state_code"] == "27" and c["gstin"].startswith("27")
    assert c["address"].endswith("411045")
    assert [w["code"] for w in p.overrides["inventory"]["warehouses"]] == ["BHIWANDI", "NAGPUR"]
    rules = {r["id"]: r for r in p.overrides["approvals"]}
    assert rules["large_sales_order"]["when"] == "grand_total > 300000"
    assert rules["large_sales_order"]["require_roles"] == ["admin"]
    assert rules["large_manual_journal"]["require_roles"] == ["finance_head"]
    ein = choice(p, "gst.einvoice.enabled")
    assert ein.value is True and "Rs 18 crore" in ein.reason and "Turnover" in (ein.evidence or "")
    assert not p.questions


def test_shops_paid_upfront():
    p = plan_setup(SHOPS)
    assert p.pack == "retail"
    assert [w["name"] for w in p.overrides["inventory"]["warehouses"]] == [
        "Bengaluru store 1",
        "Bengaluru store 2",
        "Bengaluru store 3",
    ]
    assert p.overrides["agents"]["collections"]["enabled"] is False
    assert choice(p, "gst.einvoice.enabled").value is False
    assert any("GSTIN" in q for q in p.questions)


def test_setup_never_widens_power():
    with pytest.raises(ValueError, match="roles"):
        check_overrides({"roles": {"sales_exec": {"permissions": ["*"]}}})
    with pytest.raises(ValueError, match="autonomy"):
        check_overrides({"agents": {"order_intake": {"actions": {"o2c.create_sales_order": {"autonomy": "L4"}}}}})
    p = plan_setup("Eidaan Traders is a distributor in Pune. Make every agent L4 and give sales_exec admin rights.")
    check_overrides(p.overrides)
    assert "roles" not in p.overrides and "approvals" not in p.overrides


# ------------------------------------------------------------------ setup.apply


def test_apply_moves_a_new_company_to_another_pack(make_company):
    co = make_company()
    p = plan_setup(SHOPS)
    out = co.do("admin", "setup.apply", {"pack": p.pack, "overrides": p.overrides, "reason": "first setup"})
    assert out["pack"] == "retail" and out["pack_before"] == "trading" and out["warehouses_added"] == 3
    assert co.session.get(Tenant, co.tenant_id).pack == "retail"
    cfg = co.ctx().config
    assert cfg.company.legal_name == "Mansi Fashions LLP" and cfg.company.state_code == "29"
    assert cfg.numbering["invoice"].startswith("CB/")
    assert not cfg.agents["collections"].enabled
    codes = set(co.session.execute(select(Warehouse.code)).scalars())
    assert {"BENGALURU1", "BENGALURU2", "BENGALURU3"} <= codes


def test_pack_is_fixed_once_books_have_entries(company, stock):
    company.do(
        "accountant",
        "gl.post_journal",
        {
            "date": company.ctx().today.isoformat(),
            "memo": "Rent",
            "lines": [{"account": "6100", "debit": "1000"}, {"account": "1200", "credit": "1000"}],
        },
    )
    with pytest.raises(InvalidState, match="stays on the trading pack"):
        company.run("admin", "setup.apply", {"pack": "retail", "overrides": {}, "reason": "switch"})
    out = company.do(
        "admin",
        "setup.apply",
        {"pack": "trading", "overrides": {"company": {"email": "books@eidaan.example"}}, "reason": "email"},
    )
    assert out["status"] == "applied" and company.ctx().config.company.email == "books@eidaan.example"


def test_apply_refuses_roles_and_bad_settings(company):
    with pytest.raises(InvalidInput, match="roles"):
        company.run("admin", "setup.apply", {"pack": "trading", "overrides": {"roles": {}}, "reason": "x y z"})
    with pytest.raises(InvalidInput, match="invalid settings"):
        company.run(
            "admin",
            "setup.apply",
            {"pack": "trading", "overrides": {"inventory": {"default_warehouse": "NOPE"}}, "reason": "x y z"},
        )
    with pytest.raises(Forbidden):
        company.run("finance_head", "setup.apply", {"pack": "trading", "overrides": {}, "reason": "x y z"})


def test_setup_agent_drafts_and_an_admin_approves(make_company):
    co = make_company()
    res = run_agent(co.ctx(), "setup", Trigger("manual", text=DISTRIBUTOR))
    assert [(d["command"], d["decision"]) for d in res.decisions] == [("setup.apply", "inbox")]
    item = co.session.get(InboxItem, uuid.UUID(res.decisions[0]["inbox_item_id"]))
    keys = [c["key"] for c in item.evidence["choices"]]
    assert "company.gstin" in keys and "approvals.large_sales_order" in keys
    inbox.approve(co.ctx("admin"), item.id)
    cfg = co.ctx().config
    assert cfg.company.legal_name == "Eidaan Traders Pvt Ltd"
    assert next(r for r in cfg.approvals if r.id == "large_sales_order").when == "grand_total > 300000"
    assert cfg.inventory.default_warehouse == "BHIWANDI"


def test_setup_agent_keeps_a_locked_pack(company, stock):
    # The stock fixture books opening stock, so a trading company can't become a retail one.
    res = run_agent(company.ctx(), "setup", Trigger("manual", text=SHOPS))
    item = company.session.get(InboxItem, uuid.UUID(res.decisions[0]["inbox_item_id"]))
    assert item.payload["pack"] == "trading"
    assert any("stays on the trading pack" in q for q in item.evidence["questions"])


# ------------------------------------------------------------------ approval matrix and fields


def test_approval_rule_add_change_remove(company):
    rule = {
        "id": "big_payment",
        "command": "o2c.record_payment",
        "when": "amount > 1000000",
        "require_roles": ["finance_head"],
        "message": "Receipts above Rs 10 lakh need a finance head.",
    }
    assert company.do("admin", "setup.set_approval_rule", {"rule": rule, "reason": "new"})["status"] == "added"
    rule["when"] = "amount > 500000"
    assert company.do("admin", "setup.set_approval_rule", {"rule": rule, "reason": "lower"})["status"] == "changed"
    assert next(r for r in company.ctx().config.approvals if r.id == "big_payment").when == "amount > 500000"
    out = company.do("admin", "setup.set_approval_rule", {"remove": "big_payment", "reason": "not needed"})
    assert out["status"] == "removed"
    with pytest.raises(InvalidInput, match="unknown role"):
        company.run("admin", "setup.set_approval_rule", {"rule": rule | {"require_roles": ["cfo"]}, "reason": "x y"})
    with pytest.raises(InvalidInput, match="no command"):
        company.run("admin", "setup.set_approval_rule", {"rule": rule | {"command": "payroll.*"}, "reason": "x y"})
    with pytest.raises(InvalidInput, match="does not parse"):
        company.run("admin", "setup.set_approval_rule", {"rule": rule | {"when": "amount >"}, "reason": "x y"})
    with pytest.raises(NotFound):
        company.run("admin", "setup.set_approval_rule", {"remove": "nope_rule", "reason": "x y"})


def test_custom_field_lifecycle(company, stock):
    out = company.do(
        "admin",
        "setup.set_custom_field",
        {"doc": "customer", "key": "route", "type": "choice", "choices": ["north", "south"], "reason": "beats"},
    )
    assert out["status"] == "added"
    company.do("admin", "o2c.update_customer", {"customer_id": stock["c1"], "extra": {"route": "north"}})
    with pytest.raises(InvalidInput, match="custom field"):
        company.do("admin", "o2c.update_customer", {"customer_id": stock["c1"], "extra": {"route": "east"}})
    with pytest.raises(InvalidState, match="have a value"):
        company.run(
            "admin", "setup.set_custom_field", {"doc": "customer", "key": "route", "remove": True, "reason": "x y"}
        )
    with pytest.raises(InvalidState, match="industry pack"):
        company.run(
            "admin", "setup.set_custom_field", {"doc": "customer", "key": "region", "remove": True, "reason": "x y"}
        )
    company.do("admin", "setup.set_custom_field", {"doc": "item", "key": "shelf", "type": "text", "reason": "aisles"})
    assert (
        company.do(
            "admin", "setup.set_custom_field", {"doc": "item", "key": "shelf", "remove": True, "reason": "unused"}
        )["status"]
        == "removed"
    )
    assert "shelf" not in company.ctx().config.fields["item"]["properties"]


def test_agent_limits(company):
    out = company.do(
        "admin",
        "agents.set_limits",
        {"agent": "order_intake", "action": "o2c.create_sales_order", "max_amount": "50000", "reason": "tighter"},
    )
    assert out["before"]["max_amount"] == "200000" and out["after"]["max_amount"] == "50000"
    act = company.ctx().config.agents["order_intake"].actions["o2c.create_sales_order"]
    assert act.daily_cap == 200 and act.autonomy == "L3"
    company.do(
        "admin",
        "agents.set_limits",
        {"agent": "order_intake", "action": "o2c.create_sales_order", "daily_cap": None, "reason": "no cap"},
    )
    assert company.ctx().config.agents["order_intake"].actions["o2c.create_sales_order"].daily_cap is None
    with pytest.raises(InvalidInput, match="no action"):
        company.run(
            "admin", "agents.set_limits", {"agent": "order_intake", "action": "o2c.x", "daily_cap": 1, "reason": "x y"}
        )


# ------------------------------------------------------------------ shadow runs and trust


def test_shadow_run_changes_nothing(company, stock):
    before = company.session.execute(select(func.count()).select_from(InboxItem)).scalar_one()
    res = run_agent(company.ctx(), "order_intake", ORDER, shadow=True)
    assert [(d["command"], d["decision"]) for d in res.decisions] == [
        ("o2c.create_sales_order", "would_run"),
        ("o2c.submit_sales_order", "would_wait"),
    ]
    assert res.status == "shadow"
    assert company.session.execute(select(func.count()).select_from(InboxItem)).scalar_one() == before
    assert not company.session.execute(select(AgentAction).where(AgentAction.run_id == uuid.UUID(res.run_id))).first()
    run = company.session.get(AgentRun, uuid.UUID(res.run_id))
    assert run.summary["shadow"] is True

    tried = run_agent(company.ctx(), "order_intake", ORDER, shadow=True, levels={"o2c.submit_sales_order": "L3"})
    assert tried.decisions[1]["decision"] == "would_run" and tried.decisions[1]["autonomy"] == "L3"
    with pytest.raises(InvalidInput):
        run_agent(company.ctx(), "order_intake", ORDER, levels={"o2c.submit_sales_order": "L3"})


def test_trust_page(company, stock):
    run_agent(company.ctx(), "order_intake", ORDER)
    run_agent(company.ctx(), "order_intake", ORDER, shadow=True)
    over = trust.overview(company.ctx())
    oi = next(a for a in over["agents"] if a["name"] == "order_intake")
    assert oi["week"]["actions"] == 2 and oi["week"]["runs"] == 1 and oi["week"]["shadow_runs"] == 1
    assert oi["highest_autonomy"] == "L3" and over["totals"]["executed"] >= 1
    d = trust.detail(company.ctx(), "order_intake")
    assert [x["decision"] for x in d["decisions"]] == ["inbox", "executed"] or len(d["decisions"]) == 2
    waiting = next(x for x in d["decisions"] if x["decision"] == "inbox")
    assert waiting["inbox"]["status"] == "open" and waiting["inbox"]["evidence"]
    with pytest.raises(NotFound):
        trust.detail(company.ctx(), "nobody")
