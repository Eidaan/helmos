"""Proposals from a person's AI assistant.

The assistant acts for the signed-in user, so it can only propose commands that user may
run. The proposal waits in the inbox as ``mcp:<user id>``: the user (or a colleague) has to
approve it in Helmos, and approval rules still apply after that, because the user's own
approval never counts toward a rule that needs someone else.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from ..kernel import audit, commands, privacy
from ..kernel.context import Ctx
from ..kernel.errors import Forbidden, InvalidInput, InvalidState
from ..kernel.models import InboxItem

# Commands an assistant may never propose: they change who can do what, or how agents act.
BLOCKED_PREFIXES = ("access.", "agents.", "jobs.", "setup.", "kernel.")
MAX_OPEN = 50


def requester(ctx: Ctx) -> str:
    return f"mcp:{ctx.actor.id}"


def propose(
    ctx: Ctx,
    command: str,
    payload: dict[str, Any],
    *,
    client: str,
    reason: str,
    title: str | None = None,
) -> InboxItem:
    if ctx.actor.type != "user":
        raise Forbidden("only a person's assistant can propose")
    if command.startswith(BLOCKED_PREFIXES):
        raise Forbidden(f"{command} can't be proposed from an assistant; do it in Helmos")
    if not reason.strip():
        raise InvalidInput("say why, in a sentence")
    spec = commands.spec(command)
    if not ctx.actor.can(command):
        raise Forbidden(f"you are not allowed to run {command}")
    inp = commands.parse(command, payload)
    mine = requester(ctx)
    open_now = ctx.session.execute(
        select(func.count()).where(InboxItem.status == "open", InboxItem.requested_by == mine)
    ).scalar_one()
    if open_now >= MAX_OPEN:
        raise InvalidState(f"you already have {open_now} assistant proposals waiting; decide some first")
    if title is None and spec.title is not None:
        try:
            title = spec.title(ctx, inp)
        except Exception:  # cosmetic
            title = None
    amount: Decimal | None = None
    if spec.amount is not None:
        try:
            amount = spec.amount(ctx, inp)
        except Exception:
            amount = None
    clean = audit.jsonable(inp.model_dump(mode="json", exclude_unset=True))
    item = InboxItem(
        tenant_id=ctx.tenant_id,
        kind="approval",
        source_type="mcp",
        source=client[:80],
        title=(title or command)[:300],
        summary=f"Proposed by {ctx.actor.label}'s assistant ({client[:80]}): {reason.strip()[:1000]}",
        command=command,
        payload=privacy.sealed(command, clean),
        evidence={"client": client[:80], "reason": reason.strip()[:1000]},
        amount=amount,
        doc_type=spec.doc_type,
        requested_by=mine,
    )
    ctx.session.add(item)
    ctx.session.flush()
    audit.record(
        ctx,
        "mcp.proposed",
        doc_type="inbox_item",
        doc_id=str(item.id),
        payload={"command": command, "client": client[:80]},
    )
    return item
