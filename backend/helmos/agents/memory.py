"""Agent memory in pgvector, and the loop that learns from people's edits.

Embeddings are a deterministic hashed character-trigram vector, so memory works offline
and in tests. Swap :func:`embed` for a model embedding by changing one function.
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any

from sqlalchemy import select

from ..kernel.context import Ctx
from ..kernel.inbox import CORRECTION_HOOKS
from ..kernel.models import EMBED_DIM, AgentMemory, InboxItem

_WORD = re.compile(r"[a-z0-9]+")


def normalise(text: str) -> str:
    return " ".join(_WORD.findall(text.lower()))


def embed(text: str) -> list[float]:
    vec = [0.0] * EMBED_DIM
    t = f"  {normalise(text)}  "
    for i in range(len(t) - 2):
        h = hashlib.blake2b(t[i : i + 3].encode(), digest_size=4).digest()
        n = int.from_bytes(h, "big")
        vec[n % EMBED_DIM] += 1.0 if (n >> 16) & 1 else -1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def remember(ctx: Ctx, agent: str, kind: str, key: str, content: dict[str, Any], source: str | None = None) -> None:
    key_n = normalise(key)
    existing = ctx.session.execute(
        select(AgentMemory).where(AgentMemory.agent == agent, AgentMemory.kind == kind, AgentMemory.key == key_n)
    ).scalar_one_or_none()
    if existing:
        existing.content = content
        existing.source = source
    else:
        ctx.session.add(
            AgentMemory(
                tenant_id=ctx.tenant_id,
                agent=agent,
                kind=kind,
                key=key_n,
                content=content,
                embedding=embed(key_n),
                source=source,
            )
        )
    ctx.session.flush()


def recall(
    ctx: Ctx, agent: str, kind: str, text: str, *, max_distance: float = 0.25, limit: int = 3
) -> list[tuple[AgentMemory, float]]:
    vec = embed(text)
    dist = AgentMemory.embedding.cosine_distance(vec)
    rows = ctx.session.execute(
        select(AgentMemory, dist.label("d"))
        .where(AgentMemory.agent == agent, AgentMemory.kind == kind)
        .order_by(dist)
        .limit(limit)
    ).all()
    return [(m, float(d)) for m, d in rows if d is not None and float(d) <= max_distance]


def _learn_from_edit(ctx: Ctx, item: InboxItem, before: dict[str, Any], after: dict[str, Any]) -> None:
    """When a person fixes an agent's line items, remember the phrase they meant."""
    if item.source_type != "agent" or "lines" not in before or "lines" not in after:
        return
    phrases = item.evidence.get("phrases") or []
    for i, (b, a) in enumerate(zip(before["lines"], after["lines"], strict=False)):
        if i >= len(phrases) or not phrases[i]:
            continue
        if (a.get("sku"), a.get("item_id")) != (b.get("sku"), b.get("item_id")) and a.get("sku"):
            remember(ctx, item.source, "item_alias", phrases[i], {"sku": a["sku"]}, source=f"inbox:{item.id}")
    if before.get("customer_id") != after.get("customer_id") and item.evidence.get("customer_phrase"):
        remember(
            ctx,
            item.source,
            "customer_alias",
            item.evidence["customer_phrase"],
            {"customer_id": after["customer_id"]},
            source=f"inbox:{item.id}",
        )


CORRECTION_HOOKS.append(_learn_from_edit)
