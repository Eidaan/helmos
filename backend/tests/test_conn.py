"""Connectors: bank statement import and reconciliation, the bank reco agent, and the Tally
masters import."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from helmos.agents import Trigger, run_agent
from helmos.kernel import commands as bus
from helmos.kernel import inbox
from helmos.kernel.errors import Forbidden, InvalidInput, InvalidState
from helmos.kernel.models import InboxItem
from helmos.modules.conn import bank, tally
from helmos.modules.conn import queries as CQ
from helmos.modules.conn.models import BankLine
from helmos.modules.inv.models import StockEntry
from helmos.modules.ledger import service as gl
from helmos.modules.ledger.models import JournalEntry
from helmos.modules.o2c.models import Customer, Item

from .conftest import gstin

TODAY = date(2026, 11, 20)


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


# ------------------------------------------------------------------ the CSV reader

HDFC_STYLE = """Statement of account
Account No,50100012345678

Date,Narration,Chq./Ref.No.,Value Dt,Withdrawal Amt.,Deposit Amt.,Closing Balance
08/11/2026,NEFT CR-DECCAN STORES-UTR2002,UTR2002,08/11/2026,,"3,422.00","1,33,304.00"
06/11/2026,BANK CHARGES INCL GST,,06/11/2026,118.00,,"1,29,882.00"
05/11/2026,CHQ PAID-RENT NOV,004411,05/11/2026,"20,000.00",,"1,30,000.00"
04/11/2026,NEFT CR-KONKAN RETAIL LLP-UTR1001,UTR1001,04/11/2026,,"50,000.00","1,50,000.00"
01/11/2026,BY TRANSFER-CAPITAL INTRODUCED,,01/11/2026,,"1,00,000.00","1,00,000.00"

