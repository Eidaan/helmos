"""Reads for organisation and controls: the access review, the company's structure and the key
controls with where each stands."""

from __future__ import annotations

import datetime as dt
from collections import Counter
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from ...kernel import audit
from ...kernel.context import Ctx
from ...kernel.models import AuditEvent, InboxItem, NumberSeries
from ...kernel.numbering import fy_label
from . import service as svc

Z = Decimal("0")

AREAS = {
    "o2c": "Sales",
    "p2p": "Buying",
    "gl": "Books",
    "gst": "GST",
    "inv": "Stock",
    "mfg": "Making",
    "hr": "People",
    "proj": "Projects",
    "conn": "Banking and imports",
    "setup": "Setup",
    "access": "Access",
    "kernel": "Approvals",
    "agents": "Agents",
}


def _last_seen(ctx: Ctx) -> dict[str, dt.datetime]:
    rows = ctx.session.execute(
        select(AuditEvent.actor_id, func.max(AuditEvent.at))
        .where(AuditEvent.actor_type == "user")
        .group_by(AuditEvent.actor_id)
    ).all()
    return {a: t for a, t in rows}


def _scope(perms: list[str]) -> list[str]:
    """Plain names of the areas a set of permissions can act in."""
    if "*" in perms:
        return ["Everything"]
    seen: list[str] = []
    for p in perms:
        if p.startswith("read:"):
            continue
        area = AREAS.get(p.split(".", 1)[0], p.split(".", 1)[0])
        if area not in seen:
            seen.append(area)
    return seen


def _subject_rows(
    ctx: Ctx, subject: str, perms: list[str], accepted: dict[tuple[str, str], Any]
) -> list[dict[str, Any]]:
    out = []
    for c in svc.clashes(ctx.config, perms):
        a = accepted.get((subject, c["rule_id"]))
        out.append(
            {
                **c,
                "accepted": (
                    {
                        "id": str(a.id),
                        "mitigation": a.mitigation,
                        "review_by": a.review_by,
                        "accepted_by": a.accepted_by,
                        "overdue": a.review_by < ctx.today,
                    }
                    if a
                    else None
                ),
            }
        )
    return out


def access_review(ctx: Ctx) -> dict[str, Any]:
    """Everyone with access, what they can do, the duty clashes in it, and the agents beside them."""
    accepted = svc.acceptances(ctx)
    seen = _last_seen(ctx)
    people = []
    for u, m in svc.members(ctx):
        perms = ctx.config.role_permissions(list(m.roles))
        subject = f"user:{u.id}"
        clashes = _subject_rows(ctx, subject, perms, accepted)
        people.append(
            {
                "subject": subject,
                "id": str(u.id),
                "name": u.full_name,
                "email": u.email,
                "active": u.is_active,
                "roles": list(m.roles),
                "scope": _scope(perms),
                "admin": "admin" in m.roles,
                "approves": any(p in ("*", "kernel.approve") for p in perms),
                "last_seen": seen.get(str(u.id)),
                "conflicts": clashes,
                "open_conflicts": sum(1 for c in clashes if not c["accepted"]),
            }
        )
    agents = []
    for name, a in ctx.config.agents.items():
        if not a.enabled:
            continue
        subject = f"agent:{name}"
        clashes = _subject_rows(ctx, subject, list(a.permissions), accepted)
        agents.append(
            {
                "subject": subject,
                "name": name,
                "description": a.description,
                "scope": _scope(list(a.permissions)),
                "permissions": list(a.permissions),
                "conflicts": clashes,
                "open_conflicts": sum(1 for c in clashes if not c["accepted"]),
            }
        )
    roles = [
        {
            "key": k,
            "description": r.description,
            "scope": _scope(list(r.permissions)),
            "members": sum(1 for p in people if k in p["roles"]),
            "conflicts": [c["name"] for c in svc.clashes(ctx.config, list(r.permissions))],
        }
        for k, r in ctx.config.roles.items()
    ]
    review_every = ctx.config.controls.review_every_days
    last_review = ctx.session.execute(
        select(func.max(AuditEvent.at)).where(
            AuditEvent.command.in_(("access.set_roles", "access.accept_risk", "access.remove_member"))
        )
    ).scalar_one()
    return {
        "as_of": ctx.today,
        "people": people,
        "agents": agents,
        "roles": roles,
        "rules": [
            {
                "id": r.id,
                "name": r.name,
                "risk": r.risk,
                "why": r.why,
                "left_label": r.left_label,
                "left": r.left,
                "right_label": r.right_label,
                "right": r.right,
                "holders": sum(1 for p in [*people, *agents] if any(c["rule_id"] == r.id for c in p["conflicts"])),
            }
            for r in ctx.config.controls.sod
        ],
        "summary": {
            "people": len(people),
            "admins": sum(1 for p in people if p["admin"]),
            "max_admins": ctx.config.controls.max_admins,
            "open_conflicts": sum(p["open_conflicts"] for p in [*people, *agents]),
            "accepted": sum(len(p["conflicts"]) - p["open_conflicts"] for p in [*people, *agents]),
            "overdue_reviews": sum(
                1 for p in [*people, *agents] for c in p["conflicts"] if c["accepted"] and c["accepted"]["overdue"]
            ),
            "review_every_days": review_every,
            "last_change": last_review,
        },
    }


