"""Deciding Agent Inbox items: approve, edit and approve, reject, or dismiss.

Two kinds of item share one inbox:

* rule approvals, created by :func:`commands.execute` when an approval rule applies;
  the approver signs off on exactly the frozen payload and cannot edit it;
* agent proposals and flags, created by the agent runtime; a person may edit the
  payload before approving, and the edit is kept as a correction the agent learns from.

Maker-checker holds everywhere: nobody approves an item they (or their agent) requested.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from sqlalchemy import select, update

from . import audit, commands, identity, privacy
from .base import utcnow
from .context import Ctx
from .errors import Forbidden, InvalidInput, InvalidState, NotFound
from .models import AgentAction, InboxItem

CorrectionHook = Callable[[Ctx, InboxItem, dict[str, Any], dict[str, Any]], None]
CORRECTION_HOOKS: list[CorrectionHook] = []


def _load_open(ctx: Ctx, item_id: uuid.UUID) -> InboxItem:
    item = ctx.session.execute(select(InboxItem).where(InboxItem.id == item_id).with_for_update()).scalar_one_or_none()
    if item is None:
        raise NotFound("inbox item not found")
    if item.status != "open":
        raise InvalidState(f"this item is already {item.status}")
    return item


def _check_maker_checker(ctx: Ctx, item: InboxItem) -> None:
    if ctx.actor.type != "user":
        raise Forbidden("only a person can decide inbox items")
    if item.requested_by == ctx.actor.key:
        raise Forbidden("you cannot approve your own request")
    if any(a.get("user_id") == ctx.actor.id for a in item.approvals):
        raise InvalidState("you have already approved this item")


def _set_agent_outcome(ctx: Ctx, item: InboxItem, outcome: str, result: dict[str, Any] | None) -> None:
    ctx.session.execute(
        update(AgentAction).where(AgentAction.inbox_item_id == item.id).values(outcome=outcome, result=result)
    )


def _close(ctx: Ctx, item: InboxItem, status: str, note: str | None, result: dict[str, Any] | None) -> None:
    item.status = status
    item.decided_by = ctx.actor.key
    item.decided_at = utcnow()
    item.decision_note = note
    item.result = result
    ctx.session.flush()


def approve(
    ctx: Ctx, item_id: uuid.UUID, *, note: str | None = None, edited_payload: dict[str, Any] | None = None
) -> dict[str, Any]:
    item = _load_open(ctx, item_id)
    _check_maker_checker(ctx, item)

    if item.command is None:
        # A plain flag: acknowledging it closes it.
        _close(ctx, item, "dismissed", note, None)
        audit.record(ctx, "kernel.inbox_dismissed", doc_type="inbox_item", doc_id=str(item.id))
        _set_agent_outcome(ctx, item, "acknowledged", None)
        return {"status": "dismissed", "item_id": str(item.id)}

    if item.source_type == "rule":
        if edited_payload is not None:
            raise InvalidInput("rule approvals approve exactly what was requested; reject and resubmit to change it")
        if not set(ctx.actor.roles) & set(item.required_roles):
            raise Forbidden(f"approving this needs one of these roles: {', '.join(item.required_roles)}")
    elif not ctx.actor.can(item.command):
        raise Forbidden(f"you are not allowed to run {item.command}")

    me = commands.Approval(ctx.actor.id, ctx.actor.label, list(ctx.actor.roles), note)
    item.approvals = [*item.approvals, me.to_dict()]
    audit.record(ctx, "kernel.approve", doc_type="inbox_item", doc_id=str(item.id), payload={"note": note})

    if item.source_type == "rule" and len(item.approvals) < item.required_count:
        ctx.session.flush()
        return {
            "status": "awaiting_more_approvals",
            "item_id": str(item.id),
            "approvals": len(item.approvals),
            "required": item.required_count,
        }

    payload = privacy.opened(item.command, item.payload)
    outcome_label = "approved"
    if edited_payload is not None:
        edited_payload = privacy.with_originals(item.command, edited_payload, item.payload)
        commands.parse(item.command, edited_payload)  # validate before recording the correction
        for hook in CORRECTION_HOOKS:
            hook(ctx, item, privacy.masked(item.command, item.payload), privacy.masked(item.command, edited_payload))
        payload = edited_payload
        outcome_label = "edited"

    requester = identity.resolve(ctx.session, ctx.tenant_id, item.requested_by, ctx.config)
    approvals = [commands.Approval.from_dict(a) for a in item.approvals]
    out = commands.execute(
        ctx.as_actor(requester),
        item.command,
        payload,
        approvals=approvals,
        on_behalf_of=None,
        run_id=str(item.run_id) if item.run_id else None,
    )
    result = out.to_dict()
    _close(ctx, item, "approved", note, result)
    _set_agent_outcome(ctx, item, outcome_label, result)
    return {"status": "approved", "item_id": str(item.id), "outcome": result}


def reject(ctx: Ctx, item_id: uuid.UUID, *, note: str | None = None) -> dict[str, Any]:
    item = _load_open(ctx, item_id)
    _check_maker_checker(ctx, item)
    if item.source_type == "rule" and not set(ctx.actor.roles) & set(item.required_roles):
        raise Forbidden(f"rejecting this needs one of these roles: {', '.join(item.required_roles)}")
    _close(ctx, item, "rejected", note, None)
    _set_agent_outcome(ctx, item, "rejected", None)
    audit.record(ctx, "kernel.reject", doc_type="inbox_item", doc_id=str(item.id), payload={"note": note})
    return {"status": "rejected", "item_id": str(item.id)}