Statement summary
"""

DRCR_STYLE = """Txn Date,Description,Amount (INR),Dr/Cr,Balance (INR)
2026-11-01,UPI/ACME,500.00,CR,1500.00
2026-11-02,ATM WDL,200.00,DR,1300.00
2026-11-02,ATM WDL,200.00,DR,1100.00
2026-11-03,POS SWIPE,(50.00),,1050.00
"""


def test_reader_handles_indian_format_newest_first_and_footers():
    st = bank.parse_csv(HDFC_STYLE)
    assert st.newest_first
    assert [ln.date.day for ln in st.lines] == [1, 4, 5, 6, 8]
    assert st.lines[0].money_in == D("100000.00") and st.lines[2].money_out == D("20000.00")
    assert st.lines[2].reference == "004411"
    assert st.opening_balance == D("0.00") and st.closing_balance == D("133304.00")
    assert st.balance_breaks == []


def test_reader_handles_one_amount_column_with_dr_cr_and_repeats():
    st = bank.parse_csv(DRCR_STYLE)
    assert [(ln.money_in, ln.money_out) for ln in st.lines] == [
        (D("500.00"), D("0")),
        (D("0"), D("200.00")),
        (D("0"), D("200.00")),
        (D("0"), D("50.00")),
    ]
    # two identical withdrawals on one day are two lines, not one
    assert st.lines[1].fingerprint != st.lines[2].fingerprint
    assert st.opening_balance == D("1000.00") and st.balance_breaks == []


def test_reader_finds_balance_breaks_and_refuses_junk():
    broken = DRCR_STYLE.replace("1100.00", "1000.00")
    assert bank.parse_csv(broken).balance_breaks == [3, 4]
    with pytest.raises(bank.StatementError):
        bank.parse_csv("hello,world\n1,2\n")
    assert bank.parse_amount("1,234.50 Cr") == D("1234.50")
    assert bank.parse_amount("Rs. 99") == D("99")
    assert bank.parse_date("05-Nov-26") == date(2026, 11, 5)
    assert bank.parse_date("11/05/2026", "mdy") == date(2026, 11, 5)


# ------------------------------------------------------------------ import and reconcile


@pytest.fixture
def books(company, stock):  # type: ignore[no-untyped-def]
    """Book entries on the main bank account for 1 to 5 November, and an unpaid invoice to
    Deccan Stores for 3,422."""
    c = ctx(company)
    gl.post(
        c,
        on=date(2026, 11, 1),
        memo="Capital introduced by Eidaan",
        lines=[gl.Line("1200", debit=D("100000")), gl.Line("3000", credit=D("100000"))],
        source_type="manual",
    )
    do(
        company,
        "accountant",
        "o2c.record_payment",
        {"customer_id": stock["c1"], "amount": "50000", "date": "2026-11-03", "reference": "UTR1001"},
    )
    gl.post(
        c,
        on=date(2026, 11, 5),
        memo="Rent for November",
        lines=[gl.Line("6100", debit=D("20000")), gl.Line("1200", credit=D("20000"))],
        source_type="manual",
    )
    inv = do(
        company,
        "accountant",
        "o2c.create_invoice",
        {"customer_id": stock["c2"], "date": "2026-10-20", "lines": [{"sku": "KETTLE-2L", "qty": "2"}]},
    )
    do(company, "accountant", "o2c.submit_invoice", {"invoice_id": inv["id"]})
    return stock


def _import(company, content=HDFC_STYLE, name="hdfc-nov.csv", who="accountant"):  # type: ignore[no-untyped-def]
    return do(company, who, "conn.import_bank_statement", {"filename": name, "content": content})


def test_import_match_and_reconcile(company, books):
    st = _import(company)
    assert st["account"] == "1200" and st["lines"] == 5 and st["closing_balance"] == "133304.00"
    with pytest.raises(InvalidState, match="already imported"):
        run(company, "accountant", "conn.import_bank_statement", {"filename": "again.csv", "content": HDFC_STYLE})

    res = do(company, "accountant", "conn.auto_match_bank", {"statement_id": st["id"]})
    assert res["matched"] == 3 and res["open"] == 2

    d = CQ.statement_detail(ctx(company), uuid.UUID(st["id"]))
    by_day = {ln["date"].day: ln for ln in d["lines"]}
    assert by_day[4]["status"] == "matched" and by_day[4]["entry"]["memo"].startswith("Receipt")
    assert by_day[6]["status"] == "open" and by_day[6]["candidates"] == []
    rec = d["reconciliation"]
    assert rec["book_balance"] == D("130000") and rec["bank_balance"] == D("133304.00")
    assert rec["in_bank_not_in_books"] == {"in": D("3422.00"), "out": D("118.00")}
    assert rec["difference"] == 0 and rec["reconciled"] is False

    # the bank charges: book them, then say which entry the line is
    je = gl.post(
        ctx(company),
        on=date(2026, 11, 6),
        memo="Bank charges",
        lines=[gl.Line("6400", debit=D("118")), gl.Line("1200", credit=D("118"))],
        source_type="manual",
    )
    jl = next(ln for ln in je.lines if ln.account_code == "1200")
    charges = next(ln for ln in d["lines"] if ln["date"].day == 6)
    rent_jl = next(
        ln.id
        for e in company.session.execute(select(JournalEntry).where(JournalEntry.memo == "Rent for November")).scalars()
        for ln in e.lines
        if ln.account_code == "1200"
    )
    with pytest.raises(InvalidInput, match="same amount"):
        run(company, "accountant", "conn.match_bank_line", {"line_id": charges["id"], "journal_line_id": str(rent_jl)})
    do(company, "accountant", "conn.match_bank_line", {"line_id": charges["id"], "journal_line_id": str(jl.id)})

    # reopen it and ignore it instead, then reopen again and match
    do(company, "accountant", "conn.unmatch_bank_line", {"line_id": charges["id"], "reason": "wrong line"})
    do(company, "accountant", "conn.ignore_bank_line", {"line_id": charges["id"], "reason": "testing ignore"})
    with pytest.raises(InvalidState):
        run(company, "accountant", "conn.ignore_bank_line", {"line_id": charges["id"], "reason": "twice"})
    do(company, "accountant", "conn.unmatch_bank_line", {"line_id": charges["id"], "reason": "match it after all"})
    do(company, "accountant", "conn.match_bank_line", {"line_id": charges["id"], "journal_line_id": str(jl.id)})

    # a book line can only be one bank line
    other = _import(
        company,
        "Date,Narration,Withdrawal,Deposit,Balance\n07/11/2026,DUPLICATE CHARGE,118.00,,1000.00\n",
        "other.csv",
    )
    dup = CQ.statement_detail(ctx(company), uuid.UUID(other["id"]))["lines"][0]
    assert dup["candidates"] == []  # the 118 entry is already taken
    with pytest.raises(InvalidInput, match="already matched"):
        run(company, "accountant", "conn.match_bank_line", {"line_id": dup["id"], "journal_line_id": str(jl.id)})


def test_overlapping_statement_only_adds_new_lines(company, books):
    _import(company)
    later = HDFC_STYLE.replace(
        "08/11/2026,NEFT CR-DECCAN",
        '09/11/2026,INTEREST CREDIT,,09/11/2026,,12.00,"1,33,316.00"\n08/11/2026,NEFT CR-DECCAN',
    )
    st = _import(company, later, "hdfc-nov-2.csv")
    assert st["lines"] == 1 and st["already_imported"] == 5


def test_bank_permissions(company, books):
    with pytest.raises(Forbidden):
        run(company, "sales_exec", "conn.import_bank_statement", {"filename": "x.csv", "content": HDFC_STYLE})
    with pytest.raises(InvalidInput, match="not a bank"):
        run(
            company,
            "accountant",
            "conn.import_bank_statement",
            {"filename": "x.csv", "content": HDFC_STYLE, "account": "6100"},
        )


# ------------------------------------------------------------------ the bank reco agent


def test_bank_reco_matches_proposes_receipts_and_flags(company, books):
    st = _import(company)
    res = run_agent(ctx(company), "bank_reco", Trigger("schedule"))
    decisions = {(d["command"], d["decision"]) for d in res.decisions}
    assert ("conn.auto_match_bank", "executed") in decisions
    receipt = next(d for d in res.decisions if d["command"] == "o2c.record_payment")
    assert receipt["decision"] == "inbox"
    item = company.session.get(InboxItem, uuid.UUID(receipt["inbox_item_id"]))
    assert "Deccan Stores" in item.title and item.payload["amount"] == "3422.00"
    assert item.payload["date"] == "2026-11-08"
    assert float(item.confidence) == pytest.approx(0.9)  # equals the open invoice

    # the bank charges have been open 14 days
    flags = [i.title for i in company.session.execute(select(InboxItem).where(InboxItem.kind == "flag")).scalars()]
    assert any("still unexplained" in t for t in flags)

    # a second run proposes nothing new
    again = run_agent(ctx(company), "bank_reco", Trigger("schedule"))
    assert not [d for d in again.decisions if d["command"] == "o2c.record_payment"]

    # the accountant approves the receipt; the next run matches it
    inbox.approve(ctx(company, "accountant"), item.id)
    run_agent(ctx(company), "bank_reco", Trigger("schedule"))
    deccan = company.session.execute(select(BankLine).where(BankLine.narration.like("%DECCAN%"))).scalar_one()
    assert deccan.status == "matched" and deccan.matched_how == "auto"
    assert st["id"]


def test_bank_reco_leaves_unknown_payers_alone(company, books):
    _import(
        company,
        "Date,Narration,Withdrawal,Deposit,Balance\n10/11/2026,NEFT CR-SOMEONE ELSE-UTR9,,3422.00,3422.00\n",
        "x.csv",
    )
    res = run_agent(ctx(company), "bank_reco", Trigger("schedule"))
    assert not [d for d in res.decisions if d["command"] == "o2c.record_payment"]


def test_bank_reco_flags_a_difference(company, books):
    # the books have a receipt the bank never saw, and every bank line is accounted for
    small = "Date,Narration,Withdrawal,Deposit,Balance\n01/11/2026,BY TRANSFER-CAPITAL,,100000.00,100000.00\n"
    _import(company, small, "short.csv")
    gl.post(
        ctx(company),
        on=date(2026, 11, 1),
        memo="Cash sale banked",
        lines=[gl.Line("1200", debit=D("500")), gl.Line("4000", credit=D("500"))],
        source_type="manual",
    )
    res = run_agent(ctx(company), "bank_reco", Trigger("schedule"))
    assert res
    titles = [i.title for i in company.session.execute(select(InboxItem).where(InboxItem.kind == "flag")).scalars()]
    # the capital line matched; 500 sits in the books only, so no difference is left over
    assert not any("off the bank" in t for t in titles)
    gl.post(
        ctx(company),
        on=date(2026, 10, 1),
        memo="Old entry before the statement",
        lines=[gl.Line("1200", debit=D("700")), gl.Line("4000", credit=D("700"))],
        source_type="manual",
    )
    run_agent(ctx(company), "bank_reco", Trigger("schedule"))
    titles = [i.title for i in company.session.execute(select(InboxItem).where(InboxItem.kind == "flag")).scalars()]
    assert any("off the bank" in t for t in titles)


# ------------------------------------------------------------------ Tally


def _tally() -> str:
    g = gstin("29", "AAFCM1234Q")
    return f"""<ENVELOPE><BODY><IMPORTDATA><REQUESTDATA>
