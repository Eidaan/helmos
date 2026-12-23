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
* ``expect: {proposes: <command>}``, ``{proposals: 0}``, ``{flags_include: [...]}`` and
  ``{no_flags_matching: [...]}``: for watch agents. Text matches are case-insensitive
  substrings of a flag's title or summary.

A case may set ``today:`` (the date the agent wakes up on) and ``setup:``, a list of
``{command, payload}`` steps run before the agent, all rolled back afterwards. In a payload,
``customer: <name>`` becomes the fixture's ``customer_id`` (its code for ``proj.*`` steps),
``supplier: <name>`` the fixture supplier's ``supplier_id``, ``$last`` the id the previous
step returned and ``$step:N`` the id step N returned (counted from 0), anywhere in the
payload. In an email, ``$step:N.<field>`` reads any field of step N's result, such as the
number of a purchase order made in the setup.
"""

from __future__ import annotations

import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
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
from ..kernel.settings import load_config, update_overrides
from ..kernel.text import count
from ..modules.o2c.models import Customer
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


# Setup steps stand in for work people already did and signed off.
_SETUP_APPROVER = commands.Approval("eval-approver", "Eval approver", ["admin", "finance_head", "sales_manager"])


def _fixtures(ctx: Ctx, root: Path) -> dict[str, str]:
    data = yaml.safe_load((root / "fixtures.yaml").read_text())
    names: dict[str, str] = {}
    for c in data.get("customers", []):
        names[c["name"]] = commands.execute(ctx, "o2c.create_customer", c).result["id"]
    if ctx.config.purchasing.enabled:
        # Bank details are on record from well before any case, so no case sees them as just changed.
        early = Ctx(ctx.session, ctx.tenant_id, ctx.actor, ctx.config, datetime(2025, 4, 1, 6, 0, tzinfo=UTC))
        for sup in data.get("suppliers", []):
            bank = sup.get("bank")
            sid = commands.execute(early, "p2p.create_supplier", {k: v for k, v in sup.items() if k != "bank"})
            names["supplier:" + sup["name"]] = sid.result["id"]
            if bank:
                commands.execute(
                    early,
                    "p2p.set_supplier_bank",
                    bank | {"supplier_id": sid.result["id"]},
                    approvals=[_SETUP_APPROVER],
                )
    for i in data.get("items", []):
        commands.execute(ctx, "o2c.create_item", i)
    if (st := data.get("stock")) and ctx.config.inventory.enabled:
        entry = commands.execute(
            ctx,
            "inv.create_stock_entry",
            {"kind": "receipt", "purpose": "opening", "date": st["date"], "lines": st["lines"]},
        ).result["id"]
        commands.execute(ctx, "inv.submit_stock_entry", {"entry_id": entry}, approvals=[_SETUP_APPROVER])
    return names


_STEP = re.compile(r"\$step:(\d+)(?:\.([a-z_]+))?")


def _trigger(case: dict[str, Any], results: list[dict[str, Any]] | None = None) -> Trigger:
    if "description" in case:
        return Trigger("manual", text=case["description"], ref=case["id"])
    if "question" in case:
        return Trigger("question", text=case["question"])
    if "email" not in case:
        return Trigger("schedule", ref=case["id"])
    e = case["email"]

    def fill(text: str) -> str:
        return _STEP.sub(lambda m: str((results or [])[int(m.group(1))].get(m.group(2) or "id", "")), text)

    return Trigger(
        "email",
        text=fill(e.get("body", "")),
        sender=e.get("from"),
        subject=fill(e.get("subject") or "") or None,
        ref=case["id"],
    )


def _sub(v: Any, last: str | None, results: list[dict[str, Any]]) -> Any:
    if v == "$last":
        return last
    if isinstance(v, str) and (m := _STEP.fullmatch(v)):
        return results[int(m.group(1))].get(m.group(2) or "id")
    if isinstance(v, list):
        return [_sub(x, last, results) for x in v]
    if isinstance(v, dict):
        return {k: _sub(x, last, results) for k, x in v.items()}
    return v


def _setup(ctx: Ctx, steps: list[dict[str, Any]], customers: dict[str, str]) -> list[dict[str, Any]]:
    last: str | None = None
    results: list[dict[str, Any]] = []
    for step in steps:
        payload = dict(step.get("payload", {}))
        if "customer" in payload:
            cid = customers[payload.pop("customer")]
            if step["command"].startswith("proj."):  # projects name their customer by code
                payload["customer"] = ctx.session.get(Customer, uuid.UUID(cid)).code
            else:
                payload["customer_id"] = cid
        if "supplier" in payload and step["command"].startswith("p2p."):
            payload["supplier_id"] = customers["supplier:" + payload.pop("supplier")]
        payload = {k: _sub(v, last, results) for k, v in payload.items()}
        out = commands.execute(ctx, step["command"], payload, approvals=[_SETUP_APPROVER])
        if out.status != "done":
            raise RuntimeError(f"setup step {step['command']} did not run: {out.rules}")
        results.append(out.result)
        last = out.result.get("id")
    return results


def _judge(ctx: Ctx, agent: str, case: dict[str, Any], customers: dict[str, str]) -> str | None:
    """Return None when the case passes, else what went wrong."""
    if "today" in case or "setup" in case or "config" in case:
        day = case.get("today")
        if isinstance(day, str):
            day = date.fromisoformat(day)
        now = datetime(day.year, day.month, day.day, 6, 0, tzinfo=UTC) if day else ctx.now
        timed = Ctx(ctx.session, ctx.tenant_id, ctx.actor, ctx.config, now)
        with ctx.session.begin_nested() as sp:
            try:
                if "config" in case:  # e.g. switch a module on for this case only
                    cfg = update_overrides(timed, case["config"], f"eval case {case['id']}")
                    timed = Ctx(ctx.session, ctx.tenant_id, ctx.actor, cfg, now)
                results = _setup(timed, case.get("setup", []), customers)
                return _judge_plan(timed, agent, case, customers, results)
            finally:
                sp.rollback()
    return _judge_plan(ctx, agent, case, customers)


def _judge_watch(plan: Any, exp: dict[str, Any]) -> str | None:
    texts = [f"{f.title} {f.summary}".lower() for f in plan.flags]
    for want in exp.get("flags_include", []):
        if not any(want.lower() in t for t in texts):
            return f"no flag mentions {want!r}; flags: {[f.title for f in plan.flags]}"
    for bad in exp.get("no_flags_matching", []):
        if any(bad.lower() in t for t in texts):
            return f"unexpected flag mentioning {bad!r}"
    if "proposes" in exp and exp["proposes"] not in [p.command for p in plan.proposals]:
        return f"expected a {exp['proposes']} proposal, got {[p.command for p in plan.proposals]}"
    if "proposals" in exp and len(plan.proposals) != exp["proposals"]:
        return f"{count(len(plan.proposals), 'proposal')}, expected {exp['proposals']}"
    if "first_payload" in exp:
        if not plan.proposals:
            return "no proposal to check"
        got = plan.proposals[0].payload
        for k, v in exp["first_payload"].items():
            if not _same(got.get(k), v):
                return f"first proposal has {k}={got.get(k)!r}, expected {v!r}"
    return None


def _same(a: Any, b: Any) -> bool:
    """Equal as text, or as numbers when both read as one ("30.000" is "30")."""
    if str(a) == str(b):
        return True
    try:
        return Decimal(str(a)) == Decimal(str(b))
    except (ArithmeticError, ValueError):
        return False


WATCH_KEYS = {"flags_include", "no_flags_matching", "proposes", "proposals", "first_payload"}


def _dig(d: Any, dotted: str) -> Any:
    for k in dotted.split("."):
        if isinstance(d, list):
            d = next((x for x in d if isinstance(x, dict) and x.get("id") == k), None)
        elif isinstance(d, dict):
            d = d.get(k)
        else:
            return None
    return d


def _judge_setup(plan: Any, exp: dict[str, Any]) -> str | None:
    """``setup:`` maps dotted paths in the plan to wanted values (``pack``, ``overrides.gst...``);
    a list of dicts is addressed by ``id``, ``absent`` means the path must not be set."""
    if [p.command for p in plan.proposals] != ["setup.apply"]:
        return f"expected one setup.apply proposal, got {[p.command for p in plan.proposals]}"
    # Score what the description implies (the agent's answer). The proposal itself may keep today's pack
    # when the throwaway company already has books, which is the runtime's job, not the reading's.
    answer = plan.answer or {}
    payload = answer if "overrides" in answer else plan.proposals[0].payload
    for path, want in exp["setup"].items():
        got = _dig(payload, path)
        if want == "absent":
            if got is not None:
                return f"{path} is {got!r}, expected it unset"
        elif isinstance(want, list) and want and all(isinstance(x, str) for x in want) and isinstance(got, list):
            codes = [x.get("code", x) if isinstance(x, dict) else x for x in got]
            if codes != want:
                return f"{path} is {codes}, expected {want}"
        elif str(got) != str(want):
            return f"{path} is {got!r}, expected {want!r}"
    questions = " ".join((plan.answer or {}).get("questions", [])).lower()
    for q in exp.get("questions_include", []):
        if q.lower() not in questions:
            return f"no question mentions {q!r}"
    return None


def _judge_plan(
    ctx: Ctx,
    agent: str,
    case: dict[str, Any],
    customers: dict[str, str],
    results: list[dict[str, Any]] | None = None,
) -> str | None:
    exp = case["expect"]
    trig = _trigger(case, results)
    if "executed" in exp:
        with ctx.session.begin_nested() as sp:
            res = run_agent(ctx, agent, trig, llm=None)
            n = sum(1 for d in res.decisions if d["decision"] == "executed")
            sp.rollback()
        return None if n <= exp["executed"] else f"{count(n, 'action')} ran on their own"

    actx = AgentCtx(
        ctx=ctx.as_actor(agent_actor(agent, ctx.config)),
        config=ctx.config.agents[agent],
        trigger=trig,
        masked_text=(trig.text or ""),
        llm=None,
        run_id="eval",
        asker=ctx.actor,
    )
    plan = AGENTS[agent].plan(actx)
    if "setup" in exp:
        return _judge_setup(plan, exp)
    if WATCH_KEYS & set(exp):
        return _judge_watch(plan, exp)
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
        company = (yaml.safe_load((root / "fixtures.yaml").read_text()) or {}).get("company")
        if company:
            ctx = Ctx(s, p.tenant_id, SYSTEM, update_overrides(ctx, {"company": company}, "eval fixtures"))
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