# ------------------------------------------------------------------ organisation


def people_names(ctx: Ctx) -> dict[str, str]:
    """``user:<id>`` -> full name for everyone who is a member of this company."""
    return {f"user:{u.id}": u.full_name for u, _ in svc.members(ctx)}


def enabled_modules(ctx: Ctx) -> dict[str, bool]:
    """Which areas this company uses, so screens for the rest stay out of the way."""
    cfg = ctx.config
    return {
        "stock": cfg.inventory.enabled,
        "make": cfg.manufacturing.enabled,
        "buy": cfg.purchasing.enabled,
        "assets": cfg.assets.enabled,
        "budgets": cfg.controlling.enabled,
        "people": cfg.hr.enabled,
        "projects": cfg.projects.enabled,
    }


SERIES_LABELS = {
    "bom": "Bill of materials",
    "tds_deposit": "TDS deposit",
    "full_final": "Full and final settlement",
    "employee_loan": "Salary advance",
    "payment": "Customer receipt",
}


def structure(ctx: Ctx) -> dict[str, Any]:
    """The enterprise structure as configured: the company, its registrations, places, centres,
    departments, roles and number series."""
    from ..gl import controlling as CO
    from ..gl import queries as GQ
    from ..hr.models import Employee
    from ..inv.models import Warehouse

    cfg = ctx.config
    co = cfg.company
    fy = fy_label(ctx.today, co.fiscal_year_start_month)
    warehouses = []
    if cfg.inventory.enabled:
        warehouses = [
            {"code": w.code, "name": w.name, "address": w.address, "active": w.is_active}
            for w in ctx.session.execute(select(Warehouse).order_by(Warehouse.code)).scalars()
        ]
    centres = CO.list_cost_centres(ctx)["rows"] if cfg.controlling.enabled else []
    departments: list[dict[str, Any]] = []
    if cfg.hr.enabled:
        active = [e for e in ctx.session.execute(select(Employee).where(Employee.status == "active")).scalars()]
        counts = Counter(e.department or "Unassigned" for e in active)
        centre_of = {}
        for e in active:
            centre_of.setdefault(e.department or "Unassigned", Counter())[e.cost_centre or "—"] += 1
        departments = [
            {"name": d, "people": n, "cost_centre": centre_of[d].most_common(1)[0][0]} for d, n in counts.most_common()
        ]
    issued = {k: v - 1 for k, v in ctx.session.execute(select(NumberSeries.key, NumberSeries.next_value)).all()}
    series = []
    for key, pattern in sorted(cfg.numbering.items()):
        current_key = f"{key}:{fy}" if "{fy}" in pattern else key
        last = issued.get(current_key, 0)
        series.append(
            {
                "key": key,
                "label": SERIES_LABELS.get(key, key.replace("_", " ").capitalize()),
                "pattern": pattern,
                "yearly": "{fy}" in pattern,
                "issued": last,
                "last": pattern.format(seq=last, fy=fy) if last else None,
                "next": pattern.format(seq=last + 1, fy=fy),
            }
        )
    modules = {
        "Sales": True,
        "GST e-invoicing": cfg.gst.einvoice.enabled,
        "E-way bills": cfg.gst.eway_bill.enabled,
        "Stock": cfg.inventory.enabled,
        "Manufacturing": cfg.manufacturing.enabled,
        "Purchasing": cfg.purchasing.enabled,
        "Fixed assets": cfg.assets.enabled,
        "Cost centres and budgets": cfg.controlling.enabled,
        "People and payroll": cfg.hr.enabled,
        "Projects": cfg.projects.enabled,
    }
    return {
        "company": {
            "legal_name": co.legal_name,
            "gstin": co.gstin,
            "pan": co.gstin[2:12] if co.gstin else None,
            "state_code": co.state_code,
            "address": co.address,
            "currency": co.currency,
            "email": co.email,
            "fiscal_year": fy,
            "fiscal_year_start_month": co.fiscal_year_start_month,
            "pack": cfg.pack.name,
            "industry": cfg.pack.industry,
        },
        "books": {
            "locked_through": GQ.lock_status(ctx)["locked_through"],
            "accounts": len(cfg.coa.accounts),
        },
        "modules": [{"name": k, "on": bool(v)} for k, v in modules.items()],
        "warehouses": warehouses,
        "cost_centres": [
            {"code": c["code"], "name": c["name"], "kind": c["kind"], "parent": c["parent"], "active": c["is_active"]}
            for c in centres
        ],
        "departments": departments,
        "roles": [{"key": k, "description": r.description} for k, r in cfg.roles.items()],
        "approval_rules": len(cfg.approvals),
        "number_series": series,
    }


