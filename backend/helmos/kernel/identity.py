"""Turning stored actor keys (``user:<id>``, ``agent:<name>``) back into actors."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import CompanyConfig
from .context import SYSTEM, Actor, agent_actor, user_actor
from .errors import NotFound
from .models import Membership, User


def load_user_actor(session: Session, user_id: uuid.UUID, tenant_id: uuid.UUID, config: CompanyConfig) -> Actor:
    row = session.execute(
        select(User, Membership)
        .join(Membership, Membership.user_id == User.id)
        .where(User.id == user_id, Membership.tenant_id == tenant_id, User.is_active.is_(True))
    ).first()
    if row is None:
        raise NotFound("user is not a member of this company")
    user, m = row
    return user_actor(user.id, user.full_name, list(m.roles), config)


def resolve(session: Session, tenant_id: uuid.UUID, key: str, config: CompanyConfig) -> Actor:
    kind, _, ident = key.partition(":")
    if kind in ("user", "mcp"):  # mcp: a person's AI assistant acts with that person's rights
        return load_user_actor(session, uuid.UUID(ident), tenant_id, config)
    if kind == "agent":
        return agent_actor(ident, config)
    if kind == "system":
        return SYSTEM
    raise NotFound(f"unknown actor {key}")