<TALLYMESSAGE><GROUP NAME="Debtors - West"><PARENT>Sundry Debtors</PARENT></GROUP></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Malabar Spices Pvt Ltd">
  <PARENT>Debtors - West</PARENT><PARTYGSTIN>{g}</PARTYGSTIN><OPENINGBALANCE>-25000.00</OPENINGBALANCE>
  <EMAIL>accounts@malabar.example</EMAIL>
  <ADDRESS.LIST><ADDRESS>12 Spice Road</ADDRESS><ADDRESS>Mangaluru</ADDRESS></ADDRESS.LIST>
  <LANGUAGENAME.LIST><NAME.LIST><NAME>Malabar Spices Pvt Ltd</NAME><NAME>Malabar</NAME></NAME.LIST></LANGUAGENAME.LIST>
</LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Mansi Traders"><PARENT>Sundry Debtors</PARENT>
  <LEDSTATENAME>Karnataka</LEDSTATENAME><GSTIN>27BADGSTIN0000</GSTIN></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Walk-in Buyer"><PARENT>Sundry Debtors</PARENT></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Konkan Retail LLP"><PARENT>Sundry Debtors</PARENT><LEDSTATENAME>Maharashtra</LEDSTATENAME></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="HDFC Bank"><PARENT>Bank Accounts</PARENT><OPENINGBALANCE>-80000.00</OPENINGBALANCE></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Eidaan Capital"><PARENT>Capital Account</PARENT><OPENINGBALANCE>140000.00</OPENINGBALANCE></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Furniture"><PARENT>Fixed Assets</PARENT><OPENINGBALANCE>-70000.00</OPENINGBALANCE></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Output IGST"><PARENT>Duties &amp; Taxes</PARENT><OPENINGBALANCE>4000.00</OPENINGBALANCE></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Staff Advance"><PARENT>Loans &amp; Advances (Asset)</PARENT><OPENINGBALANCE>-5000.00</OPENINGBALANCE></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><STOCKITEM NAME="Black Pepper 1 kg"><PARENT>Spices</PARENT><BASEUNITS>Kgs</BASEUNITS>
  <OPENINGBALANCE>40 Kgs</OPENINGBALANCE><OPENINGVALUE>-24000.00</OPENINGVALUE>
  <GSTDETAILS.LIST><HSNCODE>0904</HSNCODE><STATEWISEDETAILS.LIST><RATEDETAILS.LIST>
  <GSTRATEDUTYHEAD>IGST</GSTRATEDUTYHEAD><GSTRATE>5</GSTRATE></RATEDETAILS.LIST></STATEWISEDETAILS.LIST></GSTDETAILS.LIST>
