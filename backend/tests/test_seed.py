from __future__ import annotations

from datetime import date

from sqlalchemy import func, select

from helmos.db import get_engine, session_factory
from helmos.kernel import audit
from helmos.kernel.context import SYSTEM, Ctx
from helmos.kernel.models import AgentRun, InboxItem
from helmos.kernel.settings import load_config
from helmos.modules.o2c import queries
from helmos.seed import seed_demo


def test_demo_seed_builds_a_believable_company() -> None:
    s = session_factory(get_engine())()
    try:
        demo = seed_demo(s, today=date(2026, 12, 11))
        tid = demo.tenant_id
        ctx = Ctx(s, tid, SYSTEM, load_config(s, tid))
        assert len(demo.users) == 6
        ageing = queries.ageing(ctx, as_of=date(2026, 12, 11))
        assert ageing["total"] and float(ageing["total"]) > 0
        assert s.scalar(select(func.count()).select_from(AgentRun)) >= 7
        pending = s.scalars(select(InboxItem).where(InboxItem.status == "open")).all()
        assert len(pending) >= 3
        flagged = [i for i in pending if i.kind == "flag"]
        assert flagged, "the injection email and the unknown sender should leave flags"
        assert audit.verify(s)["ok"]
        assert any("prompt injection" in i.title for i in flagged)
        assert not any("couldn't match" in i.title and "Ganga" in i.title for i in flagged)
    finally:
        s.rollback()
        s.close()
