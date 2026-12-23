from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from helmos.api.app import create_app

from .conftest import PASSWORD


@pytest.fixture
def api(company, stock):
    company.session.commit()
    client = TestClient(create_app())
    slug_email = {}
    for role in ("admin", "sales_exec", "sales_manager", "viewer", "accountant", "finance_head"):
        from helmos.kernel.models import User

        slug_email[role] = company.session.get(User, company.users[role]).email

    def login(role: str) -> dict[str, str]:
        r = client.post("/api/auth/login", json={"email": slug_email[role], "password": PASSWORD})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['token']}"}

    client.login = login  # type: ignore[attr-defined]
    return client


def test_login_and_me(api):
    h = api.login("sales_exec")
    me = api.get("/api/auth/me", headers=h).json()
    assert me["roles"] == ["sales_exec"] and me["company"]["name"] == "Test Traders"
    assert api.post("/api/auth/login", json={"email": "nobody@x.test", "password": "nope"}).status_code == 401
    assert api.get("/api/auth/me").status_code == 401


def test_command_flow_and_money_as_strings(api, stock):
    h = api.login("sales_exec")
    r = api.post(
        "/api/commands/o2c.create_sales_order",
        headers=h,
        json={"customer_id": stock["c1"], "lines": [{"sku": "TEA-500", "qty": "3"}]},
    )
    assert r.status_code == 200 and r.json()["status"] == "done"
    so_id = r.json()["result"]["id"]
    doc = api.get(f"/api/docs/sales_orders/{so_id}", headers=h).json()
    assert doc["grand_total"] == "756.00" and doc["activity"][0]["command"] == "o2c.create_sales_order"
    bad = api.post("/api/commands/o2c.create_sales_order", headers=h, json={"customer_id": stock["c1"], "lines": []})
    assert bad.status_code == 422 and bad.json()["error"] == "invalid_input"
    nope = api.post("/api/commands/o2c.record_payment", headers=h, json={"customer_id": stock["c1"], "amount": "1"})
    assert nope.status_code == 403
    assert api.get("/api/audit", headers=h).status_code == 403  # sales has no audit access


def test_inbox_round_trip(api, stock):
    h = api.login("sales_exec")
    out = api.post(
        "/api/agents/order_intake/run",
        headers=api.login("sales_manager"),
        json={
            "type": "email",
            "sender": "accounts@konkan.example",
            "subject": "PO 9",
            "text": "10 x TEA-500\n2 x MUG-01",
        },
    ).json()
    assert [d["decision"] for d in out["decisions"]] == ["executed", "inbox"]
    items = api.get("/api/inbox", headers=h).json()
    assert items and items[0]["source"] == "order_intake" and items[0]["can_decide"] is True
    item_id = out["decisions"][1]["inbox_item_id"]
    detail = api.get(f"/api/inbox/{item_id}", headers=h).json()
    assert "properties" in detail["schema"]
    ok = api.post(f"/api/inbox/{item_id}/approve", headers=h, json={"note": "fine"})
    assert ok.status_code == 200 and ok.json()["outcome"]["status"] == "done"
    again = api.post(f"/api/inbox/{item_id}/approve", headers=h, json={})
    assert again.status_code == 409
    trace = api.get(f"/api/agent-runs/{out['run_id']}", headers=api.login("admin")).json()
    assert [s["name"] for s in trace["steps"]][-1] == "finish" and trace["actions"][1]["outcome"] == "approved"