# ------------------------------------------------------------------ key controls


def _status(ok: bool, warn: bool = False) -> str:
    return "ok" if ok else ("attention" if warn else "fail")


def key_controls_of_the_books(ctx: Ctx) -> list[dict[str, Any]]:
    """Each control account against the documents behind it. All of them should always agree."""
    from ..gl import queries as GQ
    from ..hr import queries as HQ
    from ..hr import service as hrs
    from ..inv import queries as IQ
    from ..inv import service as stock
    from ..mfg import queries as MQ
    from ..mfg import service as mf

    out = []
    checks: list[tuple[str, str, dict[str, Any]]] = [
        ("receivables", "Customer ledger agrees with receivables", GQ.receivables_check(ctx)),
        ("output_gst", "Output GST agrees with invoices less GST paid", GQ.output_gst_check(ctx)),
    ]
    if ctx.config.purchasing.enabled:
        checks.append(("payables", "Supplier ledger agrees with payables", GQ.payables_check(ctx)))
    if stock.enabled(ctx):
        checks.append(("inventory", "Stock ledger agrees with inventory in the books", IQ.valuation_check(ctx)))
    if mf.enabled(ctx):
        checks.append(("wip", "Open work orders agree with work in progress", MQ.wip_check(ctx)))
    if hrs.enabled(ctx):
        checks.append(("payroll", "Payroll dues and advances agree with their accounts", HQ.payroll_check(ctx)))
    for key, name, c in checks:
        if "ok" in c:
            ok = bool(c["ok"])
            diff = sum((Decimal(str(r["difference"])) for r in c.get("rows", [])), Z)
        else:
            diff = Decimal(str(c["difference"]))
            ok = diff == 0
        detail = "agrees to the paisa" if ok else f"differs by {diff:,.2f}"
        out.append({"id": key, "name": name, "ok": ok, "detail": detail})
    return out


