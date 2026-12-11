"""GST compliance: e-invoices, GSTR-1, the purchase register, GSTR-2B matching, returns and TDS."""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from helmos.agents import Trigger, run_agent
from helmos.kernel import commands as bus
from helmos.kernel.errors import Forbidden, InvalidInput, InvalidState
from helmos.kernel.models import InboxItem
from helmos.kernel.settings import update_overrides
from helmos.modules.gl import queries as GQ
from helmos.modules.gst import einvoice as ei
from helmos.modules.gst import queries as Q
from helmos.modules.gst import recon
from helmos.modules.gst.models import EInvoice

from .conftest import gstin

T = date.today()
CO_GSTIN = gstin("27", "AASCS1122T")
SUP_MH = gstin("27", "AABCB7788Q")  # a supplier in the same state
SUP_KA = gstin("29", "AAKCK4455R")  # a supplier in another state


def ctx(company, who="admin", on=T, hour=10):  # type: ignore[no-untyped-def]
    c = company.ctx(who)
    c.now = datetime(on.year, on.month, on.day, hour, 0, tzinfo=UTC)
    return c


def run(company, who, name, payload, on=T, hour=10, **kw):  # type: ignore[no-untyped-def]
    return bus.execute(ctx(company, who, on, hour), name, payload, **kw)


def do(company, who, name, payload, on=T, hour=10, **kw):  # type: ignore[no-untyped-def]
    out = run(company, who, name, payload, on, hour, **kw)
    assert out.status == "done", out
    return out.result


def fh2(company) -> bus.Approval:  # type: ignore[no-untyped-def]
    return bus.Approval(str(company.users["finance_head_2"]), "Second Finance", ["finance_head"])


@pytest.fixture
def gst_co(company, stock):  # type: ignore[no-untyped-def]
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
    do(
        company,
        "admin",
        "o2c.update_customer",
        {"customer_id": stock["c2"], "billing_address": "12 Residency Road, Bengaluru 560025"},
    )
    return stock


def invoice(company, customer_id, on, lines):  # type: ignore[no-untyped-def]
    inv = do(
        company,
        "accountant",
        "o2c.create_invoice",
        {"customer_id": customer_id, "date": on.isoformat(), "lines": lines},
        on,
    )
    return do(company, "accountant", "o2c.submit_invoice", {"invoice_id": inv["id"]}, on)


# ------------------------------------------------------------------ pure helpers


def test_address_number_key_and_irn() -> None:
    a = ei.split_address("Plot 14, Hadapsar Industrial Estate, Pune 411013")
    assert (a.addr1, a.loc, a.pin) == ("Plot 14, Hadapsar Industrial Estate", "Pune", 411013)
    assert ei.split_address("Shop 3, Main Bazaar").pin is None
    assert recon.number_key("BLC/26-27/0142") == recon.number_key("blc-26-27-142") == "BLC2627142"
    assert ei.fy_label(date(2027, 3, 31)) == "2026-27" and ei.fy_label(date(2027, 4, 1)) == "2027-28"
    expected = hashlib.sha256(f"{CO_GSTIN}2026-27INVSI/26-27/00001".encode()).hexdigest()
    assert ei.irn(CO_GSTIN, "2026-27", "INV", "SI/26-27/00001") == expected
    assert len(ei.sandbox_ack_no(expected)) == 15


