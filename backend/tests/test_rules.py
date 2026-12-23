"""The rules that must never break: nothing twice, numbers in sequence, books that balance and one
company never seeing another, also with people working at the same moment."""

from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import func, select, text

from helmos import models_all
from helmos.api.app import create_app
from helmos.db import get_engine, session_factory, tenant_session
from helmos.kernel.context import SYSTEM, Ctx
from helmos.kernel.errors import HelmosError
from helmos.kernel.numbering import next_number
from helmos.kernel.settings import load_config
from helmos.modules.inv import queries as IQ
from helmos.modules.ledger import service as gl
from helmos.modules.ledger.models import JournalLine
from helmos.modules.o2c.models import Payment
from helmos.modules.org.queries import key_controls_of_the_books

from .conftest import signed_in

D = Decimal
SHARED = settings(max_examples=12, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])


def together(n: int, fn: Any) -> list[Any]:
    """Run ``fn(i)`` in ``n`` threads that all start at once."""
    gate = threading.Barrier(n)

    def go(i: int) -> Any:
        gate.wait()
        return fn(i)

    with ThreadPoolExecutor(n) as pool:
        return list(pool.map(go, range(n)))


# ------------------------------------------------------------------ nothing twice


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(), raise_server_exceptions=False)


def receipts(c) -> int:
    with tenant_session(c.tenant_id) as s:
        return s.execute(select(func.count()).select_from(Payment)).scalar_one()


def test_a_repeated_request_gets_the_first_answer(company, stock, client):
    h = signed_in(company, "accountant") | {"Idempotency-Key": "receipt-0001"}
    pay = {"customer_id": stock["c1"], "amount": "5000", "mode": "upi", "reference": "UPI-1"}
    first = client.post("/api/commands/o2c.record_payment", headers=h, json=pay)
    again = client.post("/api/commands/o2c.record_payment", headers=h, json=pay)
    assert first.status_code == again.status_code == 200, first.text
    assert again.json() == first.json() | {"replayed": True} and receipts(company) == 1
    # The key belongs to that request, that person and that company.
    r = client.post("/api/commands/o2c.record_payment", headers=h, json=pay | {"amount": "6000"})
    assert r.status_code == 422 and "different request" in r.json()["message"]
    other = signed_in(company, "admin") | {"Idempotency-Key": "receipt-0001"}
    assert "replayed" not in client.post("/api/commands/o2c.record_payment", headers=other, json=pay).json()
    assert receipts(company) == 2
    # Without a key two requests are two receipts, as before.
    del h["Idempotency-Key"]
    client.post("/api/commands/o2c.record_payment", headers=h, json=pay)
    assert receipts(company) == 3
    assert (
        client.post("/api/commands/o2c.record_payment", headers=h | {"Idempotency-Key": "x"}, json=pay).status_code
        == 422
    )


def test_the_same_request_at_the_same_moment_is_done_once(company, stock, client):
    h = signed_in(company, "accountant") | {"Idempotency-Key": "receipt-race"}
    pay = {"customer_id": stock["c1"], "amount": "750", "mode": "upi"}
    out = together(6, lambda _: client.post("/api/commands/o2c.record_payment", headers=h, json=pay))
    assert {r.status_code for r in out} == {200}, [r.text for r in out]
    assert len({r.json()["result"]["id"] for r in out}) == 1 and receipts(company) == 1
    assert sum("replayed" in r.json() for r in out) == 5


def test_a_request_that_failed_can_be_sent_again(company, stock, client):
    h = signed_in(company, "accountant") | {"Idempotency-Key": "receipt-retry"}
    bad = {"customer_id": str(uuid.uuid4()), "amount": "10", "mode": "upi"}
    for _ in range(2):
        assert client.post("/api/commands/o2c.record_payment", headers=h, json=bad).status_code == 404
    good = {"customer_id": stock["c1"], "amount": "10", "mode": "upi"}
    assert client.post("/api/commands/o2c.record_payment", headers=h, json=good).status_code == 200