def test_reports_today_agents_and_audit(api):
    h = api.login("admin")
    assert api.get("/api/today", headers=h).json()["inbox_open"] == 0
    assert api.get("/api/reports/ageing", headers=h).status_code == 200
    assert api.get("/api/reports/trial-balance", headers=h).json()["balanced"] is True
    agents = {a["name"] for a in api.get("/api/agents", headers=h).json()}
    assert {"order_intake", "collections", "credit_guard", "quote_drafter", "ask"} <= agents
    detail = api.get("/api/agents/order_intake", headers=h).json()
    assert detail["actions"]["o2c.submit_sales_order"]["next"]["allowed"] is False
    assert api.get("/api/audit/verify", headers=h).json()["ok"] is True
    blocked = api.patch(
        "/api/config",
        headers=h,
        json={
            "patch": {"agents": {"order_intake": {"actions": {"o2c.submit_sales_order": {"autonomy": "L4"}}}}},
            "reason": "skip the bar",
        },
    )
    assert blocked.status_code == 403
    ask = api.post(
        "/api/agents/ask/run", headers=api.login("viewer"), json={"type": "question", "text": "sales this month"}
    )
    assert ask.json()["answer"]["intent"] == "sales"


def test_inventory_reads(api, stock):
    h = api.login("sales_exec")
    st = api.get("/api/inventory/stock", headers=h).json()
    tea = next(i for i in st["items"] if i["sku"] == "TEA-500")
    assert tea["qty"] == "1000.000" and tea["warehouses"][0]["code"] == "MAIN"
    led = api.get("/api/inventory/items/TEA-500/ledger", headers=h).json()
    assert led["closing"]["qty"] == "1000.000" and led["lines"][0]["source"]["kind"] == "receipt"
    entries = api.get("/api/inventory/entries", headers=h).json()
    one = api.get(f"/api/inventory/entries/{entries[0]['id']}", headers=h).json()
    assert one["lines"] and one["journals"]
    assert api.get("/api/inventory/valuation", headers=h).json()["difference"] == "0.00"
    assert api.get("/api/inventory/batches", headers=h).status_code == 200
    assert api.get("/api/inventory/warehouses", headers=h).json()[0]["is_default"] is True
    assert (
        api.get("/api/gl/close", headers=api.login("accountant")).json()["checks"]["inventory"]["difference"] == "0.00"
    )
    assert api.get("/api/inventory/stock").status_code == 401


def test_gst_reads(api, company, stock):
    from helmos.kernel.settings import update_overrides

    from .test_gst import CO_GSTIN, ctx

    update_overrides(
        ctx(company),
        {
            "company": {
                "gstin": CO_GSTIN,
                "legal_name": "Test Traders Pvt Ltd",
                "address": "Plot 14, Hadapsar Industrial Estate, Pune 411013",
            }
        },
        "test",
    )
    company.session.commit()
    h = api.login("accountant")
    api.post(
        "/api/commands/o2c.update_customer",
        headers=api.login("admin"),
        json={"customer_id": stock["c2"], "billing_address": "12 Residency Road, Bengaluru 560025"},
    )
    inv = api.post(
        "/api/commands/o2c.create_invoice",
        headers=h,
        json={"customer_id": stock["c2"], "lines": [{"sku": "KETTLE-2L", "qty": "2"}]},
    ).json()["result"]
    inv = api.post("/api/commands/o2c.submit_invoice", headers=h, json={"invoice_id": inv["id"]}).json()["result"]
    ready = api.post("/api/commands/gst.prepare_einvoice", headers=h, json={"invoice_id": inv["id"]}).json()
    assert ready["result"]["status"] == "ready"

    e = api.get("/api/gst/einvoices", headers=h).json()
    assert e["enabled"] and e["counts"] == {"ready": 1}
    assert api.get(f"/api/gst/einvoices/{inv['id']}", headers=h).json()["payload"]["DocDtls"]["No"] == inv["number"]
    period = e["invoices"][0]["date"][:7]
    g = api.get("/api/gst/gstr1", headers=h, params={"period": period}).json()
    assert "json" not in g and g["einvoice_missing"] == [inv["number"]]
    f = api.get(f"/api/gst/gstr1/{period}.json", headers=h)
    assert f.status_code == 200 and "attachment" in f.headers["content-disposition"]
    assert f.json()["gstin"] == CO_GSTIN and f.json()["b2b"][0]["ctin"]
    assert api.get("/api/gst/gstr1", headers=h, params={"period": "2026-13"}).status_code == 422
    assert api.get("/api/gst/inward", headers=h).json()["invoices"] == []
    assert api.get("/api/gst/gstr2b", headers=h).json() == []
    assert api.get(f"/api/gst/gstr2b/{period}", headers=h).json()["imported"] is False
    assert len(api.get("/api/gst/returns", headers=h, params={"months": 3}).json()) == 6
    assert "by_quarter" in api.get("/api/gst/tds", headers=h).json()
    assert api.get("/api/gst/overview", headers=h).json()["einvoice"]["counts"] == {"ready": 1}
    assert api.get("/api/gst/overview", headers=api.login("sales_exec")).status_code == 403