def test_recon_statuses() -> None:
    d = date(2026, 10, 10)
    books = [
        recon.Doc(1, SUP_MH, "BLC/26-27/0142", d, D("10000"), cgst=D("250"), sgst=D("250")),  # type: ignore[arg-type]
        recon.Doc(2, SUP_MH, "BLC/26-27/0150", d, D("20000"), cgst=D("500"), sgst=D("500")),  # type: ignore[arg-type]
        recon.Doc(3, SUP_KA, "KK-881", d, D("5000"), igst=D("900")),  # type: ignore[arg-type]
        recon.Doc(4, SUP_KA, "KK-900", d, D("7000"), igst=D("1260")),  # type: ignore[arg-type]
    ]
    portal = [
        recon.Doc(None, SUP_MH, "BLC-26-27-142", d, D("10000"), cgst=D("250"), sgst=D("250")),
        recon.Doc(None, SUP_MH, "BLC/26-27/0150", d, D("21500"), cgst=D("537.50"), sgst=D("537.50")),
        recon.Doc(None, SUP_KA, "KK/0881A", d + timedelta(days=1), D("5000"), igst=D("900")),
        recon.Doc(None, SUP_KA, "KK-990", d, D("3000"), igst=D("540")),
    ]
    out = recon.match(portal, books, D("1"))
    assert [r.status for r in out] == ["matched", "mismatch", "probable", "missing_in_books"]
    assert out[1].diff["taxable"]["difference"] == "1500"
    assert out[2].inward_id == 3


# ------------------------------------------------------------------ e-invoices


def test_einvoice_prepare_and_generate(company, gst_co) -> None:  # type: ignore[no-untyped-def]
    on = T - timedelta(days=2)
    inv = invoice(company, gst_co["c2"], on, [{"sku": "KETTLE-2L", "qty": "4"}, {"sku": "TEA-500", "qty": "10"}])
    prep = do(company, "accountant", "gst.prepare_einvoice", {"invoice_id": inv["id"]})
    assert prep["status"] == "ready", prep
    e = company.session.execute(select(EInvoice)).scalar_one()
    p = e.payload
    assert p["DocDtls"] == {"Typ": "INV", "No": inv["number"], "Dt": on.strftime("%d/%m/%Y")}
    assert p["BuyerDtls"]["Pos"] == "29" and p["BuyerDtls"]["Pin"] == 560025 and p["SellerDtls"]["Pin"] == 411013
    assert p["ValDtls"]["IgstVal"] > 0 and p["ValDtls"]["CgstVal"] == 0
    assert p["ValDtls"]["TotInvVal"] == float(D(inv["grand_total"]))
    assert {i["Unit"] for i in p["ItemList"]} == {"NOS"}

    out = do(company, "accountant", "gst.generate_irn", {"invoice_id": inv["id"]})
    assert out["status"] == "generated" and out["mode"] == "sandbox"
    assert out["irn"] == ei.irn(CO_GSTIN, ei.fy_label(on), "INV", inv["number"])
    assert e.qr_data and e.qr_data["Irn"] == out["irn"] and e.qr_data["signed"] is False
    with pytest.raises(InvalidState, match="already generated"):
        run(company, "accountant", "gst.generate_irn", {"invoice_id": inv["id"]})

    update_overrides(ctx(company), {"gst": {"einvoice": {"mode": "live"}}}, "test")
    inv2 = invoice(company, gst_co["c2"], T, [{"sku": "MUG-01", "qty": "5"}])
    with pytest.raises(InvalidState, match="live IRP connection is not set up"):
        run(company, "accountant", "gst.generate_irn", {"invoice_id": inv2["id"]})


def test_einvoice_problems_and_window(company, gst_co) -> None:  # type: ignore[no-untyped-def]
    old = invoice(company, gst_co["c2"], T - timedelta(days=40), [{"sku": "TEA-500", "qty": "5"}])
    inv = invoice(company, gst_co["c1"], T, [{"sku": "TEA-500", "qty": "5"}])  # c1 has no billing address
    prep = do(company, "accountant", "gst.prepare_einvoice", {"invoice_id": inv["id"]})
    assert prep["status"] == "invalid"
    assert any("6-digit PIN" in e for e in prep["errors"])
    with pytest.raises(InvalidState, match="PIN"):
        run(company, "accountant", "gst.generate_irn", {"invoice_id": inv["id"]})

    with pytest.raises(InvalidState, match="within 30 days"):
        run(company, "accountant", "gst.generate_irn", {"invoice_id": old["id"]})
    listed = {r["number"]: r for r in Q.einvoices(ctx(company))["invoices"]}
    assert listed[inv["number"]]["status"] == "invalid"
    assert listed[old["number"]]["status"] == "not_prepared" and listed[old["number"]]["days_left"] < 0


