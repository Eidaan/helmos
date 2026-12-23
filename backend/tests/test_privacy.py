"""Who can see pay, bank numbers and other areas' work: the leaks the audit found, and the rules
that keep them shut."""

from __future__ import annotations

import datetime as dt
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from helmos.api.app import create_app
from helmos.kernel import crypto, privacy, reseal
from helmos.kernel.errors import Forbidden, InvalidState
from helmos.kernel.models import AuditEvent, InboxItem
from helmos.kernel.security import issue_token

from .conftest import gstin

ACCOUNT = "50100234567891"


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(), raise_server_exceptions=False)


def signed_in(c, who: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {issue_token(c.users[who], c.tenant_id)}"}


def join(c, name: str, roles: list[str]) -> None:
    from helmos import provisioning

    u = provisioning.ensure_user(
        c.session, f"{name}-{uuid.uuid4().hex[:6]}@t.test", name.title(), "correct-horse-battery"
    )
    provisioning.add_member(c.session, c.tenant_id, u, roles)
    c.session.commit()
    provisioning.scope(c.session, c.tenant_id)
    c.users[name] = u.id


@pytest.fixture
def supplier(company):
    s = company.do(
        "accountant",
        "p2p.create_supplier",
        {"name": "Malnad Coffee Works", "gstin": gstin("29"), "payment_terms_days": 30},
    )
    out = company.run(
        "accountant" if company.ctx("accountant").actor.can("p2p.set_supplier_bank") else "finance_head",
        "p2p.set_supplier_bank",
        {
            "supplier_id": s["id"],
            "bank_name": "HDFC Bank",
            "account_number": ACCOUNT,
            "ifsc": "HDFC0001234",
            "reason": "First payment to this supplier",
            "confirmed_how": "Called the number on their website",
        },
    )
    assert out.status == "pending_approval"
    company.session.commit()
    return {"id": s["id"], "item": out.inbox_item_id}


def everything(client, h, *paths) -> str:
    return "\n".join(client.get(p, headers=h).text for p in paths)


def test_a_bank_number_is_never_written_or_shown_in_full(company, supplier, client):
    c = company
    item = c.session.get(InboxItem, uuid.UUID(supplier["item"]))
    assert ACCOUNT not in json.dumps(item.payload) and crypto.is_sealed(item.payload["account_number"])
    paths = (f"/api/inbox/{supplier['item']}", "/api/inbox", "/api/audit?limit=500", "/api/p2p/suppliers")
    for who in ("admin", "finance_head_2", "accountant"):
        said = everything(client, signed_in(c, who), *paths)
        assert ACCOUNT not in said, who
    shown = client.get(paths[0], headers=signed_in(c, "finance_head_2")).json()
    assert shown["payload"]["account_number"] == "XXXX7891" and shown["can_decide"]

    r = client.post(f"/api/inbox/{supplier['item']}/approve", headers=signed_in(c, "finance_head_2"), json={})
    assert r.status_code == 200, r.text
    c.session.expire_all()
    # The approval opened the sealed number and paid-to details are right, sealed again in the table.
    raw = c.session.execute(
        text("SELECT bank_account FROM suppliers WHERE id = :i"), {"i": supplier["id"]}
    ).scalar_one()
    assert crypto.is_sealed(raw) and crypto.unseal(raw) == ACCOUNT
    log = [e.payload for e in c.session.query(AuditEvent).filter(AuditEvent.command == "p2p.set_supplier_bank")]
    assert log and ACCOUNT not in json.dumps(log) and "XXXX7891" in json.dumps(log)
    assert ACCOUNT not in everything(client, signed_in(c, "admin"), *paths)


def test_log_entries_from_before_are_masked_on_the_way_out(company, client):
    from helmos.kernel import audit

    old = {"input": {"supplier_id": "x", "account_number": ACCOUNT, "ifsc": "HDFC0001234"}}
    audit.record(company.ctx("admin"), "p2p.set_supplier_bank", doc_type="supplier", payload=old)
    company.session.commit()
    said = client.get("/api/audit", headers=signed_in(company, "admin")).text
    assert ACCOUNT not in said and "XXXX7891" in said


def test_plain_numbers_from_before_are_encrypted_once(company, supplier):
    s = company.session
    s.execute(text("UPDATE suppliers SET bank_account = :a WHERE id = :i"), {"a": ACCOUNT, "i": supplier["id"]})
    s.commit()
    from helmos.db import get_engine

    with get_engine().connect() as conn:
        assert reseal.run(conn) >= 1
        assert reseal.run(conn) == 0
    raw = s.execute(text("SELECT bank_account FROM suppliers WHERE id = :i"), {"i": supplier["id"]}).scalar_one()
    assert crypto.is_sealed(raw) and crypto.unseal(raw) == ACCOUNT


def test_a_new_data_key_still_opens_old_values(monkeypatch):
    from helmos.config import get_settings

    s = get_settings()
    old = crypto.seal("123456789")
    monkeypatch.setattr(s, "data_key", "first-data-key-0123456789")
    assert crypto.unseal(old) == "123456789" and not crypto.sealed_with_current(old)
    mid = crypto.seal("123456789")
    monkeypatch.setattr(s, "data_key", "second-data-key-0123456789,first-data-key-0123456789")
    assert crypto.unseal(mid) == "123456789"
    monkeypatch.setattr(s, "data_key", "second-data-key-0123456789")
    with pytest.raises(crypto.SealError):
        crypto.unseal(mid)
    with pytest.raises(crypto.SealError):
        crypto.unseal(old[:-6] + "AAAAA=")


def test_payroll_stays_with_people_who_see_pay(company, client):
    c = company
    join(c, "purchaser", ["purchaser"])
    c.do(
        "admin",
        "hr.create_employee",
        {
            "name": "Mansi Kulkarni",
            "join_date": (c.ctx().today - dt.timedelta(days=400)).isoformat(),
            "state_code": "27",
            "pan": "ABCPK1234F",
            "uan": "100200300400",
            "salary": {"basic": "43210", "hra": "0", "special": "0", "other": "0"},
        },
    )
    c.session.commit()
    h = signed_in(c, "admin")
    assert client.post("/api/agents/payroll_prep/run", headers=h, json={}).status_code == 200
    for who in ("purchaser", "sales_manager"):
        h = signed_in(c, who)
        for method, path in (
            ("GET", "/api/trust/payroll_prep"),
            ("POST", "/api/agents/payroll_prep/run"),
            ("POST", "/api/agents/payroll_prep/shadow"),
        ):
            r = client.request(method, path, headers=h, json={} if method == "POST" else None)
            assert r.status_code == 403 and "43210" not in r.text and "Mansi" not in r.text, (who, path, r.text)
        assert "payroll_prep" not in client.get("/api/agent-runs", headers=h).text
    raw = c.session.execute(text("SELECT pan, uan FROM employees")).one()
    assert all(crypto.is_sealed(x) for x in raw)
    assert "ABCPK1234F" not in client.get("/api/audit", headers=signed_in(c, "admin")).text


def test_people_see_the_approvals_of_their_own_areas(company, supplier, client):
    c = company
    join(c, "purchaser", ["purchaser"])
    ids = {
        who: {i["id"] for i in client.get("/api/inbox?status=all", headers=signed_in(c, who)).json()}
        for who in ("sales_exec", "purchaser", "finance_head_2", "viewer")
    }
    assert supplier["item"] not in ids["sales_exec"]
    assert all(supplier["item"] in ids[w] for w in ("purchaser", "finance_head_2", "viewer"))
    h = signed_in(c, "sales_exec")
    assert client.get(f"/api/inbox/{supplier['item']}", headers=h).status_code == 403
    assert client.post(f"/api/inbox/{supplier['item']}/reject", headers=h, json={}).status_code == 403
    assert client.get("/api/today", headers=h).json()["inbox_open"] == 0


def test_today_and_ask_keep_to_what_the_person_may_read(company, stock, client):
    c = company
    join(c, "purchaser", ["purchaser"])
    c.session.commit()
    t = client.get("/api/today", headers=signed_in(c, "purchaser")).json()
    assert t["overdue"] is None and t["month"] is None and t["top_overdue"] is None and t["orders_today"] is None
    assert client.get("/api/today", headers=signed_in(c, "accountant")).json()["month"] is not None

    def ask(who: str, q: str) -> dict:
        r = client.post("/api/agents/ask/run", headers=signed_in(c, who), json={"type": "question", "text": q})
        assert r.status_code == 200, r.text
        return r.json()["answer"]

    assert ask("accountant", "how much does Konkan owe?")["intent"] == "customer"
    a = ask("purchaser", "how much does Konkan owe?")
    assert a["intent"] == "not_allowed" and "Konkan" not in a["text"]
    # The same answer for a customer that does not exist, so it tells nothing.
    assert ask("purchaser", "how much does Nobody Traders owe?")["text"] == a["text"]
    assert ask("purchaser", "sales this month?")["intent"] == "not_allowed"


def test_an_assistant_cannot_propose_access_changes(company):
    from helmos.mcp import proposals

    for cmd in ("access.add_member", "access.set_roles", "setup.update_settings", "jobs.retry"):
        with pytest.raises(Forbidden):
            proposals.propose(company.ctx("admin"), cmd, {}, client="test", reason="because")


# ------------------------------------------------------------------ guards on the guards


def test_loosening_a_payment_guard_needs_a_second_person(company, client):
    c = company
    h = signed_in(c, "admin")
    gone = c.run("admin", "setup.set_approval_rule", {"remove": "supplier_bank_change", "reason": "in the way"})
    assert gone.status == "pending_approval" and gone.rules == ["loosen_rule"]
    weaker = {
        "id": "supplier_bank_change",
        "command": "p2p.set_supplier_bank",
        "when": "has_open_bills",
        "require_roles": ["finance_head"],
    }
    assert (
        c.run("admin", "setup.set_approval_rule", {"rule": weaker, "reason": "fewer asks"}).status == "pending_approval"
    )
    c.session.commit()
    for patch in (
        {"approvals": []},
        {"purchasing": {"bank_cooling_days": 0}},
        {"roles": {"viewer": {"description": "all", "permissions": ["*"]}}},
    ):
        r = client.patch("/api/config", headers=h, json={"patch": patch, "reason": "quicker"})
        assert r.status_code == 200 and r.json()["status"] == "pending_approval", (patch, r.text)
    assert any(r.id == "supplier_bank_change" and r.when == "true" for r in c.ctx().config.approvals)
    # An ordinary setting still changes at once, and a finance head can agree to the rest.
    r = client.patch(
        "/api/config", headers=h, json={"patch": {"purchasing": {"bank_cooling_days": 45}}, "reason": "safer"}
    )
    assert r.json()["purchasing"]["bank_cooling_days"] == 45
    from helmos.kernel import inbox

    inbox.approve(c.ctx("finance_head"), uuid.UUID(gone.inbox_item_id))
    assert not any(r.id == "supplier_bank_change" for r in c.ctx().config.approvals)


def test_the_guard_itself_cannot_be_removed(company):
    c = company
    with pytest.raises(InvalidState):
        c.run("admin", "setup.set_approval_rule", {"remove": "loosen_rule", "reason": "in the way"})
    # Not even by a matrix saved before the guard existed.
    from helmos.kernel.config import effective_config

    cfg = effective_config(
        "trading",
        {
            "approvals": [
                {
                    "id": "own_rule",
                    "command": "gl.*",
                    "when": "true",
                    "require_roles": ["finance_head"],
                    "protected": True,
                }
            ]
        },
    )
    assert {r.id for r in cfg.approvals if r.locked} == {"loosen_rule", "loosen_by_setup", "loosen_by_settings"}
    assert not next(r for r in cfg.approvals if r.id == "own_rule").protected


def test_every_marked_field_is_found():
    assert privacy.masked("p2p.set_supplier_bank", {"account_number": "123456789"})["account_number"] == "XXXX6789"
    assert privacy.masked("hr.update_employee", {"pan": "ABCPK1234F"})["pan"] == "XXXX234F"
    assert privacy.masked("hr.create_employee", {"uan": None, "name": "x"}) == {"uan": None, "name": "x"}
