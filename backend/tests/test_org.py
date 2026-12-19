"""Organisation and controls: the access review with segregation-of-duties clashes, role changes
that need a second person, accepted risks, the enterprise structure and the key controls."""

from __future__ import annotations

import datetime as dt

import pytest

from helmos import provisioning
from helmos.kernel import commands as bus
from helmos.kernel.errors import Forbidden, InvalidInput, InvalidState, NotFound
from helmos.modules.org import queries as OQ
from helmos.modules.org import service as svc
from tests.conftest import PASSWORD


def fh2(c) -> bus.Approval:  # type: ignore[no-untyped-def]
    return bus.Approval(str(c.users["finance_head_2"]), "Second Finance", ["finance_head"])


def person(review, name):  # type: ignore[no-untyped-def]
    return next(p for p in review["people"] if p["name"] == name)


def test_access_review_flags_clashing_duties(company):  # type: ignore[no-untyped-def]
    r = OQ.access_review(company.ctx("viewer"))
    admin = person(r, "Admin")
    assert admin["admin"] and admin["scope"] == ["Everything"]
    assert {c["rule_id"] for c in admin["conflicts"]} >= {"supplier_master_payments", "payroll_master_pay"}
    clerk = person(r, "Sales Exec")
    assert clerk["open_conflicts"] == 0 and not clerk["approves"]
    assert r["summary"]["admins"] == 1 and r["summary"]["open_conflicts"] > 0
    # Agents are reviewed too, on their own permissions.
    assert all("subject" in a and a["subject"].startswith("agent:") for a in r["agents"])
    assert any(row["key"] == "finance_head" and row["conflicts"] for row in r["roles"])
    assert svc.roles_clashes(company.ctx().config, ["sales_exec"]) == []


def test_role_changes_need_an_admin_and_a_second_person_for_clashes(company):  # type: ignore[no-untyped-def]
    clerk = str(company.users["sales_exec"])
    with pytest.raises(Forbidden):
        company.run("finance_head", "access.set_roles", {"user_id": clerk, "roles": ["accountant"], "reason": "x y z"})
    with pytest.raises(InvalidState, match="own access"):
        company.run(
            "admin", "access.set_roles", {"user_id": str(company.users["admin"]), "roles": ["viewer"], "reason": "test"}
        )
    with pytest.raises(InvalidInput, match="unknown role"):
        company.run("admin", "access.set_roles", {"user_id": clerk, "roles": ["boss"], "reason": "promotion"})
    # Sales exec plus finance head clashes, so it waits for a finance head.
    out = company.run(
        "admin", "access.set_roles", {"user_id": clerk, "roles": ["sales_exec", "finance_head"], "reason": "Cover"}
    )
    assert out.status == "pending_approval" and "access_clash" in out.rules
    done = company.run("admin", "access.set_roles", {"user_id": clerk, "roles": ["viewer"], "reason": "Moved to MIS"})
    assert done.status == "done" and done.result["roles"] == ["viewer"]
    up = company.run("admin", "access.set_roles", {"user_id": clerk, "roles": ["admin"], "reason": "Second admin"})
    assert up.status == "pending_approval" and "access_grants_admin" in up.rules
    # The only admin can't be removed or demoted.
    with pytest.raises(InvalidState, match="own access"):
        company.run("admin", "access.remove_member", {"user_id": str(company.users["admin"]), "reason": "leaving"})


def test_add_and_remove_members(company):  # type: ignore[no-untyped-def]
    with pytest.raises(NotFound, match="sign up first"):
        company.run("admin", "access.add_member", {"email": "nobody@x.test", "roles": ["viewer"], "reason": "Audit"})
    u = provisioning.ensure_user(company.session, "eidaan@audit.test", "Eidaan", PASSWORD)
    company.session.flush()
    out = company.run(
        "admin", "access.add_member", {"email": "Eidaan@Audit.test", "roles": ["viewer"], "reason": "Audit"}
    )
    assert out.status == "done" and out.result["roles"] == ["viewer"]
    with pytest.raises(InvalidState, match="already has access"):
        company.run(
            "admin", "access.add_member", {"email": "eidaan@audit.test", "roles": ["viewer"], "reason": "Again"}
        )
    gone = company.run("admin", "access.remove_member", {"user_id": str(u.id), "reason": "Audit finished"})
    assert gone.status == "done"
    assert all(p["email"] != "eidaan@audit.test" for p in OQ.access_review(company.ctx())["people"])


def test_accepting_a_clash_with_a_mitigating_control(company):  # type: ignore[no-untyped-def]
    fh = f"user:{company.users['finance_head']}"
    today = company.ctx().today
    payload = {
        "subject": fh,
        "rule_id": "supplier_master_payments",
        "mitigation": "Bank detail changes are called back to the supplier by the accountant before any payment.",
        "review_by": (today + dt.timedelta(days=60)).isoformat(),
    }
    with pytest.raises(InvalidState, match="own access"):
        company.run("finance_head", "access.accept_risk", payload)
    with pytest.raises(InvalidInput, match="within 90 days"):
        company.run(
            "finance_head_2",
            "access.accept_risk",
            {**payload, "review_by": (today + dt.timedelta(days=200)).isoformat()},
        )
    out = company.run("finance_head_2", "access.accept_risk", payload)
    assert out.status == "done"
    with pytest.raises(InvalidState, match="already accepted"):
        company.run("finance_head_2", "access.accept_risk", payload)
    with pytest.raises(InvalidState, match="does not break"):
        company.run(
            "finance_head_2", "access.accept_risk", {**payload, "subject": f"user:{company.users['sales_exec']}"}
        )
    row = person(OQ.access_review(company.ctx()), "Finance Head")
    clash = next(c for c in row["conflicts"] if c["rule_id"] == "supplier_master_payments")
    assert clash["accepted"]["mitigation"].startswith("Bank detail")
    revoked = company.run(
        "finance_head_2", "access.revoke_acceptance", {"acceptance_id": out.result["id"], "reason": "Control stopped"}
    )
    assert revoked.status == "done"
    again = company.run("finance_head_2", "access.accept_risk", payload)
    assert again.status == "done"


def test_structure_and_controls(company):  # type: ignore[no-untyped-def]
    s = OQ.structure(company.ctx())
    assert s["company"]["legal_name"] == "Test Traders" and s["company"]["fiscal_year"]
    assert any(n["key"] == "invoice" and n["next"].startswith("SI/") for n in s["number_series"])
    assert {"Sales", "Stock"} <= {m["name"] for m in s["modules"] if m["on"]}
    c = OQ.controls(company.ctx())
    ids = {r["id"]: r for r in c["rows"]}
    assert ids["audit_trail"]["status"] == "ok" and ids["receivables"]["status"] == "ok"
    assert ids["sod"]["status"] == "attention"
    assert c["ok"] + c["attention"] + c["fail"] == len(c["rows"])


def test_names_for_screens_and_audit_wording(company):  # type: ignore[no-untyped-def]
    names = OQ.people_names(company.ctx("viewer"))
    assert names[f"user:{company.users['admin']}"] == "Admin"
    from helmos.kernel.models import AuditEvent

    c = company.ctx("admin")
    out = bus.execute(c, "hr.create_employee", {"name": "Mansi", "join_date": "2025-02-01"})
    assert out.status == "done"
    ev = c.session.query(AuditEvent).filter(AuditEvent.command == "hr.create_employee").one()
    assert ev.payload["result"]["name"] == "Mansi" and "salary" not in ev.payload["result"]