def test_configuration_reads(api, company, stock):
    h = api.login("admin")
    text = (
        "Mansi runs three clothing stores in Bengaluru called Mansi Fashions LLP. Walk-in customers, "
        "everything is paid upfront. Sales are around 2.4 crore a year."
    )
    plan = api.post("/api/setup/preview", headers=h, json={"text": text}).json()
    assert plan["pack"] == "retail" and plan["pack_locked"] is True  # the stock fixture booked opening stock
    pack = next(c for c in plan["choices"] if c["key"] == "pack")
    assert pack["current"] == "trading" and pack["changes"] is True
    assert {p["name"] for p in plan["packs"]} == {"trading", "retail", "manufacturing", "services"}
    assert api.post("/api/setup/preview", headers=h, json={"text": "too short"}).status_code == 422
    assert api.post("/api/setup/preview", headers=api.login("sales_exec"), json={"text": text}).status_code == 403

    shadow = api.post(
        "/api/agents/order_intake/shadow",
        headers=h,
        json={
            "type": "email",
            "sender": "accounts@konkan.example",
            "text": "please send 10 boxes Assam tea 500 g",
            "levels": {"o2c.submit_sales_order": "L3"},
        },
    ).json()
    assert shadow["status"] == "shadow" and {d["decision"] for d in shadow["decisions"]} <= {"would_run", "would_wait"}

    t = api.get("/api/trust", headers=h).json()
    assert {a["name"] for a in t["agents"]} >= {"order_intake", "setup", "gst_watch"}
    assert api.get("/api/trust/order_intake", headers=h).json()["week"]["shadow_runs"] == 1
    assert api.get("/api/trust/nobody", headers=h).status_code == 404

    ev = api.get("/api/agents/setup/evals", headers=h).json()
    assert ev["suites"][0]["suite"] == "setup_v1" and len(ev["suites"][0]["cases"]) >= 8
    assert ev["suites"][0]["cases"][0]["input"].startswith("We are Eidaan Traders")

    r = api.post(
        "/api/commands/setup.set_custom_field",
        headers=h,
        json={"doc": "item", "key": "aisle", "type": "text", "max_length": 10, "reason": "store layout"},
    )
    assert r.status_code == 200 and r.json()["result"]["schema"] == {"type": "string", "maxLength": 10}
    bad = api.patch(
        "/api/config", headers=h, json={"patch": {"inventory": {"default_warehouse": "X"}}, "reason": "x y"}
    )
    assert bad.status_code == 422 and "invalid settings" in bad.json()["message"]