</STOCKITEM></TALLYMESSAGE>
<TALLYMESSAGE><STOCKITEM NAME="Steel mug"><BASEUNITS>Nos</BASEUNITS><HSNCODE>7323</HSNCODE><GSTRATE>18</GSTRATE></STOCKITEM></TALLYMESSAGE>
<TALLYMESSAGE><STOCKITEM NAME="Gift hamper"><BASEUNITS>Nos</BASEUNITS></STOCKITEM></TALLYMESSAGE>
</REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>"""


def test_tally_reader():
    m = tally.parse_xml(_tally())
    by = {lg.name: lg for lg in m.ledgers}
    assert by["Malabar Spices Pvt Ltd"].primary == "debtors" and by["Malabar Spices Pvt Ltd"].state_code == "29"
    assert by["Malabar Spices Pvt Ltd"].aliases == ["Malabar"]
    assert by["Mansi Traders"].gstin is None and by["Mansi Traders"].state_code == "29"
    assert by["HDFC Bank"].opening == D("80000.00") and by["Eidaan Capital"].opening == D("-140000.00")
    assert any("not valid" in w for w in m.warnings)
    pepper = next(i for i in m.items if i.name.startswith("Black Pepper"))
    assert (pepper.hsn, pepper.gst_rate, pepper.unit, pepper.opening_qty) == ("0904", D("5"), "KGS", D("40"))
    assert pepper.opening_rate == D("600")
    with pytest.raises(tally.TallyError):
        tally.parse_xml('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><ENVELOPE>&a;</ENVELOPE>')
    with pytest.raises(tally.TallyError):
        tally.parse_xml("<ENVELOPE><BODY/></ENVELOPE>")


def test_tally_preview_and_import(company, stock):
    pv = CQ.tally_preview(ctx(company, "finance_head"), _tally())
    custs = {c["name"]: c for c in pv["customers"]}
    assert custs["Konkan Retail LLP"]["exists"] and custs["Walk-in Buyer"]["problem"]
    items = {i["name"]: i for i in pv["items"]}
    assert items["Steel mug"]["exists"] and items["Gift hamper"]["problem"] == "no HSN code"
    ledgers = {lg["name"]: lg for lg in pv["ledgers"]}
    assert "left_out" in ledgers["Malabar Spices Pvt Ltd"] and "left_out" in ledgers["Output IGST"]
    assert ledgers["HDFC Bank"]["account"] == "1200" and ledgers["Furniture"]["account"] == "1800"
    assert pv["ledgers_needing_an_account"] == ["Staff Advance"]

    payload = {
        "filename": "masters.xml",
        "content": _tally(),
        "opening_stock": True,
        "opening_balances": True,
        "opening_date": "2026-03-31",
    }
    with pytest.raises(InvalidInput, match="Staff Advance"):
        run(company, "finance_head", "conn.import_tally", payload)
    with pytest.raises(Forbidden):
        run(company, "accountant", "conn.import_tally", payload | {"accounts": {"Staff Advance": "1900"}})

    out = do(company, "finance_head", "conn.import_tally", payload | {"accounts": {"Staff Advance": "1900"}})
    assert out["customers"] == 2 and out["items"] == 1
    assert any("Walk-in Buyer" in s for s in out["skipped"]) and any("Gift hamper" in s for s in out["skipped"])
    malabar = company.session.execute(select(Customer).where(Customer.name == "Malabar Spices Pvt Ltd")).scalar_one()
    assert malabar.aliases == ["Malabar"] and malabar.email == "accounts@malabar.example"
    assert company.session.execute(select(Item).where(Item.name == "Black Pepper 1 kg")).scalar_one().hsn == "0904"

    se = company.session.get(StockEntry, uuid.UUID(out["opening_stock"]["entry_id"]))
    assert se.status == "draft" and se.purpose == "opening"

    # 1,50,000 of opening balances is over the journal limit, so it waits for a second finance head
    oj = out["opening_journal"]
    assert oj["status"] == "pending_approval"
    item = company.session.get(InboxItem, uuid.UUID(oj["inbox_item_id"]))
    lines = {ln["account"]: (ln["debit"], ln["credit"]) for ln in item.payload["lines"]}
    assert lines == {
        "1200": ("80000.00", "0"),
        "1800": ("70000.00", "0"),
        "1900": ("5000.00", "0"),
        "3000": ("0", "140000.00"),
        "3900": ("0", "15000.00"),
    }

    with pytest.raises(InvalidState, match="already imported"):
        run(company, "finance_head", "conn.import_tally", payload | {"accounts": {"Staff Advance": "1900"}})
    assert {r["kind"] for r in CQ.imports(ctx(company))} == {"tally"}


# ------------------------------------------------------------------ assistants (MCP)


def test_assistant_proposal_waits_for_a_person(company, stock):
    from helmos.mcp import proposals

    c = ctx(company, "accountant")
    item = proposals.propose(
        c,
        "o2c.record_payment",
        {"customer_id": stock["c1"], "amount": "1500", "reference": "UPI 42"},
        client="Claude Desktop",
        reason="Eidaan says Konkan paid by UPI this morning",
    )
    assert item.requested_by == f"mcp:{company.users['accountant']}" and item.source_type == "mcp"
    assert item.title.startswith("Record receipt") and item.amount == D("1500")

    with pytest.raises(Forbidden):  # sales can't take receipts, so their assistant can't propose them
        proposals.propose(ctx(company, "sales_exec"), "o2c.record_payment", item.payload, client="x", reason="why")
    with pytest.raises(Forbidden):
        proposals.propose(c, "agents.set_autonomy", {}, client="x", reason="raise my agent")
    with pytest.raises(InvalidInput):
        proposals.propose(c, "o2c.record_payment", {"amount": "-1"}, client="x", reason="bad")

    # the person approves their own assistant's proposal, and it runs as them
    out = inbox.approve(ctx(company, "accountant"), item.id)
    assert out["status"] == "approved" and out["outcome"]["status"] == "done"


def test_assistant_proposal_still_meets_approval_rules(company, stock):
    from helmos.mcp import proposals

    big = {
        "memo": "Loan from Mansi",
        "lines": [{"account": "1200", "debit": "250000"}, {"account": "2300", "credit": "250000"}],
    }
    item = proposals.propose(ctx(company, "finance_head"), "gl.post_journal", big, client="x", reason="loan came in")
    out = inbox.approve(ctx(company, "finance_head"), item.id)
    # approving your own assistant's journal doesn't count as the second finance head
    assert out["outcome"]["status"] == "pending_approval"


class _Fake:
    """Stands in for urlopen: answers like Helmos would."""

    def __init__(self, replies):  # type: ignore[no-untyped-def]
        self.replies, self.seen = replies, []

    def __call__(self, req, timeout):  # type: ignore[no-untyped-def]
        import io
        import json

        self.seen.append((req.get_method(), req.full_url, req.data and json.loads(req.data)))
        body = self.replies.get((req.get_method(), req.full_url.split("/api", 1)[1].split("?")[0]), {})

        class R(io.BytesIO):
            def __enter__(self):  # type: ignore[no-untyped-def]
                return self

            def __exit__(self, *a):  # type: ignore[no-untyped-def]
                return False

        return R(json.dumps(body).encode())


def test_mcp_server_speaks_json_rpc():
    import io
    import json

    from helmos.mcp.server import Api, Server

    fake = _Fake(
        {
            ("GET", "/auth/me"): {"user": {"name": "Eidaan"}},
            ("GET", "/commands"): [{"name": "o2c.record_payment"}, {"name": "gl.post_journal"}],
            ("POST", "/mcp/proposals"): {"status": "proposed", "inbox_item_id": "x"},
        }
    )
    srv = Server(Api("http://helmos.test", "tok", opener=fake))
    msgs = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "clientInfo": {"name": "Claude Code"}},
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "whoami", "arguments": {}}},
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "commands", "arguments": {"prefix": "gl."}},
        },
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "read", "arguments": {"path": "/auth/me"}},
        },
        {
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {"name": "read", "arguments": {"path": "/customers/../auth/me"}},
        },
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {
                "name": "propose",
                "arguments": {"command": "o2c.record_payment", "payload": {"amount": "5"}, "reason": "paid"},
            },
        },
        {"jsonrpc": "2.0", "id": 8, "method": "nope"},
    ]
    out = io.StringIO()
    srv.serve(io.StringIO("\n".join(json.dumps(m) for m in msgs) + "\nnot json\n"), out)
    replies = [json.loads(x) for x in out.getvalue().splitlines()]
    by = {r["id"]: r for r in replies}
    assert by[1]["result"]["protocolVersion"] == "2025-06-18"
    assert {t["name"] for t in by[2]["result"]["tools"]} >= {"read", "ask", "propose"}
    assert json.loads(by[3]["result"]["content"][0]["text"]) == {"user": {"name": "Eidaan"}}
    assert json.loads(by[4]["result"]["content"][0]["text"]) == [{"name": "gl.post_journal"}]
    assert by[5]["result"]["isError"] and by[6]["result"]["isError"]  # no sign-in paths, no climbing out
    assert not by[7]["result"]["isError"]
    sent = next(s for s in fake.seen if s[0] == "POST")
    assert sent[2]["client"] == "Claude Code" and sent[2]["command"] == "o2c.record_payment"
    assert by[8]["error"]["code"] == -32601 and by[None]["error"]["code"] == -32700
    assert 2 not in [r.get("id") for r in replies if "method" in r]  # notifications get no reply
