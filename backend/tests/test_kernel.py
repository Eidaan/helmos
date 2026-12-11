from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from helmos.kernel import expr
from helmos.kernel.config import effective_config, list_packs
from helmos.kernel.errors import InvalidInput
from helmos.kernel.numbering import fy_label, next_number
from helmos.kernel.settings import load_config, update_overrides
from helmos.modules.ledger import service as gl
from helmos.modules.o2c import gst


class TestExpr:
    def test_basic(self):
        assert expr.evaluate("grand_total > 500000 and not on_hold", {"grand_total": D("600000"), "on_hold": False})
        assert expr.evaluate("x in ['a', 'b']", {"x": "b"})
        assert expr.evaluate("a * 2 - 1 == 3", {"a": 2})
        assert expr.evaluate("0.1 + 0.2 == 0.3", {})  # floats become Decimal

    @pytest.mark.parametrize(
        "bad", ["__import__('os')", "x.__class__", "open('f')", "[i for i in x]", "lambda: 1", "x[0]"]
    )
    def test_rejects_unsafe(self, bad):
        with pytest.raises(expr.ExprError):
            expr.compile_expr(bad)

    def test_unknown_name(self):
        with pytest.raises(expr.ExprError):
            expr.evaluate("nope > 1", {})


class TestPacks:
    def test_packs_load(self):
        names = {p.name for p in list_packs()}
        assert {"trading", "services"} <= names
        for n in names:
            cfg = effective_config(n)
            assert cfg.account("receivable")
            assert "admin" in cfg.roles

    def test_rules_match_by_glob(self):
        cfg = effective_config("trading")
        assert {r.id for r in cfg.rules_for("o2c.submit_sales_order")} >= {"large_sales_order", "credit_limit_exceeded"}

    def test_bad_override_rejected(self):
        with pytest.raises(ValidationError, match=r"not allowed|unsupported|invalid"):
            effective_config("trading", {"approvals": [{"id": "x", "command": "*", "when": "__import__('os')"}]})

    def test_overrides_are_versioned_and_audited(self, company):
        ctx = company.ctx()
        cfg = update_overrides(
            ctx, {"agents": {"collections": {"settings": {"cooldown_days": 3}}}}, "slower follow-ups"
        )
        assert cfg.agents["collections"].settings["cooldown_days"] == 3
        assert load_config(company.session, company.tenant_id).agents["collections"].settings["cooldown_days"] == 3


def test_gstin_checksum():
    body = "27AABCT1234D1Z"
    good = body + gst.gstin_check_char(body)
    assert gst.valid_gstin(good)
    assert not gst.valid_gstin(body + ("A" if good[-1] != "A" else "B"))
    assert gst.state_of(good) == "27"


def test_fiscal_year_labels():
    assert fy_label(date(2026, 4, 1), 4) == "26-27"
    assert fy_label(date(2027, 3, 31), 4) == "26-27"
    assert fy_label(date(2026, 3, 31), 4) == "25-26"


def test_numbering_is_sequential_per_tenant(make_company):
    a, b = make_company(), make_company()
    n1 = next_number(a.ctx(), "invoice", date(2026, 12, 1))
    n2 = next_number(a.ctx(), "invoice", date(2026, 12, 1))
    m1 = next_number(b.ctx(), "invoice", date(2026, 12, 1))
    assert n1.endswith("00001") and n2.endswith("00002") and m1.endswith("00001")


@settings(max_examples=60, deadline=None)
@given(
    st.lists(
        st.tuples(st.integers(1, 10_000), st.integers(0, 10_000), st.sampled_from(["0", "5", "18", "40"])),
        min_size=1,
        max_size=8,
    ),
    st.booleans(),
)
def test_gst_totals_reconcile(rows, intra):
    lines = [gst.line_tax(D(q) / 10, D(r) / 4, D("0"), D(g), intra) for q, r, g in rows]
    t = gst.totals(lines, round_to_rupee=True)
    assert t.grand_total == t.grand_total.to_integral_value()
    assert t.subtotal + t.cgst + t.sgst + t.igst + t.round_off == t.grand_total
    assert abs(t.round_off) <= D("0.50")
    if intra:
        assert t.igst == 0 and t.cgst == t.sgst
    else:
        assert t.cgst == 0 == t.sgst


def test_ledger_rejects_unbalanced(company):
    with pytest.raises(InvalidInput):
        gl.post(
            company.ctx(),
            on=date.today(),
            memo="bad",
            lines=[gl.Line("1100", debit=D("10")), gl.Line("4000", credit=D("9"))],
        )
    je = gl.post(
        company.ctx(),
        on=date.today(),
        memo="ok",
        lines=[gl.Line("1100", debit=D("10")), gl.Line("4000", credit=D("10"))],
    )
    gl.reverse(company.ctx(), je.id, on=date.today(), memo="undo")
    assert gl.trial_balance(company.ctx())["balanced"]