def test_fixed_asset_and_recurring_reads(api, company):
    from .test_assets import do, fund_clearing, laptop

    fund_clearing(company, "120000")
    aid = laptop(company)
    do(company, "gl.capitalise_asset", {"asset_id": aid, "date": "2026-07-10"})
    company.session.commit()
    h = api.login("accountant")
    reg = api.get("/api/gl/assets", headers=h).json()
    assert [r["status"] for r in reg["rows"]] == ["active"] and reg["runs"] == []
    assert reg["next_run"] == "2026-07-31"
    assert api.get("/api/gl/assets?status=draft", headers=h).json()["rows"] == []
    one = api.get(f"/api/gl/assets/{aid}", headers=h).json()
    assert one["journals"] and one["forecast"] and one["activity"]
    prev = api.get("/api/gl/assets/preview?period_end=2026-07-31", headers=h).json()
    assert prev["problem"] is None and prev["lines"][0]["asset_id"] == aid
    assert api.get("/api/gl/recurring", headers=h).json() == {"rows": [], "due": 0, "due_reversals": []}
    close = api.get("/api/gl/close", headers=h).json()
    assert close["month_end"]["depreciation"]["can_run"] is True
    assert api.get("/api/gl/assets", headers=api.login("sales_exec")).status_code == 403


def test_cost_centre_and_budget_reads(api, company):
    from .test_controlling import do, expense

    expense(company, "12000", "6100", "WH")
    b = do(
        company,
        "gl.save_budget",
        {"fy_start": "2026-04-01", "lines": [{"account": "6100", "cost_centre": "WH", "annual": "120000"}]},
    )
    do(company, "gl.approve_budget", {"id": b["id"]}, who="finance_head")
    company.session.commit()
    h = api.login("accountant")
    cc = api.get("/api/gl/cost-centres?as_of=2026-12-15", headers=h).json()
    wh = next(r for r in cc["rows"] if r["code"] == "WH")
    assert wh["expense"] == "12000.00" and cc["fy_label"] == "2026-27"
    pnl = api.get("/api/gl/cost-centres/pnl?start=2026-04-01&end=2026-12-15", headers=h).json()
    assert any(r["account"] == "6100" and r["by_centre"]["WH"] == "12000.00" for r in pnl["rows"])
    bva = api.get("/api/gl/budgets/actuals?fy_start=2026-04-01&through=2026-11-30", headers=h).json()
    assert bva["budget"]["status"] == "approved" and bva["rows"][0]["actual_ytd"] == "12000.00"
    assert api.get("/api/gl/budgets/actuals?centre=WH&fy_start=2026-04-01", headers=h).status_code == 200
    assert [x["version"] for x in api.get("/api/gl/budgets", headers=h).json()] == [1]
    one = api.get(f"/api/gl/budgets/{b['id']}", headers=h).json()
    assert len(one["lines"][0]["months"]) == 12 and len(one["months"]) == 12
    sug = api.get("/api/gl/budgets/suggest?fy_start=2027-04-01&uplift=10", headers=h).json()
    assert sug["lines"][0]["total"] == "13200"
    assert api.get("/api/gl/cost-centres", headers=api.login("sales_exec")).status_code == 403


def test_the_journey_of_an_order_over_the_api(api, stock):
    h = api.login("admin")
    so = api.post(
        "/api/commands/o2c.create_sales_order",
        headers=h,
        json={"customer_id": stock["c1"], "lines": [{"sku": "TEA-500", "qty": "3"}]},
    ).json()["result"]
    j = api.get(f"/api/docs/sales_orders/{so['id']}/journey", headers=h).json()
    assert j["next"]["action"] == "confirm" and [s["state"] for s in j["steps"]][:2] == ["done", "now"]
    row = next(x for x in api.get("/api/docs/sales_orders", headers=h).json() if x["id"] == so["id"])
    assert row["stage"] == "to_confirm" and row["owed"] == "0"
    assert api.get("/api/docs/quotes/x/journey", headers=h).status_code == 422
    assert api.get("/api/auth/me", headers=h).json()["demo"] is False


def test_a_save_is_committed_before_the_answer_goes_out():
    from fastapi.routing import APIRoute

    from helmos.api import routes
    from helmos.api.deps import current

    uses = [
        (route.path, d.scope)
        for route in routes.router.routes
        if isinstance(route, APIRoute)
        for d in route.dependant.dependencies
        if d.call is current
    ]
    assert len(uses) > 100 and {scope for _, scope in uses} == {"function"}