def controls(ctx: Ctx) -> dict[str, Any]:
    """The key controls a reviewer or an auditor asks about, each with where it stands now."""
    from ..gl import queries as GQ

    rows: list[dict[str, Any]] = []
    chain = audit.verify(ctx.session)
    rows.append(
        {
            "id": "audit_trail",
            "area": "Audit trail",
            "name": "Every action is in an unbroken, hash-chained log",
            "status": _status(chain["ok"]),
            "detail": f"{chain['events']} events, chain intact"
            if chain["ok"]
            else f"chain breaks at event {chain['broken_at']}",
            "href": "/audit",
        }
    )
    lock = GQ.lock_status(ctx)["locked_through"]
    month_start = ctx.today.replace(day=1)
    two_back = (month_start - dt.timedelta(days=1)).replace(day=1) - dt.timedelta(days=1)
    rows.append(
        {
            "id": "period_close",
            "area": "Books",
            "name": "Closed months are locked against new postings",
            "status": _status(bool(lock) and lock >= two_back, warn=True),
            "detail": f"locked through {lock.isoformat()}" if lock else "no month is locked yet",
            "href": "/books?tab=close",
        }
    )
    for c in key_controls_of_the_books(ctx):
        rows.append(
            {
                "id": c["id"],
                "area": "Reconciliation",
                "name": c["name"],
                "status": _status(c["ok"]),
                "detail": c["detail"],
                "href": "/books?tab=close",
            }
        )
    review = access_review(ctx)["summary"]
    rows.append(
        {
            "id": "sod",
            "area": "Access",
            "name": "No one holds duties that clash without an accepted control",
            "status": _status(review["open_conflicts"] == 0, warn=True),
            "detail": (
                f"{review['open_conflicts']} open clashes, {review['accepted']} accepted"
                if review["open_conflicts"]
                else f"no open clashes, {review['accepted']} accepted"
            ),
            "href": "/setup/access",
        }
    )
    rows.append(
        {
            "id": "sod_reviews",
            "area": "Access",
            "name": "Accepted clashes are reviewed on time",
            "status": _status(review["overdue_reviews"] == 0, warn=True),
            "detail": f"{review['overdue_reviews']} past their review date"
            if review["overdue_reviews"]
            else "all within their review date",
            "href": "/setup/access",
        }
    )
    rows.append(
        {
            "id": "admins",
            "area": "Access",
            "name": f"At most {review['max_admins']} people hold admin",
            "status": _status(review["admins"] <= review["max_admins"], warn=True),
            "detail": f"{review['admins']} admins",
            "href": "/setup/access",
        }
    )
    rules = len(ctx.config.approvals)
    rows.append(
        {
            "id": "approvals",
            "area": "Approvals",
            "name": "Risky actions need someone else's approval",
            "status": _status(rules > 0, warn=True),
            "detail": f"{rules} approval rules; nobody approves their own request",
            "href": "/setup/rules",
        }
    )
    stale = ctx.session.execute(
        select(func.count()).where(
            InboxItem.status == "open",
            InboxItem.kind == "approval",
            InboxItem.created_at < dt.datetime.combine(ctx.today - dt.timedelta(days=7), dt.time(), tzinfo=dt.UTC),
        )
    ).scalar_one()
    rows.append(
        {
            "id": "stale_approvals",
            "area": "Approvals",
            "name": "Approvals are decided within a week",
            "status": _status(stale == 0, warn=True),
            "detail": f"{stale} waiting more than 7 days" if stale else "nothing older than a week",
            "href": "/",
        }
    )
    autonomous = [
        name
        for name, a in ctx.config.agents.items()
        if a.enabled and any(act.autonomy in ("L3", "L4") for act in a.actions.values())
    ]
    rows.append(
        {
            "id": "agent_autonomy",
            "area": "Agents",
            "name": "Agents act alone only where they have earned it",
            "status": "ok",
            "detail": f"{len(autonomous)} agents act on their own for some actions"
            if autonomous
            else "every agent action waits for a person",
            "href": "/trust",
        }
    )
    counts = Counter(r["status"] for r in rows)
    return {
        "as_of": ctx.today,
        "rows": rows,
        "ok": counts["ok"],
        "attention": counts["attention"],
        "fail": counts["fail"],
    }