def test_cancel_rules(company, gst_co) -> None:  # type: ignore[no-untyped-def]
    late = invoice(company, gst_co["c2"], T - timedelta(days=2), [{"sku": "MUG-01", "qty": "10"}])
    inv = invoice(company, gst_co["c2"], T, [{"sku": "MUG-01", "qty": "10"}])
    do(company, "accountant", "gst.generate_irn", {"invoice_id": inv["id"]}, hour=9)
    with pytest.raises(InvalidState, match="cancel the e-invoice first"):
        run(
            company,
            "accountant",
            "o2c.cancel_invoice",
            {"invoice_id": inv["id"], "reason": "Wrong rate"},
            approvals=[fh2(company)],
        )
    cancel = {"invoice_id": inv["id"], "reason": "data_entry_mistake", "remark": "Wrong rate"}
    assert run(company, "accountant", "gst.cancel_einvoice", cancel, hour=11).status == "pending_approval"
    out = do(company, "accountant", "gst.cancel_einvoice", cancel, hour=11, approvals=[fh2(company)])
    assert out["status"] == "cancelled"
    do(
        company,
        "accountant",
        "o2c.cancel_invoice",
        {"invoice_id": inv["id"], "reason": "Wrong rate"},
        approvals=[fh2(company)],
    )

    do(company, "accountant", "gst.generate_irn", {"invoice_id": late["id"]}, on=T - timedelta(days=2))
    cancel["invoice_id"] = late["id"]
    with pytest.raises(InvalidState, match="more than 24 hours"):
        run(company, "accountant", "gst.cancel_einvoice", cancel, approvals=[fh2(company)])
    with pytest.raises(InvalidState, match="credit note"):
        run(
            company,
            "accountant",
            "o2c.cancel_invoice",
            {"invoice_id": late["id"], "reason": "x" * 5},
            approvals=[fh2(company)],
        )


def test_draft_einvoice_goes_with_cancelled_invoice(company, gst_co) -> None:  # type: ignore[no-untyped-def]
    inv = invoice(company, gst_co["c2"], T, [{"sku": "MUG-01", "qty": "2"}])
    do(company, "accountant", "gst.prepare_einvoice", {"invoice_id": inv["id"]})
    do(
        company,
        "accountant",
        "o2c.cancel_invoice",
        {"invoice_id": inv["id"], "reason": "Duplicate"},
        approvals=[fh2(company)],
    )
    assert company.session.execute(select(EInvoice.status)).scalar_one() == "cancelled"


# ------------------------------------------------------------------ GSTR-1


def test_gstr1(company, gst_co) -> None:  # type: ignore[no-untyped-def]
    start = T.replace(day=1)
    period = f"{start:%Y-%m}"
    walk_in = do(company, "admin", "o2c.create_customer", {"name": "Walk-in Goa", "state_code": "30"})
    local = do(company, "admin", "o2c.create_customer", {"name": "Walk-in Pune", "state_code": "27"})
    invoice(company, gst_co["c1"], start, [{"sku": "TEA-500", "qty": "10"}, {"sku": "MUG-01", "qty": "4"}])
    invoice(company, gst_co["c2"], start, [{"sku": "KETTLE-2L", "qty": "2"}])
    invoice(company, walk_in["id"], start, [{"sku": "KETTLE-2L", "qty": "80"}])  # inter-state, over 1 lakh
    invoice(company, local["id"], start, [{"sku": "MUG-01", "qty": "3"}])
    gone = invoice(company, local["id"], start, [{"sku": "MUG-01", "qty": "1"}])
    do(
        company,
        "accountant",
        "o2c.cancel_invoice",
        {"invoice_id": gone["id"], "reason": "Entered twice"},
        on=start,
        approvals=[fh2(company)],
    )

    r = Q.gstr1(ctx(company), period)
    j = r["json"]
    assert j["gstin"] == CO_GSTIN and j["fp"] == f"{start:%m%Y}"
    assert {b["ctin"] for b in j["b2b"]} == {gstin("27"), gstin("29", "AADCD4321K")}
    two_rates = next(b for b in j["b2b"] if b["ctin"] == gstin("27"))["inv"][0]["itms"]
    assert sorted(i["itm_det"]["rt"] for i in two_rates) == [5.0, 18.0]
    assert j["b2cl"][0]["pos"] == "30" and len(j["b2cl"][0]["inv"]) == 1
    assert j["b2cs"] == [
        {
            "sply_ty": "INTRA",
            "pos": "27",
            "typ": "OE",
            "rt": 18.0,
            "txval": 598.5,
            "iamt": 0.0,
            "camt": 53.87,
            "samt": 53.87,
            "csamt": 0.0,
        }
    ]
    assert {h["hsn_sc"] for h in j["hsn"]["hsn_b2b"]} == {"0902", "7323", "8516"}
    assert r["documents"]["totnum"] == 5 and r["documents"]["cancel"] == 1 and r["documents"]["net_issue"] == 4
    assert r["sections"]["b2b"]["count"] == 2 and r["sections"]["b2cl"]["count"] == 1
    assert r["check"]["difference"] == 0
    assert len(r["einvoice_missing"]) == 2


