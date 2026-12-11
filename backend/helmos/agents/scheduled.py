"""Run every company's scheduled agents, as ``helmos run-agent`` does for one, for cron."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy import select

from ..db import global_session, session_factory
from ..kernel.context import SYSTEM, Ctx
from ..kernel.models import Tenant
from ..kernel.settings import load_config
from .base import AGENTS, Trigger
from .runtime import run_agent

log = logging.getLogger("helmos.agents.scheduled")


def scheduled_agents() -> list[str]:
    """Agents that wake on a schedule: everything that reads no outside text and answers no question."""
    return sorted(n for n, a in AGENTS.items() if not a.reads_untrusted and n != "ask")


def run_all(tenant_ids: list[uuid.UUID] | None = None) -> dict[str, Any]:
    """One scheduled run of each enabled agent in each company. Each run commits on its own, so
    one failure does not undo the rest; the runtime keeps each agent inside its own limits
    (autonomy, amounts, daily caps, the kill switch)."""
    q = select(Tenant).order_by(Tenant.slug)
    if tenant_ids is not None:
        q = q.where(Tenant.id.in_(tenant_ids))
    with global_session() as g:
        tenants = [(t.id, t.slug) for t in g.execute(q).scalars()]
    names = scheduled_agents()
    out: list[dict[str, Any]] = []
    runs = failed = 0
    for tid, slug in tenants:
        s = session_factory()()
        s.info["tenant_id"] = tid
        done: list[dict[str, Any]] = []
        try:
            config = load_config(s, tid)
            s.commit()
            for name in names:
                cfg = config.agents.get(name)
                if cfg is None or not cfg.enabled:
                    continue
                try:
                    res = run_agent(Ctx(s, tid, SYSTEM, config), name, Trigger("schedule"))
                    s.commit()
                    runs += 1
                    done.append({"agent": name, "status": res.status, "decisions": len(res.decisions)})
                except Exception:
                    s.rollback()
                    failed += 1
                    log.exception("scheduled run of %s for %s failed", name, slug)
                    done.append({"agent": name, "status": "error", "decisions": 0})
        except Exception:
            s.rollback()
            failed += 1
            log.exception("could not load %s for its scheduled agents", slug)
        finally:
            s.close()
        out.append({"company": slug, "runs": done})
    return {"companies": len(tenants), "runs": runs, "failed": failed, "by_company": out}