def test_an_approval_sent_twice_runs_once(company, stock, client):
    out = company.run("accountant", "o2c.record_payment", {"customer_id": stock["c1"], "amount": "10", "mode": "upi"})
    assert out.status == "done"
    refund = company.run(
        "admin", "setup.set_approval_rule", {"remove": "supplier_bank_change", "reason": "for this test"}
    )
    h = signed_in(company, "finance_head") | {"Idempotency-Key": "approve-0001"}
    url = f"/api/inbox/{refund.inbox_item_id}/approve"
    a, b = client.post(url, headers=h, json={}), client.post(url, headers=h, json={})
    assert a.status_code == b.status_code == 200 and b.json()["replayed"] and b.json()["status"] == "approved"
    assert client.post(url, headers=h | {"Idempotency-Key": "approve-0002"}, json={}).status_code == 409


# ------------------------------------------------------------------ people at the same moment


def test_numbers_stay_in_sequence_with_many_people(company):
    company.session.commit()

    def take(_: int) -> str:
        with tenant_session(company.tenant_id) as s:
            ctx = Ctx(s, company.tenant_id, SYSTEM, load_config(s, company.tenant_id))
            return next_number(ctx, "invoice", date(2026, 12, 1))

    got = sorted(together(12, take))
    n = [int(x[-5:]) for x in got]
    assert n == list(range(n[0], n[0] + 12))


def test_a_number_that_was_not_used_is_given_again(company):
    company.session.commit()

    def take(keep: bool) -> str:
        s = session_factory()()
        s.info["tenant_id"] = company.tenant_id
        ctx = Ctx(s, company.tenant_id, SYSTEM, load_config(s, company.tenant_id))
        n = next_number(ctx, "invoice", date(2026, 12, 1))
        s.commit() if keep else s.rollback()
        s.close()
        return n

    assert take(False) == take(True) and take(True) != take(True)


def test_one_invoice_is_not_paid_twice_by_two_people(company, stock, client):
    inv = company.do(
        "accountant", "o2c.create_invoice", {"customer_id": stock["c1"], "lines": [{"sku": "MUG-01", "qty": "2"}]}
    )
    company.do("accountant", "o2c.submit_invoice", {"invoice_id": inv["id"]})
    total = company.session.execute(
        text("SELECT grand_total FROM sales_invoices WHERE id = :i"), {"i": inv["id"]}
    ).scalar_one()
    who = [signed_in(company, w) for w in ("accountant", "finance_head", "admin")]
    pay = {
        "customer_id": stock["c1"],
        "amount": str(total),
        "mode": "neft",
        "allocations": [{"invoice_id": inv["id"], "amount": str(total)}],
    }
    out = together(3, lambda i: client.post("/api/commands/o2c.record_payment", headers=who[i], json=pay))
    assert sorted(r.status_code for r in out)[0] == 200 and sum(r.status_code == 200 for r in out) == 1, [
        r.text for r in out
    ]
    company.session.rollback()
    left = company.session.execute(
        text("SELECT outstanding FROM sales_invoices WHERE id = :i"), {"i": inv["id"]}
    ).scalar_one()
    assert left == 0 and all(c["ok"] for c in key_controls_of_the_books(company.ctx()))


# ------------------------------------------------------------------ the books balance


amounts = st.integers(min_value=1, max_value=10_000_000).map(lambda n: D(n) / 100)


@SHARED
@given(st.lists(st.tuples(amounts, amounts), min_size=1, max_size=4), st.integers(-3, 3))
def test_the_ledger_takes_only_what_balances(company, rows, off):
    debit = [gl.Line("6100", debit=a) for a, _ in rows] + [gl.Line("1100", debit=b) for _, b in rows]
    total = sum(((a + b) for a, b in rows), D(0)) + D(off) / 100
    lines = [*debit, gl.Line("4000", credit=total)]
    before = company.session.execute(select(func.count()).select_from(JournalLine)).scalar_one()
    if off:
        with pytest.raises(HelmosError):
            gl.post(company.ctx(), on=date.today(), memo="generated", lines=lines)
        company.session.rollback()
        company.session.info["tenant_id"] = company.tenant_id
        assert company.session.execute(select(func.count()).select_from(JournalLine)).scalar_one() == before
    else:
        gl.post(company.ctx(), on=date.today(), memo="generated", lines=lines)
        company.session.commit()
    assert gl.trial_balance(company.ctx())["balanced"]