# ------------------------------------------------------------------ purchase register and GSTR-2B


def inward(company, **kw):  # type: ignore[no-untyped-def]
    base = {"supplier_gstin": SUP_MH, "supplier_name": "Brahmaputra Leaf Co", "date": "2026-10-10"}
    return do(company, "accountant", "gst.record_inward_invoice", base | kw)


def two_b(invoices: dict[str, list[dict]], period: str = "102026") -> dict:  # type: ignore[type-arg]
    return {
        "data": {
            "gstin": CO_GSTIN,
            "rtnprd": period,
            "gendt": "14-11-2026",
            "docdata": {
                "b2b": [
                    {"ctin": ctin, "trdnm": "Supplier", "supfildt": "11-11-2026", "inv": inv}
                    for ctin, inv in invoices.items()
                ]
            },
        }
    }


def test_register_validation(company, gst_co) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(InvalidInput, match="expected CGST and SGST"):
        run(
            company,
            "accountant",
            "gst.record_inward_invoice",
            {
                "supplier_gstin": SUP_MH,
                "supplier_name": "X Co",
                "number": "A1",
                "date": "2026-10-01",
                "taxable": "100",
                "igst": "18",
            },
        )
    with pytest.raises(InvalidInput, match="GSTIN"):
        run(
            company,
            "accountant",
            "gst.record_inward_invoice",
            {
                "supplier_gstin": SUP_MH[:-1] + "0",
                "supplier_name": "X Co",
                "number": "A1",
                "date": "2026-10-01",
                "taxable": "100",
            },
        )
    inward(company, number="BLC/26-27/0142", taxable="10000", cgst="250", sgst="250")
    with pytest.raises(InvalidState, match="already in the register"):
        run(
            company,
            "accountant",
            "gst.record_inward_invoice",
            {
                "supplier_gstin": SUP_MH,
                "supplier_name": "Brahmaputra",
                "number": "blc-26-27-142",
                "date": "2026-10-11",
                "taxable": "10000",
                "cgst": "250",
                "sgst": "250",
            },
        )


