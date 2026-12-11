"""The Trust page: how far each agent is trusted, and whether it has earned it.

For each agent: its autonomy per action, what it did this week, how often people approved
or overrode it, its eval score over time, what it cost, and its latest decisions with the
evidence behind them.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import func, select

from ..config import get_settings
from ..kernel.base import utcnow
from ..kernel.context import Ctx
from ..kernel.errors import NotFound
from ..kernel.models import AgentAction, AgentEvalResult, AgentRun, InboxItem
from . import promotion
from .base import AGENTS


def _cost(tokens: int) -> float:
    return round(tokens / 1_000_000 * get_settings().llm_inr_per_million_tokens, 2)


def _window(ctx: Ctx, agent: str, days: int) -> dict[str, Any]:
    since = utcnow() - timedelta(days=days)
    acts = dict(
        ctx.session.execute(
            select(AgentAction.decision, func.count())
            .where(AgentAction.agent == agent, AgentAction.at >= since)
            .group_by(AgentAction.decision)
        ).all()
    )
    outcomes = dict(
        ctx.session.execute(
            select(AgentAction.outcome, func.count())
            .where(AgentAction.agent == agent, AgentAction.at >= since, AgentAction.outcome.is_not(None))
            .group_by(AgentAction.outcome)
        ).all()
    )
    runs, calls, tokens = ctx.session.execute(
        select(
            func.count(), func.coalesce(func.sum(AgentRun.llm_calls), 0), func.coalesce(func.sum(AgentRun.tokens), 0)
        ).where(AgentRun.agent == agent, AgentRun.started_at >= since, AgentRun.status != "shadow")
    ).one()
    shadow = ctx.session.execute(
        select(func.count()).where(AgentRun.agent == agent, AgentRun.started_at >= since, AgentRun.status == "shadow")
    ).scalar_one()
    flags = ctx.session.execute(
        select(func.count()).where(
            InboxItem.source_type == "agent",
            InboxItem.source == agent,
            InboxItem.kind == "flag",
            InboxItem.created_at >= since,
        )
    ).scalar_one()
    reviewed = sum(outcomes.get(o, 0) for o in promotion.REVIEWED)
    return {
        "days": days,
        "runs": runs,
        "shadow_runs": shadow,
        "actions": sum(acts.values()),
        "by_decision": acts,
        "flags": flags,
        "reviewed": reviewed,
        "approved": outcomes.get("approved", 0),
        "edited": outcomes.get("edited", 0),
        "rejected": outcomes.get("rejected", 0),
        "approval_rate": round(outcomes.get("approved", 0) / reviewed, 4) if reviewed else None,
        "llm_calls": int(calls),
        "tokens": int(tokens),
        "cost_inr": _cost(int(tokens)),
    }


def _trend(ctx: Ctx, agent: str, n: int = 12) -> list[dict[str, Any]]:
    rows = ctx.session.execute(
        select(AgentEvalResult).where(AgentEvalResult.agent == agent).order_by(AgentEvalResult.run_at.desc()).limit(n)
    ).scalars()
    return [
        {"run_at": r.run_at, "score": float(r.score), "cases": r.cases, "passed": r.passed, "suite": r.suite}
        for r in reversed(list(rows))
    ]


def _summary(ctx: Ctx, name: str) -> dict[str, Any]:
    cfg = ctx.config.agents[name]
    s = promotion.stats(ctx, name)
    reviewed = s["reviewed"]
    return {
        "name": name,
        "description": cfg.description,
        "enabled": cfg.enabled,
        "actions": {k: v.model_dump(mode="json") for k, v in cfg.actions.items()},
        "highest_autonomy": max((v.autonomy for v in cfg.actions.values()), default="L0"),
        "week": _window(ctx, name, 7),
        "all_time": {
            "real_cases": s["real_cases"],
            "reviewed": reviewed,
            "approval_rate": round(s["outcomes"].get("approved", 0) / reviewed, 4) if reviewed else None,
            "override_rate": s["override_rate"],
        },
        "eval": s["eval"],
        "eval_trend": _trend(ctx, name),
    }


def overview(ctx: Ctx) -> dict[str, Any]:
    agents = [_summary(ctx, n) for n in ctx.config.agents if n in AGENTS]
    week = [a["week"] for a in agents]
    return {
        "agents": agents,
        "totals": {
            "actions": sum(w["actions"] for w in week),
            "executed": sum(w["by_decision"].get("executed", 0) for w in week),
            "waited": sum(w["by_decision"].get("inbox", 0) for w in week),
            "blocked": sum(w["by_decision"].get("blocked", 0) for w in week),
            "flags": sum(w["flags"] for w in week),
            "tokens": sum(w["tokens"] for w in week),
            "cost_inr": round(sum(w["cost_inr"] for w in week), 2),
        },
        "kill_switch": get_settings().agents_kill_switch,
        "inr_per_million_tokens": get_settings().llm_inr_per_million_tokens,
    }


def detail(ctx: Ctx, name: str, limit: int = 20) -> dict[str, Any]:
    if name not in ctx.config.agents or name not in AGENTS:
        raise NotFound("unknown agent")
    acts = list(
        ctx.session.execute(
            select(AgentAction).where(AgentAction.agent == name).order_by(AgentAction.at.desc()).limit(limit)
        ).scalars()
    )
    items = {
        i.id: i
        for i in ctx.session.execute(
            select(InboxItem).where(InboxItem.id.in_([a.inbox_item_id for a in acts if a.inbox_item_id]))
        ).scalars()
    }
    flags = ctx.session.execute(
        select(InboxItem)
        .where(InboxItem.source_type == "agent", InboxItem.source == name, InboxItem.kind == "flag")
        .order_by(InboxItem.created_at.desc())
        .limit(10)
    ).scalars()
    return _summary(ctx, name) | {
        "month": _window(ctx, name, 30),
        "decisions": [_decision(a, items.get(a.inbox_item_id) if a.inbox_item_id else None) for a in acts],
        "flags": [
            {
                "id": str(f.id),
                "title": f.title,
                "summary": f.summary,
                "status": f.status,
                "at": f.created_at,
                "confidence": f.confidence,
                "evidence": f.evidence,
            }
            for f in flags
        ],
    }


def _decision(a: AgentAction, item: InboxItem | None) -> dict[str, Any]:
    return {
        "id": str(a.id),
        "at": a.at,
        "run_id": str(a.run_id),
        "command": a.command,
        "decision": a.decision,
        "autonomy": a.autonomy,
        "confidence": a.confidence,
        "reason": a.reason,
        "outcome": a.outcome,
        "payload": a.payload,
        "inbox": (
            {
                "id": str(item.id),
                "title": item.title,
                "summary": item.summary,
                "status": item.status,
                "evidence": item.evidence,
                "decided_by": item.decided_by,
                "decision_note": item.decision_note,
            }
            if item
            else None
        ),
    }
