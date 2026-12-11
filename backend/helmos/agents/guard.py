"""The tool-call guard: every agent proposal passes through toolairlock before it can run.

Untrusted input (an inbound email) is read through the airlock, which spotlights it and
scans it for prompt injection. If the text is flagged, the agent's actor is tainted and
everything it proposes after that needs a person. Arguments that carry an injection are
blocked outright. Each run gets a fresh airlock, so taint never leaks between runs.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import toolairlock as ta

from ..kernel.commands import REGISTRY

log = logging.getLogger(__name__)

_EFFECT = {"write": ta.Effect.WRITE, "external": ta.Effect.EXTERNAL, "destructive": ta.Effect.DESTRUCTIVE}


@dataclass
class Screen:
    risk: str
    findings: list[dict[str, str]] = field(default_factory=list)


@dataclass
class Verdict:
    decision: str  # allow | human | block | deny
    reason: str = ""
    tainted_args: list[str] = field(default_factory=list)


class Guard:
    def __init__(self, agent: str) -> None:
        self.actor = f"agent:{agent}"
        policy = ta.Policy(
            defaults={
                ta.Effect.READ: ta.ApprovalMode.AUTO,
                ta.Effect.WRITE: ta.ApprovalMode.AUTO,
                ta.Effect.EXTERNAL: ta.ApprovalMode.AUTO,  # Helmos autonomy levels decide this
                ta.Effect.DESTRUCTIVE: ta.ApprovalMode.HUMAN,
            },
            taint_untrusted="flagged",
            block_injection_at=ta.Risk.HIGH,
        )
        self.airlock = ta.Airlock(mode=ta.Mode.LIVE, policy=policy, audit=ta.MemoryAuditLog())
        self._inbound = ""

        def read_inbound() -> str:
            return self._inbound

        self.airlock.register(read_inbound, effect=ta.Effect.READ, untrusted_output=True)
        for name, spec in REGISTRY.items():

            def _stub(**kwargs: Any) -> None:  # never called: Helmos runs the command itself
                return None

            self.airlock.register(_stub, name=name, effect=_EFFECT[spec.effect], description=spec.description)

    def screen(self, text: str) -> Screen:
        """Read untrusted text through the airlock. Returns the injection report."""
        self._inbound = text
        self.airlock.call("read_inbound", {}, actor=self.actor)
        report = ta.scan(text)
        findings = [{"kind": f.kind, "detail": f.detail, "risk": f.risk.value} for f in report.findings]
        risk = max(
            (f.risk for f in report.findings),
            key=lambda r: ["none", "low", "high"].index(r.value),
            default=ta.Risk.NONE,
        )
        return Screen(risk.value, findings)

    def check(self, command: str, payload: dict[str, Any]) -> Verdict:
        try:
            p = self.airlock.preview(command, payload, actor=self.actor)
        except ta.InjectionBlocked as exc:
            return Verdict("block", f"guard blocked it: {exc}")
        except ta.PolicyDenied as exc:
            return Verdict("deny", f"guard denied it: {exc}")
        except ta.AirlockError as exc:
            return Verdict("deny", f"guard refused it: {exc}")
        tainted = sorted(p.untrusted_args) if p.untrusted_args else []
        if p.approval == ta.ApprovalMode.AUTO:
            return Verdict("allow", tainted_args=tainted)
        if p.approval == ta.ApprovalMode.DENY:
            return Verdict("deny", "guard policy denies this tool")
        reason = "input was flagged as a possible prompt injection" if self._tainted() else "guard wants a person"
        return Verdict("human", reason, tainted)

    def _tainted(self) -> bool:
        return bool(ta.scan(self._inbound).findings)
