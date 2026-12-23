"""Do a change once, however many times the request arrives.

The caller sends a key with a change. The key is written in the same transaction as the change
itself, so either both are saved or neither is. The same key again gets the first answer back; two
at the same moment wait for each other, and the second one gets the first one's answer.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from . import audit
from .context import Ctx
from .errors import InvalidInput
from .models import IdempotencyKey

KEY = re.compile(r"^[A-Za-z0-9_\-:.]{8,80}$")
KEEP_DAYS = 7


def once(ctx: Ctx, key: str | None, request: dict[str, Any], fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """Run ``fn`` unless this person already sent ``key``; then return what it answered."""
    if key is None:
        return fn()
    if not KEY.match(key):
        raise InvalidInput("Idempotency-Key must be 8 to 80 letters, digits or - _ : .")
    digest = hashlib.sha256(audit.canonical(request).encode()).hexdigest()
    s = ctx.session
    # Waits here while another request with the same key is still working.
    row_id = s.execute(
        insert(IdempotencyKey)
        .values(tenant_id=ctx.tenant_id, actor=ctx.actor.key, key=key, request_hash=digest)
        .on_conflict_do_nothing(index_elements=["tenant_id", "actor", "key"])
        .returning(IdempotencyKey.id)
    ).scalar_one_or_none()
    if row_id is None:
        row = s.execute(
            select(IdempotencyKey).where(IdempotencyKey.actor == ctx.actor.key, IdempotencyKey.key == key)
        ).scalar_one()
        if row.request_hash != digest:
            raise InvalidInput("this Idempotency-Key was already used for a different request")
        return {**row.response, "replayed": True}
    out = audit.jsonable(fn())
    s.execute(
        text("UPDATE idempotency_keys SET response = CAST(:r AS jsonb) WHERE id = :i"),
        {"r": audit.canonical(out), "i": row_id},
    )
    return out
