"""Autonomy changes are earned: moving an agent action up a level needs eval scores and
real-world results that clear the pack's promotion bar. Moving down is always allowed.

The change itself is the command ``agents.set_autonomy``, so it is permissioned, can be
put under an approval rule, and lands in the audit trail like everything else.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from ..kernel.commands import command
from ..kernel.config import LEVELS
from ..kernel.context import Ctx
from ..kernel.errors import InvalidInput, InvalidState
from ..kernel.models import AgentAction, AgentEvalResult
from ..kernel.settings import update_overrides

REVIEWED = ("approved", "edited", "rejected")


def stats(ctx: Ctx, agent: str, command_name: str | None = None) -> dict[str, Any]:
    q = select(AgentAction.decision, AgentAction.outcome, func.count()).where(AgentAction.agent == agent)
    if command_name:
        q = q.where(AgentAction.command == command_name)
    rows = ctx.session.execute(q.group_by(AgentAction.decision, AgentAction.outcome)).all()
    by_decision: dict[str, int] = {}
    by_outcome: dict[str, int] = {}
    for decision, outcome, n in rows:
        by_decision[decision] = by_decision.get(decision, 0) + n
        if outcome:
            by_outcome[outcome] = by_outcome.get(outcome, 0) + n
    reviewed = sum(by_outcome.get(o, 0) for o in REVIEWED)
    overrides = by_outcome.get("edited", 0) + by_outcome.get("rejected", 0)
    real = reviewed + by_decision.get("executed", 0)
    latest = ctx.session.execute(
        select(AgentEvalResult).where(AgentEvalResult.agent == agent).order_by(AgentEvalResult.run_at.desc()).limit(1)
    ).scalar_one_or_none()
    return {
        "decisions": by_decision,
        "outcomes": by_outcome,
        "real_cases": real,
        "reviewed": reviewed,
        "override_rate": round(overrides / reviewed, 4) if reviewed else 0.0,
        "eval": (
            {
                "score": float(latest.score),
                "cases": latest.cases,
                "passed": latest.passed,
                "suite": latest.suite,
                "run_at": latest.run_at.isoformat(),
            }
            if latest
            else None
        ),
    }


def check(ctx: Ctx, agent: str, command_name: str, target: str) -> dict[str, Any]:
    cfg = ctx.config.agents.get(agent)
    if cfg is None:
        raise InvalidInput(f"unknown agent {agent}")
    current = cfg.actions[command_name].autonomy if command_name in cfg.actions else "L0"
    s = stats(ctx, agent, command_name)
    reasons: list[str] = []
    if LEVELS.index(target) > max(LEVELS.index(current), LEVELS.index("L1")):
        bar = getattr(ctx.config.promotion, target)
        score = s["eval"]["score"] if s["eval"] else None
        if score is None:
            reasons.append("no eval results yet; run the eval suite first")
        elif score < bar.min_eval_score:
            reasons.append(f"eval score {score:.2f} is below {bar.min_eval_score:.2f}")
        if s["real_cases"] < bar.min_real_cases:
            reasons.append(f"{s['real_cases']} real cases; {bar.min_real_cases} needed")
        if s["reviewed"] and s["override_rate"] > bar.max_override_rate:
            reasons.append(
                f"people changed or rejected {s['override_rate']:.0%} of its proposals; "
                f"at most {bar.max_override_rate:.0%} allowed"
            )
    return {
        "agent": agent,
        "command": command_name,
        "current": current,
        "target": target,
        "allowed": not reasons,
        "reasons": reasons,
        "stats": s,
    }


class SetAutonomy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent: str = Field(min_length=1, max_length=63)
    action: str = Field(min_length=3, max_length=120)
    level: Literal["L0", "L1", "L2", "L3", "L4"]
    reason: str = Field(min_length=3, max_length=500)


@command(
    "agents.set_autonomy",
    stage="commit",
    doc_type="agent",
    title=lambda ctx, i: f"Set {i.agent} {i.action} to {i.level}",
)
def set_autonomy(ctx: Ctx, inp: SetAutonomy) -> dict[str, Any]:
    """Change how much an agent may do on its own for one action. Raising it needs the promotion bar."""
    verdict = check(ctx, inp.agent, inp.action, inp.level)
    if not verdict["allowed"]:
        raise InvalidState("promotion bar not met: " + "; ".join(verdict["reasons"]), details=verdict)
    cfg = update_overrides(ctx, {"agents": {inp.agent: {"actions": {inp.action: {"autonomy": inp.level}}}}}, inp.reason)
    ctx.config = cfg
    return {"id": inp.agent, "status": inp.level, "from": verdict["current"]}


class SetEnabled(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent: str = Field(min_length=1, max_length=63)
    enabled: bool
    reason: str = Field(min_length=3, max_length=500)


@command(
    "agents.set_enabled",
    stage="commit",
    doc_type="agent",
    title=lambda ctx, i: f"{'Turn on' if i.enabled else 'Pause'} {i.agent}",
)
def set_enabled(ctx: Ctx, inp: SetEnabled) -> dict[str, Any]:
    """Turn an agent on or off for this company. Pausing takes effect on its next run."""
    if inp.agent not in ctx.config.agents:
        raise InvalidInput(f"unknown agent {inp.agent}")
    ctx.config = update_overrides(ctx, {"agents": {inp.agent: {"enabled": inp.enabled}}}, inp.reason)
    return {"id": inp.agent, "status": "enabled" if inp.enabled else "paused"}


class SetLimits(BaseModel):
    """Only the fields you send change. Send max_amount or daily_cap as null to remove that limit."""

    model_config = ConfigDict(extra="forbid")
    agent: str = Field(min_length=1, max_length=63)
    action: str = Field(min_length=3, max_length=120)
    max_amount: Decimal | None = Field(default=None, ge=0)
    min_confidence: float | None = Field(default=None, ge=0.5, le=1)
    daily_cap: int | None = Field(default=None, ge=0, le=10000)
    reason: str = Field(min_length=3, max_length=500)


@command(
    "agents.set_limits",
    stage="commit",
    doc_type="agent",
    title=lambda ctx, i: f"Change {i.agent} limits on {i.action}",
)
def set_limits(ctx: Ctx, inp: SetLimits) -> dict[str, Any]:
    """Change an agent action's limits: the largest amount it may handle alone, the confidence it needs and how
    many it may run in a day. Anything outside the limits waits in the Agent Inbox."""
    cfg = ctx.config.agents.get(inp.agent)
    if cfg is None:
        raise InvalidInput(f"unknown agent {inp.agent}")
    if inp.action not in cfg.actions:
        raise InvalidInput(f"{inp.agent} has no action {inp.action}")
    sent = inp.model_fields_set - {"agent", "action", "reason"}
    if not sent:
        raise InvalidInput("send at least one of max_amount, min_confidence or daily_cap")
    if "min_confidence" in sent and inp.min_confidence is None:
        raise InvalidInput("min_confidence cannot be removed, only changed")
    before = cfg.actions[inp.action].model_dump(mode="json")
    patch = {k: getattr(inp, k) for k in sent}
    ctx.config = update_overrides(ctx, {"agents": {inp.agent: {"actions": {inp.action: patch}}}}, inp.reason)
    after = ctx.config.agents[inp.agent].actions[inp.action].model_dump(mode="json")
    return {"id": inp.agent, "status": "changed", "before": before, "after": after}
