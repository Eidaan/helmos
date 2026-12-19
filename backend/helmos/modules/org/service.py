"""Access arithmetic: what a set of permissions reaches, and which duty rules it breaks."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from ...kernel.config import CompanyConfig, SodRule
from ...kernel.context import Ctx, permits
from ...kernel.models import Membership, User
from .models import SodAcceptance


def reaches(perms: list[str], commands: list[str]) -> list[str]:
    return [c for c in commands if permits(perms, c)]


def clashes(config: CompanyConfig, perms: list[str]) -> list[dict[str, Any]]:
    """The duty rules these permissions break, with the commands on each side they reach."""
    out = []
    for r in config.controls.sod:
        left, right = reaches(perms, r.left), reaches(perms, r.right)
        if left and right:
            out.append(_rule_out(r, left, right))
    return out


def _rule_out(r: SodRule, left: list[str], right: list[str]) -> dict[str, Any]:
    return {
        "rule_id": r.id,
        "name": r.name,
        "risk": r.risk,
        "why": r.why,
        "left_label": r.left_label,
        "left": left,
        "right_label": r.right_label,
        "right": right,
    }


def roles_clashes(config: CompanyConfig, roles: list[str]) -> list[dict[str, Any]]:
    return clashes(config, config.role_permissions(roles))


def members(ctx: Ctx) -> list[tuple[User, Membership]]:
    return list(
        ctx.session.execute(
            select(User, Membership)
            .join(Membership, Membership.user_id == User.id)
            .where(Membership.tenant_id == ctx.tenant_id)
            .order_by(User.full_name)
        ).all()
    )


def acceptances(ctx: Ctx) -> dict[tuple[str, str], SodAcceptance]:
    rows = ctx.session.execute(select(SodAcceptance).where(SodAcceptance.revoked_at.is_(None))).scalars()
    return {(a.subject, a.rule_id): a for a in rows}


def admins(ctx: Ctx) -> list[User]:
    return [u for u, m in members(ctx) if "admin" in m.roles and u.is_active]