def test_gstr2b_reconciliation(company, gst_co) -> None:  # type: ignore[no-untyped-def]
    a = inward(company, number="BLC/26-27/0142", taxable="10000", cgst="250", sgst="250")
    b = inward(company, number="BLC/26-27/0150", taxable="20000", cgst="500", sgst="500")
    c = inward(
        company, supplier_gstin=SUP_KA, supplier_name="Kettle Works", number="KK-881", taxable="5000", igst="900"
    )
    lost = inward(
        company, supplier_gstin=SUP_KA, supplier_name="Kettle Works", number="KK-905", taxable="8000", igst="1440"
    )
    file = two_b(
        {
            SUP_MH: [
                {
                    "inum": "BLC-26-27-142",
                    "dt": "10-10-2026",
                    "val": 10500,
                    "pos": "27",
                    "rev": "N",
                    "itcavl": "Y",
                    "txval": 10000,
                    "cgst": 250,
                    "sgst": 250,
                    "igst": 0,
                    "cess": 0,
                },
                {
                    "inum": "BLC/26-27/0150",
                    "dt": "10-10-2026",
                    "val": 22575,
                    "pos": "27",
                    "rev": "N",
                    "itcavl": "Y",
                    "items": [{"txval": 21500, "cgst": 537.5, "sgst": 537.5, "rt": 5}],
                },
            ],
            SUP_KA: [
                {
                    "inum": "KK/0881A",
                    "dt": "11-10-2026",
                    "val": 5900,
                    "pos": "27",
                    "rev": "N",
                    "itcavl": "Y",
                    "txval": 5000,
                    "igst": 900,
                },
                {
                    "inum": "KK-990",
                    "dt": "20-10-2026",
                    "val": 3540,
                    "pos": "27",
                    "rev": "N",
                    "itcavl": "Y",
                    "txval": 3000,
                    "igst": 540,
                },
                {
                    "inum": "KK-991",
                    "dt": "21-10-2026",
                    "val": 1180,
                    "pos": "27",
                    "rev": "N",
                    "itcavl": "N",
                    "rsn": "P",
                    "txval": 1000,
                    "igst": 180,
                },
            ],
        }
    )
    out = do(company, "accountant", "gst.import_gstr2b", {"data": file, "file_name": "2b-oct.json"})
    assert out["counts"] == {"matched": 1, "mismatch": 1, "probable": 1, "missing_in_books": 1, "itc_not_available": 1}
    r = Q.gstr2b(ctx(company), "2026-10")
    by_no = {ln["number"]: ln for ln in r["lines"]}
    assert by_no["BLC-26-27-142"]["books"]["id"] == a["id"]
    assert by_no["KK/0881A"]["books"]["id"] == c["id"]
    assert [m["id"] for m in r["missing_in_2b"]] == [lost["id"]]
    assert r["itc"]["at_risk"] == D("1440") and r["itc"]["matched"] == D("500")

    # Confirming the probable match makes it a match; a big difference needs the finance head.
    do(company, "accountant", "gst.resolve_2b_line", {"line_id": by_no["KK/0881A"]["id"], "action": "link"})
    accept = {
        "line_id": by_no["BLC/26-27/0150"]["id"],
        "action": "accept_difference",
        "note": "Supplier added freight to the invoice",
    }
    assert run(company, "accountant", "gst.resolve_2b_line", accept).status == "pending_approval"
    do(company, "accountant", "gst.resolve_2b_line", accept, approvals=[fh2(company)])
    do(
        company,
        "accountant",
        "gst.resolve_2b_line",
        {"line_id": by_no["KK-990"]["id"], "action": "ignore", "note": "Not our purchase, raised with supplier"},
    )
    with pytest.raises(InvalidState):
        run(
            company,
            "accountant",
            "gst.resolve_2b_line",
            {"line_id": by_no["BLC-26-27-142"]["id"], "action": "ignore", "note": "test"},
        )
    counts = Q.gstr2b(ctx(company), "2026-10")["summary"]["counts"]
    assert counts == {"matched": 2, "accepted": 1, "ignored": 1, "itc_not_available": 1}

    # Loading the same period again keeps what people decided.
    again = do(company, "accountant", "gst.import_gstr2b", {"data": file})
    assert again["counts"]["accepted"] == 1 and again["counts"]["ignored"] == 1
    assert Q.inward(ctx(company), period="2026-10")["invoices"][0]["gstr2b_period"] in ("2026-10", None)
    assert b["id"] in {i["id"] for i in Q.inward(ctx(company), period="2026-10")["invoices"]}

    wrong = two_b({SUP_MH: []})
    wrong["data"]["gstin"] = gstin("29", "AADCD4321K")
    with pytest.raises(InvalidInput, match="not this company"):
        run(company, "accountant", "gst.import_gstr2b", {"data": wrong})


# ------------------------------------------------------------------ returns, TDS, access


