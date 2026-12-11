"""The agent runtime: a LangGraph pipeline that every agent run goes through.

    start -> mask -> screen -> plan -> govern -> finish

* **mask**: PII is masked with indimask before anything reaches a model or a trace.
* **screen**: untrusted input is read through toolairlock and scanned for injection.
* **plan**: the agent proposes commands and flags; it changes nothing itself.
* **govern**: each proposal is checked against autonomy, limits, daily caps, the guard
  and the approval rules, then run, sent to the Agent Inbox, or blocked.
* **finish**: the run, its steps and its decisions are stored as the trace.

The rules of autonomy, per action:

====  =====================================================================
L0    off: proposals are dropped.
L1    suggest: every proposal waits in the Agent Inbox.
L2    draft: draft-stage commands run; commit-stage ones wait for a person.
L3    act with approval: internal commits inside limits run; external and
      destructive ones wait.
L4    autonomous inside limits: external effects run too; destructive never.
====  =====================================================================

Limits (``max_amount``, ``min_confidence``, ``daily_cap``) send a proposal to the inbox
instead of running it. Approval rules still apply when an agent runs a command.
"""

from __future__ import annotations

import logging
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from datetime import time as dtime
from decimal import Decimal
from typing import Any, TypedDict

import indimask
from langgraph.graph import END, START, StateGraph
from sqlalchemy import func, select

from ..config import get_settings
from ..kernel import audit, commands
from ..kernel.base import utcnow
from ..kernel.config import LEVELS, AgentActionConfig, AgentConfig
from ..kernel.context import Ctx, agent_actor
from ..kernel.errors import HelmosError, InvalidInput
from ..kernel.models import AgentAction, AgentRun, AgentStep, InboxItem
from .base import AGENTS, AgentCtx, Flag, Plan, Proposal, Trigger
from .guard import Guard, Screen
from .llm import LLMClient

log = logging.getLogger(__name__)
_REF = re.compile(r"^\$ref:(\d+)\.(\w+)$")


@dataclass
class Decision:
    command: str
    decision: str  # executed | inbox | flagged | blocked | skipped
    reason: str
    autonomy: str
    confidence: float
    inbox_item_id: str | None = None
    result: dict[str, Any] | None = None


class RunState(TypedDict, total=False):
    ctx: Ctx
    agent: str
    trigger: Trigger
    run: AgentRun
    config: AgentConfig
    masked: str
    guard: Guard
    screen: Screen
    plan: Plan
    decisions: list[Decision]
    stop: str
    llm: LLMClient | None
    seq: int