def test_posted_entries_cannot_be_changed_or_unbalanced_in_the_database(company):
    je = gl.post(
        company.ctx(), on=date.today(), memo="ok", lines=[gl.Line("1100", debit=D(10)), gl.Line("4000", credit=D(10))]
    )
    company.session.commit()
    for sql in (
        "UPDATE journal_lines SET debit = debit + 1 WHERE debit > 0",
        "DELETE FROM journal_lines",
        "UPDATE journal_entries SET memo = 'x'",
        "DELETE FROM journal_entries",
    ):
        with pytest.raises(Exception, match="append-only"), tenant_session(company.tenant_id) as s:
            s.execute(text(sql))
    with pytest.raises(Exception, match=r"balance"), tenant_session(company.tenant_id) as s:
        s.add(
            JournalLine(
                tenant_id=company.tenant_id,
                entry_id=je.id,
                line_no=9,
                account_code="1100",
                debit=D(5),
                credit=D(0),
            )
        )


@settings(max_examples=8, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    st.lists(
        st.tuples(st.sampled_from(["receipt", "issue"]), st.integers(1, 400), st.integers(1, 90_000)),
        min_size=2,
        max_size=6,
    )
)
def test_stock_value_always_equals_the_inventory_account(company, stock, moves):
    for kind, qty, paise in moves:
        line = {"sku": "TEA-500", "qty": str(qty)} | ({"rate": str(D(paise) / 100)} if kind == "receipt" else {})
        try:
            e = company.do(
                "admin",
                "inv.create_stock_entry",
                {"kind": kind, "lines": [line]} | ({"supplier": "Leaf Co"} if kind == "receipt" else {}),
            )
            company.do("admin", "inv.submit_stock_entry", {"entry_id": e["id"]})
            company.session.commit()
        except HelmosError:  # more than there is: refused, and nothing half done
            company.session.rollback()
            company.session.info["tenant_id"] = company.tenant_id
        assert D(str(IQ.valuation_check(company.ctx())["difference"])) == 0


# ------------------------------------------------------------------ one company never sees another


GLOBAL = {"tenants", "users", "memberships", "sessions", "rate_limits", "system_events"}


def test_every_company_table_is_behind_row_level_security(company):
    company.session.commit()
    with get_engine().connect() as c:
        rows = c.execute(
            text(
                "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, "
                "(SELECT count(*) FROM pg_policies p WHERE p.tablename = c.relname AND p.policyname = 'tenant_isolation' "
                " AND p.qual LIKE '%app.tenant_id%' AND p.with_check LIKE '%app.tenant_id%') "
                "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind = 'r'"
            )
        ).all()
    guarded = {r[0]: r for r in rows}
    declared = {t.name for t in models_all.Base.metadata.sorted_tables}
    for name in declared - GLOBAL:
        assert guarded[name][1] and guarded[name][2] and guarded[name][3] == 1, name
    assert set(guarded) - declared <= {"alembic_version", "helmos_instance"}
    # Only these hold no company column at all, or one that is about the person.
    for t in models_all.Base.metadata.sorted_tables:
        if t.name in GLOBAL:
            assert "tenant_id" not in t.c or t.name in ("memberships", "sessions")


def test_no_table_can_be_read_or_written_across_companies(make_company):
    """Every company table in turn: rows of one company are invisible to, and untouchable by, another."""
    from helmos import provisioning
    from helmos.db import global_session
    from helmos.seed import DEMO_SLUG, seed_demo

    with global_session() as s:
        row = s.execute(text("SELECT id FROM tenants WHERE slug = :d"), {"d": DEMO_SLUG}).scalar()
        if row:
            provisioning.purge_tenant(s, row)
        full = seed_demo(s, password="a-long-enough-password").tenant_id
    other = make_company()
    other.session.commit()
    checked = 0
    for table in sorted(set(models_all.TENANT_TABLES)):
        with tenant_session(full) as s:
            mine = s.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()
        s = session_factory()()
        s.info["tenant_id"] = other.tenant_id
        try:
            assert (
                s.execute(text(f"SELECT count(*) FROM {table} WHERE tenant_id = :t"), {"t": full}).scalar_one() == 0
            ), table
            assert (
                s.execute(text(f"UPDATE {table} SET tenant_id = tenant_id WHERE tenant_id = :t"), {"t": full}).rowcount
                == 0
            )
            assert s.execute(text(f"DELETE FROM {table} WHERE tenant_id = :t"), {"t": full}).rowcount == 0, table
        finally:
            s.rollback()
            s.close()
        checked += mine > 0
    assert checked > 60  # the demo fills most of them, so the test is about real rows
    with global_session() as s:
        provisioning.purge_tenant(s, full)
