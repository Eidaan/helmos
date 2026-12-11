"""Append-only, hash-chained audit log.

Each event's hash covers the previous hash and the canonical JSON of the event, so any
edit or deletion breaks the chain from that point on. Events are serialised per tenant
with an advisory lock, which keeps ``seq`` gap-free under concurrency.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .base import utcnow
from .context import Ctx
from .models import AuditEvent

GENESIS = "0" * 64


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False)


def jsonable(obj: Any) -> Any:
    return json.loads(canonical(obj))


def _material(ev: dict[str, Any], prev_hash: str) -> str:
    return prev_hash + canonical(ev)


def _event_dict(
    seq: int,
    at: datetime,
    actor_type: str,
    actor_id: str,
    on_behalf_of: str | None,
    command: str,
    doc_type: str | None,
    doc_id: str | None,
    payload: Any,
) -> dict[str, Any]:
    return {
        "seq": seq,
        "at": at.astimezone(UTC).isoformat(),
        "actor": f"{actor_type}:{actor_id}",
        "on_behalf_of": on_behalf_of,
        "command": command,
        "doc_type": doc_type,
        "doc_id": doc_id,
        "payload": payload,
    }


def record(
    ctx: Ctx,
    command: str,
    *,
    doc_type: str | None = None,
    doc_id: str | None = None,
    payload: dict[str, Any] | None = None,
    on_behalf_of: str | None = None,
) -> AuditEvent:
    s = ctx.session
    s.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"audit:{ctx.tenant_id}"})
    last = s.execute(select(AuditEvent.seq, AuditEvent.hash).order_by(AuditEvent.seq.desc()).limit(1)).first()
    seq = (last[0] + 1) if last else 1
    prev = last[1] if last else GENESIS
    at = utcnow()
    body = jsonable(payload or {})
    ev = _event_dict(seq, at, ctx.actor.type, ctx.actor.id, on_behalf_of, command, doc_type, doc_id, body)
    digest = hashlib.sha256(_material(ev, prev).encode()).hexdigest()
    row = AuditEvent(
        tenant_id=ctx.tenant_id,
        seq=seq,
        at=at,
        actor_type=ctx.actor.type,
        actor_id=ctx.actor.id,
        actor_label=ctx.actor.label,
        on_behalf_of=on_behalf_of,
        command=command,
        doc_type=doc_type,
        doc_id=doc_id,
        payload=body,
        prev_hash=prev,
        hash=digest,
    )
    s.add(row)
    s.flush()
    return row


def verify(session: Session) -> dict[str, Any]:
    """Recompute the chain for the session's tenant. Returns the first broken seq, if any."""
    prev = GENESIS
    count = 0
    for row in session.execute(select(AuditEvent).order_by(AuditEvent.seq)).scalars():
        count += 1
        ev = _event_dict(
            row.seq,
            row.at,
            row.actor_type,
            row.actor_id,
            row.on_behalf_of,
            row.command,
            row.doc_type,
            row.doc_id,
            row.payload,
        )
        expected = hashlib.sha256(_material(ev, prev).encode()).hexdigest()
        if row.prev_hash != prev or row.hash != expected or row.seq != count:
            return {"ok": False, "events": count, "broken_at": row.seq}
        prev = row.hash
    return {"ok": True, "events": count, "head": prev}
