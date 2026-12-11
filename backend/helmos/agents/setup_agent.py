"""The Setup agent: reads a plain description of a company and drafts its setup.

It proposes one ``setup.apply`` with the pack, the overrides and, as evidence, every choice
with the words behind it plus the questions it could not answer. ``setup.apply`` always
waits for an administrator, whatever the agent's autonomy.
"""

from __future__ import annotations

from typing import ClassVar

from ..kernel.models import Tenant
from ..modules.setup.commands import has_books
from ..modules.setup.describe import inr, plan_setup
from .base import AgentCtx, Flag, Plan, Proposal, register

__all__ = ["SetupAgent", "inr"]


class SetupAgent:
    name: ClassVar[str] = "setup"
    reads_untrusted: ClassVar[bool] = True

    def plan(self, actx: AgentCtx) -> Plan:
        # Rules only, no model call, so the description is read as typed: the company's own GSTIN and
        # address are what setup needs, and masking would hide them.
        text = (actx.trigger.text or "").strip()
        if len(text) < 30:
            return Plan(
                flags=[
                    Flag(
                        "Describe the company to set it up",
                        "Write a few sentences: what it sells and to whom, where it is, its GSTIN, last year's "
                        "turnover, where stock is kept and who approves large orders.",
                        1.0,
                    )
                ],
                summary="nothing to read",
            )
        tenant = actx.ctx.session.get(Tenant, actx.ctx.tenant_id)
        current = tenant.pack if tenant else None
        sp = plan_setup(text, current)
        implied = sp.to_dict()  # what the words alone imply, before today's books are taken into account
        if current and sp.pack != current and has_books(actx.ctx):
            # The pack can't change once the books have entries, so propose the rest on today's pack.
            sp.questions.append(
                f"The description reads like a {sp.pack} company, but the books already have entries, "
                f"so it stays on the {current} pack. The other settings still apply."
            )
            sp.pack = current
        n = len(sp.choices)
        reason = f"Set up as a {sp.pack} company with {n} setting{'s' if n != 1 else ''} read from the description"
        if sp.questions:
            reason += f"; {len(sp.questions)} question{'s' if len(sp.questions) != 1 else ''} left for you"
        proposal = Proposal(
            "setup.apply",
            {"pack": sp.pack, "overrides": sp.overrides, "reason": "Setup from the company description"},
            max(0.5, sp.confidence),
            reason,
            title=f"Set up the company as {sp.pack}",
            evidence={"choices": sp.to_dict()["choices"], "questions": sp.questions},
        )
        return Plan(proposals=[proposal], summary=reason, answer=implied)


register(SetupAgent())
