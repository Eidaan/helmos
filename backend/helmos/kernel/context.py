"""Who is acting, for which company, and with what configuration."""

from __future__ import annotations

import fnmatch
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal

from sqlalchemy.orm import Session

from .base import utcnow
from .config import CompanyConfig
from .errors import Forbidden

ActorType = Literal["user", "agent", "system"]


PRIVATE_READS = "read:pay."  # pay data: granted only by "*" or a pattern that names it


def permits(permissions: list[str], name: str) -> bool:
    """True when any permission glob matches. ``*`` matches every command but not reads
    unless written as ``*``; reads are named ``read:<area>``.

    Pay data (``read:pay.*``) is the exception: ``read:*`` does not reach it, so a viewer or
    an accountant who reads everything else still sees no one's salary unless a role says so.
    """
    if name.startswith(PRIVATE_READS):
        return any(p == "*" or (p.startswith("read:pay") and fnmatch.fnmatchcase(name, p)) for p in permissions)
    return any(fnmatch.fnmatchcase(name, p) for p in permissions)


@dataclass(frozen=True)
class Actor:
    type: ActorType
    id: str
    label: str
    roles: tuple[str, ...] = ()
    permissions: tuple[str, ...] = ()

    @property
    def key(self) -> str:
        return f"{self.type}:{self.id}"

    def can(self, name: str) -> bool:
        return permits(list(self.permissions), name)


SYSTEM = Actor(type="system", id="system", label="Helmos", roles=("system",), permissions=("*",))


@dataclass
class Ctx:
    session: Session
    tenant_id: uuid.UUID
    actor: Actor
    config: CompanyConfig
    now: datetime = field(default_factory=utcnow)

    @property
    def today(self) -> date:
        return self.now.date()

    def require(self, permission: str) -> None:
        if not self.actor.can(permission):
            raise Forbidden(f"{self.actor.label} is not allowed to {permission}")

    def as_actor(self, actor: Actor) -> Ctx:
        return Ctx(self.session, self.tenant_id, actor, self.config, self.now)


def user_actor(user_id: uuid.UUID, label: str, roles: list[str], config: CompanyConfig) -> Actor:
    return Actor("user", str(user_id), label, tuple(roles), tuple(config.role_permissions(roles)))


def agent_actor(name: str, config: CompanyConfig) -> Actor:
    agent = config.agents.get(name)
    perms = tuple(agent.permissions) if agent else ()
    return Actor("agent", name, f"{name} agent", (f"agent:{name}",), perms)