def _step(state: RunState, name: str, data: dict[str, Any], started: float) -> None:
    state["seq"] = state.get("seq", 0) + 1
    ctx, run = state["ctx"], state["run"]
    ctx.session.add(
        AgentStep(
            tenant_id=ctx.tenant_id,
            run_id=run.id,
            seq=state["seq"],
            name=name,
            data=audit.jsonable(data),
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
    )


# ---------------------------------------------------------------- nodes


def n_start(state: RunState) -> RunState:
    t0 = time.perf_counter()
    ctx, name = state["ctx"], state["agent"]
    cfg = ctx.config.agents.get(name)
    trig = state["trigger"]
    run = AgentRun(tenant_id=ctx.tenant_id, agent=name, trigger_type=trig.type, trigger_ref=trig.ref)
    ctx.session.add(run)
    ctx.session.flush()
    state["run"] = run
    state["decisions"] = []
    if cfg is None or not cfg.enabled:
        state["stop"] = "agent is turned off for this company"
    elif get_settings().agents_kill_switch:
        state["stop"] = "agents are paused (kill switch is on)"
    else:
        state["config"] = cfg
    _step(state, "start", {"agent": name, "trigger": trig.type, "stop": state.get("stop")}, t0)
    return state


def n_mask(state: RunState) -> RunState:
    t0 = time.perf_counter()
    trig = state["trigger"]
    raw = "\n".join(x for x in (trig.subject, trig.text) if x)
    res = indimask.mask(raw) if raw else None
    state["masked"] = res.text if res else ""
    state["run"].masked_input = state["masked"][:20000]
    state["run"].pii_masked = sum(res.counts().values()) if res else 0
    _step(state, "mask", {"entities": dict(res.counts()) if res else {}}, t0)
    return state


def n_screen(state: RunState) -> RunState:
    t0 = time.perf_counter()
    guard = Guard(state["agent"])
    state["guard"] = guard
    agent = AGENTS[state["agent"]]
    trig = state["trigger"]
    if agent.reads_untrusted and (trig.text or trig.subject):
        state["screen"] = guard.screen("\n".join(x for x in (trig.subject, trig.text) if x))
    else:
        state["screen"] = Screen("none")
    _step(state, "screen", asdict(state["screen"]), t0)
    return state


def n_plan(state: RunState) -> RunState:
    t0 = time.perf_counter()
    ctx = state["ctx"]
    actx = AgentCtx(
        ctx=ctx.as_actor(agent_actor(state["agent"], ctx.config)),
        config=state["config"],
        trigger=state["trigger"],
        masked_text=state["masked"],
        llm=state.get("llm"),
        run_id=str(state["run"].id),
    )
    with ctx.session.begin_nested() as sp:
        plan = AGENTS[state["agent"]].plan(actx)
        sp.rollback()  # planning is read-only; throw away anything it touched by accident
    state["plan"] = plan
    state["run"].planner = plan.planner
    _step(
        state,
        "plan",
        {
            "summary": plan.summary,
            "proposals": [asdict(p) for p in plan.proposals],
            "flags": len(plan.flags),
            "answer": plan.answer,
        },
        t0,
    )
    return state


def _resolve(payload: Any, results: list[Decision]) -> Any:
    if isinstance(payload, dict):
        return {k: _resolve(v, results) for k, v in payload.items()}
    if isinstance(payload, list):
        return [_resolve(v, results) for v in payload]
    if isinstance(payload, str) and (m := _REF.match(payload)):
        i, key = int(m.group(1)), m.group(2)
        if i >= len(results) or results[i].decision != "executed" or not results[i].result:
            raise LookupError(f"needs step {i + 1}, which did not run")
        return results[i].result["result"][key]
    return payload


def _executed_today(ctx: Ctx, agent: str, command: str) -> int:
    start = datetime.combine(ctx.today, dtime.min, tzinfo=utcnow().tzinfo)
    return ctx.session.execute(
        select(func.count())
        .select_from(AgentAction)
        .where(
            AgentAction.agent == agent,
            AgentAction.command == command,
            AgentAction.decision == "executed",
            AgentAction.at >= start,
        )
    ).scalar_one()


def _limits(ctx: Ctx, agent: str, p: Proposal, act: AgentActionConfig, amount: Decimal | None) -> str | None:
    if p.confidence < act.min_confidence:
        return f"confidence {p.confidence:.2f} is below {act.min_confidence:.2f}"
    if act.max_amount is not None and amount is not None and amount > act.max_amount:
        return f"amount Rs {amount:,.0f} is above the agent's limit of Rs {act.max_amount:,.0f}"
    if act.daily_cap is not None and _executed_today(ctx, agent, p.command) >= act.daily_cap:
        return f"daily cap of {act.daily_cap} reached"
    return None


def _may_run(level: str, spec: commands.CommandSpec) -> tuple[bool, str]:
    if level == "L1":
        return False, "suggest-only (L1)"
    if spec.stage == "draft":
        return True, f"draft allowed at {level}"
    if level == "L2":
        return False, "commits need a person at L2"
    if spec.effect == "destructive":
        return False, "destructive actions always need a person"
    if spec.effect == "external" and level != "L4":
        return False, "external effects need a person below L4"
    return True, f"allowed at {level}"


def _to_inbox(
    ctx: Ctx,
    state: RunState,
    p: Proposal,
    payload: dict[str, Any],
    level: str,
    reason: str,
    amount: Decimal | None,
    kind: str = "approval",
) -> InboxItem:
    agent = state["agent"]
    spec = commands.REGISTRY.get(p.command)
    title = p.title
    if title is None and spec is not None and spec.title is not None:
        try:
            title = spec.title(ctx, spec.input.model_validate(payload))
        except Exception:  # title is cosmetic; never fail a run on it
            title = None
    item = InboxItem(
        tenant_id=ctx.tenant_id,
        kind=kind,
        source_type="agent",
        source=agent,
        title=(title or p.command)[:300],
        summary=f"{p.reason}. Waiting because {reason}.",
        command=p.command if kind == "approval" else None,
        payload=audit.jsonable(payload),
        evidence=audit.jsonable({**p.evidence, "why_waiting": reason}),
        confidence=Decimal(str(round(p.confidence, 3))),
        autonomy=level,
        amount=amount,
        doc_type=spec.doc_type if spec else None,
        run_id=state["run"].id,
        requested_by=f"agent:{agent}",
    )
    ctx.session.add(item)
    ctx.session.flush()
    return item


def n_govern(state: RunState) -> RunState:
    t0 = time.perf_counter()
    ctx, agent, plan = state["ctx"], state["agent"], state["plan"]
    cfg, guard = state["config"], state["guard"]
    actx = ctx.as_actor(agent_actor(agent, ctx.config))
    decisions: list[Decision] = []

    for p in plan.proposals:
        act = cfg.actions.get(p.command)
        level = act.autonomy if act else "L0"

        def done(
            decision: str,
            reason: str,
            item: InboxItem | None = None,
            result: dict[str, Any] | None = None,
            payload: dict[str, Any] | None = None,
            _p: Proposal = p,
            _level: str = level,
        ) -> None:
            d = Decision(_p.command, decision, reason, _level, _p.confidence, str(item.id) if item else None, result)
            decisions.append(d)
            ctx.session.add(
                AgentAction(
                    tenant_id=ctx.tenant_id,
                    run_id=state["run"].id,
                    agent=agent,
                    command=_p.command,
                    payload=audit.jsonable(payload if payload is not None else _p.payload),
                    decision=decision,
                    autonomy=_level,
                    confidence=Decimal(str(round(_p.confidence, 3))),
                    reason=reason,
                    inbox_item_id=item.id if item else None,
                    result=audit.jsonable(result) if result else None,
                )
            )

        if act is None or level == "L0":
            done("skipped", "this action is not enabled for the agent")
            continue
        try:
            payload = _resolve(p.payload, decisions)
        except LookupError as exc:
            done("skipped", str(exc))
            continue
        if not actx.actor.can(p.command):
            done("blocked", "the agent has no permission for this command", payload=payload)
            continue
        spec = commands.spec(p.command)
        try:
            inp = commands.parse(p.command, payload)
        except InvalidInput as exc:
            done("blocked", f"invalid proposal: {exc.details.get('errors', exc.message)}", payload=payload)
            continue
        amount = spec.amount(actx, inp) if spec.amount else None

        verdict = guard.check(p.command, payload)
        if verdict.decision in ("block", "deny"):
            flag = _to_inbox(
                ctx,
                state,
                Proposal(p.command, payload, 0.0, verdict.reason, f"Blocked: {p.title or p.command}", p.evidence),
                payload,
                level,
                verdict.reason,
                amount,
                kind="flag",
            )
            done("blocked", verdict.reason, flag, payload=payload)
            continue
        if verdict.decision == "human":
            done(
                "inbox",
                verdict.reason,
                _to_inbox(ctx, state, p, payload, level, verdict.reason, amount),
                payload=payload,
            )
            continue

        may, why = _may_run(level, spec)
        if may:
            limit = _limits(ctx, agent, p, act, amount)  # type: ignore[arg-type]
            if limit:
                may, why = False, limit
        if not may:
            done("inbox", why, _to_inbox(ctx, state, p, payload, level, why, amount), payload=payload)
            continue
        try:
            out = commands.execute(actx, p.command, payload, run_id=str(state["run"].id))
        except HelmosError as exc:
            done("blocked", f"{type(exc).__name__}: {exc.message}", payload=payload)
            continue
        if out.status == "pending_approval":
            item = ctx.session.get(InboxItem, uuid.UUID(out.inbox_item_id)) if out.inbox_item_id else None
            done("inbox", "approval rule: " + ", ".join(out.rules), item, out.to_dict(), payload=payload)
        else:
            done("executed", why, result=out.to_dict(), payload=payload)

    screen = state.get("screen")
    if screen is not None and screen.risk == "high":
        trig = state["trigger"]
        who = trig.sender or "an outside sender"
        plan.flags.insert(
            0,
            Flag(
                f"Possible prompt injection from {who}",
                "This message tries to instruct the agent. Nothing it asked for ran on its own; "
                "every step from it waits for a person.",
                1.0,
                {"findings": screen.findings, "subject": trig.subject},
            ),
        )

    for f in plan.flags:
        item = InboxItem(
            tenant_id=ctx.tenant_id,
            kind="flag",
            source_type="agent",
            source=agent,
            title=f.title[:300],
            summary=f.summary,
            evidence=audit.jsonable(f.evidence),
            confidence=Decimal(str(round(f.confidence, 3))),
            doc_type=f.doc_type,
            doc_id=f.doc_id,
            run_id=state["run"].id,
            requested_by=f"agent:{agent}",
        )
        ctx.session.add(item)
        ctx.session.flush()
        decisions.append(Decision("flag", "flagged", f.title, "-", f.confidence, str(item.id)))

    state["decisions"] = decisions
    _step(state, "govern", {"decisions": [asdict(d) for d in decisions]}, t0)
    return state


def n_finish(state: RunState) -> RunState:
    t0 = time.perf_counter()
    run, ctx = state["run"], state["ctx"]
    run.status = "skipped" if state.get("stop") else "done"
    run.finished_at = utcnow()
    llm = state.get("llm")
    if llm:
        run.llm_calls, run.tokens = llm.calls, llm.tokens
    counts: dict[str, int] = {}
    for d in state.get("decisions", []):
        counts[d.decision] = counts.get(d.decision, 0) + 1
    plan = state.get("plan")
    run.summary = audit.jsonable(
        {
            "stop": state.get("stop"),
            "decisions": counts,
            "plan": plan.summary if plan else None,
            "answer": plan.answer if plan else None,
            "injection_risk": state["screen"].risk if "screen" in state else None,
        }
    )
    _step(state, "finish", {"status": run.status}, t0)
    audit.record(
        ctx.as_actor(agent_actor(state["agent"], ctx.config)),
        "agents.run",
        doc_type="agent_run",
        doc_id=str(run.id),
        payload={"agent": state["agent"], "decisions": counts},
    )
    ctx.session.flush()
    return state


def _build() -> Any:
    g = StateGraph(RunState)
    for name, fn in (
        ("start", n_start),
        ("mask", n_mask),
        ("screen", n_screen),
        ("plan", n_plan),
        ("govern", n_govern),
        ("finish", n_finish),
    ):
        g.add_node(name, fn)
    g.add_edge(START, "start")
    g.add_conditional_edges("start", lambda s: "finish" if s.get("stop") else "mask", ["mask", "finish"])
    g.add_edge("mask", "screen")
    g.add_edge("screen", "plan")
    g.add_edge("plan", "govern")
    g.add_edge("govern", "finish")
    g.add_edge("finish", END)
    return g.compile()


GRAPH = _build()


@dataclass
class RunResult:
    run_id: str
    agent: str
    status: str
    decisions: list[dict[str, Any]] = field(default_factory=list)
    answer: dict[str, Any] | None = None
    summary: str = ""


def run_agent(ctx: Ctx, agent: str, trigger: Trigger, *, llm: LLMClient | None = None) -> RunResult:
    """Run one agent for one trigger inside the caller's transaction."""
    if agent not in AGENTS:
        raise InvalidInput(f"unknown agent {agent}")
    if llm is None:
        llm = LLMClient.from_settings()
    try:
        state: RunState = GRAPH.invoke({"ctx": ctx, "agent": agent, "trigger": trigger, "llm": llm})
    except Exception:
        log.exception("agent %s run failed", agent)
        raise
    plan = state.get("plan")
    return RunResult(
        run_id=str(state["run"].id),
        agent=agent,
        status=state["run"].status,
        decisions=[asdict(d) for d in state.get("decisions", [])],
        answer=plan.answer if plan else None,
        summary=plan.summary if plan else (state.get("stop") or ""),
    )


__all__ = ["LEVELS", "RunResult", "run_agent"]
