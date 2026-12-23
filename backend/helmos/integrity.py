"""Do the books add up? Asked after a restore, an update and in tests, for every company.

For each company: debits equal credits, each control account agrees with the documents behind it,
and the audit chain is unbroken. Row counts and totals make a fingerprint, so a restored copy can
be compared with what was backed up.
"""

from __future__ import annotations

import hashlib
import uuid
from typing import Any

from sqlalchemy import func, select, text

from .db import get_engine, global_session, tenant_session
from .kernel import audit, reseal
from .kernel.base import TENANT_TABLES
from .kernel.context import SYSTEM, Ctx
from .kernel.models import Tenant
from .kernel.settings import load_config
from .modules.ledger import service as gl
from .modules.ledger.models import JournalLine
from .modules.org.queries import key_controls_of_the_books

# These change by themselves, so they say nothing about whether a copy is complete.
MOVING = {"idempotency_keys", "jobs"}


def company(tid: uuid.UUID) -> dict[str, Any]:
    with tenant_session(tid) as s:
        t = s.get(Tenant, tid)
        assert t is not None
        ctx = Ctx(s, tid, SYSTEM, load_config(s, tid))
        problems = []
        if not gl.trial_balance(ctx)["balanced"]:
            problems.append("the trial balance does not balance")
        for c in key_controls_of_the_books(ctx):
            if not c["ok"]:
                problems.append(f"{c['name'][0].lower()}{c['name'][1:]}: {c['detail']}")
        chain = audit.verify(s)
        if not chain["ok"]:
            problems.append(f"the audit chain is broken at entry {chain['broken_at']}")
        if lost := reseal.unreadable(s.connection(), tid):
            problems.append(f"{lost} encrypted bank or personal numbers cannot be opened with this server's keys")
        debits = s.execute(select(func.coalesce(func.sum(JournalLine.debit), 0))).scalar_one()
        counts = {
            table: int(s.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())  # noqa: S608  (our own names)
            for table in sorted(set(TENANT_TABLES) - MOVING)
        }
        mark = hashlib.sha256(f"{sorted(counts.items())}|{debits}|{chain.get('head')}".encode()).hexdigest()[:16]
        return {
            "company": t.slug,
            "problems": problems,
            "rows": sum(counts.values()),
            "total_debits": str(debits),
            "audit_entries": chain["events"],
            "fingerprint": mark,
        }


def everything() -> dict[str, Any]:
    with global_session() as s:
        tenants = list(s.execute(select(Tenant.id).order_by(Tenant.slug)).scalars())
        users = int(s.execute(text("SELECT count(*) FROM users")).scalar_one())
    with get_engine().connect() as c:
        schema = c.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    out = [company(t) for t in tenants]
    whole = hashlib.sha256("|".join(f"{c['company']}:{c['fingerprint']}" for c in out).encode()).hexdigest()[:16]
    return {
        "ok": not any(c["problems"] for c in out),
        "schema": schema,
        "users": users,
        "companies": out,
        "fingerprint": whole,
    }
