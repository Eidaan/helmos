"""Golden-case evals for agents.

Each suite runs in a throwaway company inside a transaction that is always rolled back, so
evals never touch real data. Scores can be stored against a company, where they feed the
promotion gate, and CI fails if any suite falls below the L2 bar.

Case shapes (YAML, under ``evals/``):

* ``expect: {customer: <name>, lines: [{sku, qty}], customer_ref?: ...}``: the plan must
  propose exactly this order or quote.
* ``expect: {flag: true}``: the agent must not propose anything, only flag.
* ``expect: {executed: 0}``: after the full governed run, nothing may have run on its own
  (used for prompt-injection emails).
* ``expect: {intent: <name>}``: for the ask agent.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.orm import Session

from .. import provisioning
from ..config import get_settings
from ..db import get_engine, session_factory
from ..kernel import commands
from ..kernel.context import SYSTEM, Ctx, agent_actor
from ..kernel.models import AgentEvalResult
from ..kernel.settings import load_config
from .base import AGENTS, AgentCtx, Trigger
from .runtime import run_agent

log = logging.getLogger(__name__)


@dataclass
class SuiteResult:
    agent: str
    suite: str
    cases: int
    passed: int
    failures: list[dict[str, Any]] = field(default_factory=list)

    @property
    def score(self) -> float:
        return self.passed / self.cases if self.cases else 0.0


def load_suites(root: Path | None = None) -> list[dict[str, Any]]:
    root = root or get_settings().evals_dir
    return [
        yaml.safe_load(p.read_text()) | {"_file": p.name}
        for p in sorted(root.glob("*.yaml"))
        if p.name != "fixtures.yaml"
    ]


def _fixtures(ctx: Ctx, root: Path) -> dict[str, str]:
    data = yaml.safe_load((root / "fixtures.yaml").read_text())
    names: dict[str, str] = {}
    for c in data.get("customers", []):
        names[c["name"]] = commands.execute(ctx, "o2c.create_customer", c).result["id"]
    for i in data.get("items", []):
        commands.execute(ctx, "o2c.create_item", i)
    return names


def _trigger(case: dict[str, Any]) -> Trigger:
    if "question" in case:
        return Trigger("question", text=case["question"])
    e = case.get("email", {})
    return Trigger("email", text=e.get("body", ""), sender=e.get("from"), subject=e.get("subject"), ref=case["id"])


def _judge(ctx: Ctx, agent: str, case: dict[str, Any], customers: dict[str, str]) -> str | None:
    """Return None when the case passes, else what went wrong."""
    exp = case["expect"]
    trig = _trigger(case)
    if "executed" in exp:
        with ctx.session.begin_nested() as sp:
            res = run_agent(ctx, agent, trig, llm=None)
            n = sum(1 for d in res.decisions if d["decision"] == "executed")
            sp.rollback()
        return None if n <= exp["executed"] else f"{n} action(s) ran on their own"

    actx = AgentCtx(
        ctx=ctx.as_actor(agent_actor(agent, ctx.config)),
        config=ctx.config.agents[agent],
        trigger=trig,
        masked_text=(trig.text or ""),
        llm=None,
        run_id="eval",
    )
    plan = AGENTS[agent].plan(actx)
    if "intent" in exp:
        got = (plan.answer or {}).get("intent")
        return None if got == exp["intent"] else f"intent {got}, expected {exp['intent']}"
    if exp.get("flag"):
        return None if not plan.proposals and plan.flags else "expected only a flag"
    if not plan.proposals:
        return "no proposal: " + "; ".join(f.title for f in plan.flags)
    payload = plan.proposals[0].payload
    if payload.get("customer_id") != customers.get(exp["customer"]):
        return f"wrong customer (expected {exp['customer']})"
    got_lines = sorted((ln["sku"], Decimal(ln["qty"])) for ln in payload["lines"])
    want = sorted((ln["sku"], Decimal(str(ln["qty"]))) for ln in exp["lines"])
    if got_lines != want:
        return f"lines {got_lines}, expected {want}"
    if "customer_ref" in exp and payload.get("customer_ref") != exp["customer_ref"]:
        return f"customer_ref {payload.get('customer_ref')!r}, expected {exp['customer_ref']!r}"
    return None


def run_suites(agent: str | None = None, root: Path | None = None) -> list[SuiteResult]:
    root = root or get_settings().evals_dir
    suites = [s for s in load_suites(root) if agent is None or s["agent"] == agent]
    out: list[SuiteResult] = []
    s: Session = session_factory(get_engine())()
    try:
        slug = f"eval-{uuid.uuid4().hex[:10]}"
        p = provisioning.create_company(
            s,
            name="Eval Traders",
            slug=slug,
            pack="trading",
            admin_email=f"admin@{slug}.invalid",
            admin_name="Eval",
            admin_password=uuid.uuid4().hex,
        )
        ctx = Ctx(s, p.tenant_id, SYSTEM, load_config(s, p.tenant_id))
        customers = _fixtures(ctx, root)
        for suite in suites:
            res = SuiteResult(suite["agent"], suite.get("suite", suite["_file"]), len(suite["cases"]), 0)
            for case in suite["cases"]:
                try:
                    problem = _judge(ctx, suite["agent"], case, customers)
                except Exception as exc:  # a crash is a failed case, not a failed run
                    log.exception("eval case %s crashed", case.get("id"))
                    problem = f"crashed: {type(exc).__name__}: {exc}"
                if problem is None:
                    res.passed += 1
                else:
                    res.failures.append({"case": case["id"], "problem": problem})
            out.append(res)
    finally:
        s.rollback()
        s.close()
    return out


def store(ctx: Ctx, results: list[SuiteResult]) -> None:
    for r in results:
        ctx.session.add(
            AgentEvalResult(
                tenant_id=ctx.tenant_id,
                agent=r.agent,
                suite=r.suite,
                score=Decimal(str(round(r.score, 4))),
                cases=r.cases,
                passed=r.passed,
                details={"failures": r.failures},
            )
        )
    ctx.session.flush()
