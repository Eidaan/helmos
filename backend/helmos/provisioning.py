"""Creating a company (tenant) with its first administrator."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .db import _apply_scope
from .kernel import audit
from .kernel.config import deep_merge, effective_config
from .kernel.context import SYSTEM, Ctx
from .kernel.errors import InvalidInput, InvalidState
from .kernel.models import CompanySettings, Membership, Tenant, User
from .kernel.security import check_password_strength, hash_password
from .modules.gl.controlling import seed_cost_centres
from .modules.inv.service import seed_warehouses
from .modules.ledger.service import seed_accounts
from .modules.mfg.service import seed_work_centres

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")


@dataclass
class Provisioned:
    tenant_id: uuid.UUID
    admin_user_id: uuid.UUID


def purge_tenant(session: Session, tenant_id: uuid.UUID) -> None:
    """Delete a company and everything it holds, its posted books and audit log included.

    Only for throwaway companies such as the public demo: the append-only tables refuse a
    delete unless the transaction opts in, and this is the one place that does.
    """
    session.flush()
    session.execute(text("SET LOCAL helmos.allow_purge = 'on'"))
    session.execute(text("DELETE FROM tenants WHERE id = :id"), {"id": tenant_id})
    session.execute(text("SET LOCAL helmos.allow_purge = 'off'"))


def scope(session: Session, tenant_id: uuid.UUID) -> None:
    """Scope the current transaction (and later ones) of ``session`` to a tenant."""
    session.info["tenant_id"] = tenant_id
    _apply_scope(session)


def ensure_user(session: Session, email: str, full_name: str, password: str) -> User:
    email = email.strip().lower()
    user = session.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if user is None:
        check_password_strength(password)
        user = User(email=email, full_name=full_name, password_hash=hash_password(password))
        session.add(user)
        session.flush()
    return user


def add_member(session: Session, tenant_id: uuid.UUID, user: User, roles: list[str]) -> Membership:
    m = session.execute(
        select(Membership).where(Membership.user_id == user.id, Membership.tenant_id == tenant_id)
    ).scalar_one_or_none()
    if m is None:
        m = Membership(user_id=user.id, tenant_id=tenant_id, roles=roles)
        session.add(m)
    else:
        m.roles = sorted(set(m.roles) | set(roles))
    session.flush()
    return m


def create_company(
    session: Session,
    *,
    name: str,
    slug: str,
    pack: str,
    admin_email: str,
    admin_name: str,
    admin_password: str,
    overrides: dict[str, Any] | None = None,
) -> Provisioned:
    if not SLUG.match(slug):
        raise InvalidInput("slug must be 3 to 63 lowercase letters, digits or hyphens")
    if session.execute(select(Tenant.id).where(Tenant.slug == slug)).first():
        raise InvalidState(f"company {slug} already exists")
    over = deep_merge({"company": {"legal_name": name}}, overrides or {})
    config = effective_config(pack, over)
    tenant = Tenant(slug=slug, name=name, pack=pack)
    session.add(tenant)
    session.flush()
    admin = ensure_user(session, admin_email, admin_name, admin_password)
    add_member(session, tenant.id, admin, ["admin"])
    scope(session, tenant.id)
    session.add(CompanySettings(tenant_id=tenant.id, overrides=audit.jsonable(over), version=1))
    ctx = Ctx(session, tenant.id, SYSTEM, config)
    seed_accounts(ctx, config)
    seed_cost_centres(ctx, config)
    seed_work_centres(ctx, config)
    seed_warehouses(ctx)
    audit.record(
        ctx,
        "kernel.create_company",
        doc_type="tenant",
        doc_id=str(tenant.id),
        payload={"name": name, "pack": pack, "admin": admin.email},
    )
    session.flush()
    return Provisioned(tenant.id, admin.id)
