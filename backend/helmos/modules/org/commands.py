"""Access commands. Only an admin changes who can do what, and nobody changes their own access.

* ``access.add_member``: give an existing Helmos account access to this company.
* ``access.set_roles``: change someone's roles. A change that creates a duty clash, or grants
  admin, waits for a finance head.
* ``access.remove_member``: take someone's access away (their history stays in the audit trail).
* ``access.sign_out_member``: end someone's sessions, for a lost phone.
* ``access.accept_risk`` / ``access.revoke_acceptance``: a finance head accepts a duty clash with
  the control that covers it, until a review date, or withdraws that acceptance.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from sqlalchemy import select

from ...kernel import sessions
from ...kernel.base import utcnow
from ...kernel.commands import command
from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState, NotFound
from ...kernel.models import Membership, SignIn, User
from . import schemas as S
from . import service as svc
from .models import SodAcceptance


def _check_roles(ctx: Ctx, roles: list[str]) -> list[str]:
    unknown = sorted(set(roles) - set(ctx.config.roles))
    if unknown:
        raise InvalidInput(f"unknown role {unknown[0]}; this company has {', '.join(sorted(ctx.config.roles))}")
    return sorted(set(roles))


def _membership(ctx: Ctx, user_id: Any) -> tuple[User, Membership]:
    row = ctx.session.execute(
        select(User, Membership)
        .join(Membership, Membership.user_id == User.id)
        .where(User.id == user_id, Membership.tenant_id == ctx.tenant_id)
    ).first()
    if row is None:
        raise NotFound("that person has no access to this company")
    return row[0], row[1]


def _not_self(ctx: Ctx, user_id: Any) -> None:
    if ctx.actor.type == "user" and ctx.actor.id == str(user_id):
        raise InvalidState("nobody changes their own access; ask another admin")


def _new_clashes(ctx: Ctx, before: list[str], after: list[str]) -> list[dict[str, Any]]:
    had = {c["rule_id"] for c in svc.roles_clashes(ctx.config, before)}
    return [c for c in svc.roles_clashes(ctx.config, after) if c["rule_id"] not in had]


# ------------------------------------------------------------------ members


def _add_vars(ctx: Ctx, inp: S.AddMember) -> dict[str, Any]:
    roles = [r for r in inp.roles if r in ctx.config.roles]
    return {"new_conflicts": len(svc.roles_clashes(ctx.config, roles)), "grants_admin": "admin" in roles}


@command(
    "access.add_member",
    stage="commit",
    doc_type="membership",
    rule_vars=_add_vars,
    title=lambda ctx, inp: f"Give {inp.email} access as {', '.join(inp.roles)}",
)
def add_member(ctx: Ctx, inp: S.AddMember) -> dict[str, Any]:
    roles = _check_roles(ctx, inp.roles)
    user = ctx.session.execute(select(User).where(User.email == inp.email)).scalar_one_or_none()
    if user is None or not user.is_active:
        raise NotFound(f"no Helmos account uses {inp.email}; ask them to sign up first, then add them")
    have = ctx.session.execute(
        select(Membership).where(Membership.user_id == user.id, Membership.tenant_id == ctx.tenant_id)
    ).scalar_one_or_none()
    if have is not None:
        raise InvalidState(f"{user.full_name} already has access as {', '.join(have.roles)}")
    ctx.session.add(Membership(user_id=user.id, tenant_id=ctx.tenant_id, roles=roles))
    ctx.session.flush()
    return {
        "id": str(user.id),
        "name": user.full_name,
        "email": user.email,
        "roles": roles,
        "conflicts": [c["name"] for c in svc.roles_clashes(ctx.config, roles)],
    }


def _roles_vars(ctx: Ctx, inp: S.SetRoles) -> dict[str, Any]:
    roles = [r for r in inp.roles if r in ctx.config.roles]
    try:
        _, m = _membership(ctx, inp.user_id)
        before = list(m.roles)
    except NotFound:
        before = []
    return {
        "new_conflicts": len(_new_clashes(ctx, before, roles)),
        "grants_admin": "admin" in roles and "admin" not in before,
    }


def _roles_title(ctx: Ctx, inp: S.SetRoles) -> str:
    try:
        u, _ = _membership(ctx, inp.user_id)
        who = u.full_name
    except NotFound:
        who = "someone"
    return f"Change {who}'s roles to {', '.join(inp.roles)}"


@command("access.set_roles", stage="commit", doc_type="membership", rule_vars=_roles_vars, title=_roles_title)
def set_roles(ctx: Ctx, inp: S.SetRoles) -> dict[str, Any]:
    _not_self(ctx, inp.user_id)
    roles = _check_roles(ctx, inp.roles)
    user, m = _membership(ctx, inp.user_id)
    before = sorted(m.roles)
    if before == roles:
        raise InvalidInput("those are already their roles")
    if "admin" in before and "admin" not in roles and len(svc.admins(ctx)) <= 1:
        raise InvalidState(f"{user.full_name} is the only admin; make someone else admin first")
    new = _new_clashes(ctx, before, roles)
    m.roles = roles
    ctx.session.flush()
    return {
        "id": str(user.id),
        "name": user.full_name,
        "before": before,
        "roles": roles,
        "new_conflicts": [c["name"] for c in new],
    }


@command(
    "access.remove_member",
    stage="commit",
    effect="destructive",
    doc_type="membership",
    title=lambda ctx, inp: f"Remove {_membership(ctx, inp.user_id)[0].full_name}'s access",
)
def remove_member(ctx: Ctx, inp: S.RemoveMember) -> dict[str, Any]:
    _not_self(ctx, inp.user_id)
    user, m = _membership(ctx, inp.user_id)
    if "admin" in m.roles and len(svc.admins(ctx)) <= 1:
        raise InvalidState(f"{user.full_name} is the only admin; make someone else admin first")
    roles = list(m.roles)
    ctx.session.delete(m)
    sessions.end(ctx.session, "access_removed", SignIn.user_id == user.id, SignIn.tenant_id == ctx.tenant_id)
    subject = f"user:{user.id}"
    for a in ctx.session.execute(
        select(SodAcceptance).where(SodAcceptance.subject == subject, SodAcceptance.revoked_at.is_(None))
    ).scalars():
        a.revoked_at = utcnow()
        a.revoked_by = ctx.actor.key
    ctx.session.flush()
    return {"id": str(user.id), "name": user.full_name, "roles": roles, "removed": True}


@command(
    "access.sign_out_member",
    stage="commit",
    effect="destructive",
    doc_type="membership",
    title=lambda ctx, inp: f"Sign {_membership(ctx, inp.user_id)[0].full_name} out everywhere",
)
def sign_out_member(ctx: Ctx, inp: S.SignOutMember) -> dict[str, Any]:
    """End every session someone has in this company, for a lost phone or a shared password. They can
    sign in again; to stop that, remove their access."""
    user, _ = _membership(ctx, inp.user_id)
    n = sessions.end(ctx.session, "ended_by_admin", SignIn.user_id == user.id, SignIn.tenant_id == ctx.tenant_id)
    return {"id": str(user.id), "name": user.full_name, "ended": n}


# ------------------------------------------------------------------ accepted risks


def _subject_perms(ctx: Ctx, subject: str) -> tuple[str, list[str]]:
    kind, _, ident = subject.partition(":")
    if kind == "agent":
        agent = ctx.config.agents.get(ident)
        if agent is None:
            raise NotFound(f"no agent called {ident}")
        return f"{ident} agent", list(agent.permissions)
    user, m = _membership(ctx, ident)
    return user.full_name, ctx.config.role_permissions(list(m.roles))


@command(
    "access.accept_risk",
    stage="commit",
    doc_type="sod_acceptance",
    title=lambda ctx, inp: f"Accept the {inp.rule_id} duty clash for {_subject_perms(ctx, inp.subject)[0]}",
)
def accept_risk(ctx: Ctx, inp: S.AcceptRisk) -> dict[str, Any]:
    if ctx.actor.type == "user" and inp.subject == f"user:{ctx.actor.id}":
        raise InvalidState("nobody accepts a risk in their own access")
    rule = next((r for r in ctx.config.controls.sod if r.id == inp.rule_id), None)
    if rule is None:
        raise NotFound(f"no duty rule called {inp.rule_id}")
    name, perms = _subject_perms(ctx, inp.subject)
    if not any(c["rule_id"] == rule.id for c in svc.clashes(ctx.config, perms)):
        raise InvalidState(f"{name}'s access does not break {rule.name}")
    if inp.review_by <= ctx.today:
        raise InvalidInput("the review date has to be in the future")
    limit = ctx.today + dt.timedelta(days=ctx.config.controls.review_every_days)
    if inp.review_by > limit:
        raise InvalidInput(f"review it within {ctx.config.controls.review_every_days} days, by {limit.isoformat()}")
    have = svc.acceptances(ctx).get((inp.subject, rule.id))
    if have is not None:
        raise InvalidState(f"{rule.name} is already accepted for {name} until {have.review_by.isoformat()}")
    old = ctx.session.execute(
        select(SodAcceptance).where(SodAcceptance.subject == inp.subject, SodAcceptance.rule_id == rule.id)
    ).scalar_one_or_none()
    if old is not None:  # a revoked acceptance makes way for the new one
        ctx.session.delete(old)
        ctx.session.flush()
    a = SodAcceptance(
        tenant_id=ctx.tenant_id,
        subject=inp.subject,
        rule_id=rule.id,
        mitigation=inp.mitigation,
        review_by=inp.review_by,
        accepted_by=ctx.actor.key,
    )
    ctx.session.add(a)
    ctx.session.flush()
    return {"id": str(a.id), "subject": inp.subject, "name": name, "rule": rule.name, "review_by": a.review_by}


@command("access.revoke_acceptance", stage="commit", doc_type="sod_acceptance")
def revoke_acceptance(ctx: Ctx, inp: S.RevokeAcceptance) -> dict[str, Any]:
    a = ctx.session.get(SodAcceptance, inp.acceptance_id)
    if a is None or a.revoked_at is not None:
        raise NotFound("no live acceptance with that id")
    a.revoked_at = utcnow()
    a.revoked_by = ctx.actor.key
    ctx.session.flush()
    return {"id": str(a.id), "rule_id": a.rule_id, "subject": a.subject, "revoked": True, "reason": inp.reason}