def test_returns(company, gst_co) -> None:  # type: ignore[no-untyped-def]
    last = (T.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    with pytest.raises(InvalidInput, match="after the month ends"):
        run(
            company,
            "accountant",
            "gst.mark_return_filed",
            {"kind": "gstr1", "period": f"{T:%Y-%m}", "filed_on": T.isoformat()},
        )
    do(
        company,
        "accountant",
        "gst.mark_return_filed",
        {"kind": "gstr1", "period": last, "filed_on": T.isoformat(), "arn": "AA2711260012345"},
    )
    with pytest.raises(InvalidState, match="already marked filed"):
        run(
            company, "accountant", "gst.mark_return_filed", {"kind": "gstr1", "period": last, "filed_on": T.isoformat()}
        )
    rows = {(r["kind"], r["period"]): r for r in Q.returns(ctx(company))}
    assert rows[("gstr1", last)]["status"] == "filed"
    assert rows[("gstr3b", last)]["status"] in ("due", "overdue")


def test_tds_on_receipt(company, gst_co) -> None:  # type: ignore[no-untyped-def]
    inv = invoice(company, gst_co["c2"], T - timedelta(days=5), [{"sku": "KETTLE-2L", "qty": "10"}])
    total = D(inv["grand_total"])
    tds = (total * D("0.001")).quantize(D("1"))
    with pytest.raises(InvalidInput, match="TDS section"):
        run(
            company,
            "accountant",
            "o2c.record_payment",
            {"customer_id": gst_co["c2"], "amount": str(total - tds), "tds_amount": str(tds)},
        )
    pay = do(
        company,
        "accountant",
        "o2c.record_payment",
        {
            "customer_id": gst_co["c2"],
            "amount": str(total - tds),
            "tds_amount": str(tds),
            "tds_section": "194Q",
            "mode": "neft",
        },
    )
    assert pay["allocated"] == str(total) and pay["unallocated"] == "0.00"
    c = ctx(company)
    assert GQ.receivables_check(c)["difference"] == 0
    rep = Q.tds(c)
    assert rep["total"] == tds and rep["ledger"]["debits_in_year"] == tds
    assert rep["receipts"][0]["section"] == "194Q"


def test_access_and_isolation(company, gst_co, make_company) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(Forbidden):
        run(company, "sales_exec", "gst.import_gstr2b", {"data": two_b({})})
    inward(company, number="BLC/1", taxable="100", cgst="2.5", sgst="2.5")
    other = make_company()
    assert Q.inward(ctx(other))["invoices"] == []


def test_agent_drafts_einvoices_and_flags_risk(company, gst_co) -> None:  # type: ignore[no-untyped-def]
    inv = invoice(company, gst_co["c2"], T - timedelta(days=1), [{"sku": "MUG-01", "qty": "6"}])
    bad = invoice(company, gst_co["c1"], T - timedelta(days=1), [{"sku": "TEA-500", "qty": "6"}])
    res = run_agent(ctx(company, "agent:gst_watch"), "gst_watch", Trigger("schedule"))
    assert res.status == "done"
    e = {x.invoice_id: x for x in company.session.execute(select(EInvoice)).scalars()}
    assert e[__import__("uuid").UUID(inv["id"])].status == "ready"
    assert e[__import__("uuid").UUID(bad["id"])].status == "invalid"
    items = list(company.session.execute(select(InboxItem).where(InboxItem.source == "gst_watch")).scalars())
    titles = [i.title for i in items]
    assert any(i.command == "gst.generate_irn" and i.status == "open" for i in items), titles
    assert any("PIN" in i.summary for i in items if i.kind == "flag"), titles
    # Nothing was reported to the IRP on the agent's own say-so.
    assert not company.session.execute(select(EInvoice).where(EInvoice.status == "generated")).first()
    # A second run adds nothing new.
    n = len(items)
    run_agent(ctx(company, "agent:gst_watch"), "gst_watch", Trigger("schedule"))
    assert len(list(company.session.execute(select(InboxItem).where(InboxItem.source == "gst_watch")).scalars())) == n
