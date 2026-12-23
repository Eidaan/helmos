"""Request plumbing: JSON encoding, auth, and a tenant-scoped unit of work per request."""

from __future__ import annotations

import hmac
import json
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from fastapi import Depends, Request, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import session_factory
from ..kernel import sessions
from ..kernel.context import Ctx
from ..kernel.errors import Forbidden, Unauthorized
from ..kernel.identity import load_user_actor
from ..kernel.models import Membership, Tenant, User
from ..kernel.security import csrf_token, read_token
from ..kernel.settings import load_config


def _default(o: Any) -> Any:
    if isinstance(o, Decimal):
        return str(o)
    if isinstance(o, datetime | date):
        return o.isoformat()
    if isinstance(o, uuid.UUID):
        return str(o)
    if isinstance(o, BaseModel):
        return o.model_dump(mode="json")
    if hasattr(o, "to_dict"):
        return o.to_dict()
    if isinstance(o, set | tuple):
        return list(o)
    if isinstance(o, Exception):  # a validator's error, inside a 422's details
        return str(o)
    raise TypeError(f"cannot encode {type(o).__name__}")


class HelmosJSON(JSONResponse):
    """Money stays exact: Decimals go out as strings, never floats."""

    def render(self, content: Any) -> bytes:
        return json.dumps(content, default=_default, ensure_ascii=False, separators=(",", ":")).encode()


_bearer = HTTPBearer(auto_error=False)


@dataclass
class Req:
    ctx: Ctx
    tenant: Tenant
    session_id: uuid.UUID

    def require(self, permission: str) -> None:
        if not self.ctx.actor.can(permission):
            raise Forbidden(f"you don't have access to {permission.removeprefix('read:')}")


def current(request: Request, creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> Iterator[Req]:
    """Authenticate, open a session scoped to the token's company, commit or roll back.

    Always used with ``scope="function"``, so the commit happens before the answer goes out. By
    default FastAPI would answer first: the next request could miss what was just saved, and a
    commit the database refuses would have been reported as done."""
    user_id, tenant_id, session_id = _credentials(request, creds)
    session = session_factory()()
    session.info["tenant_id"] = tenant_id
    try:
        sessions.check(session, session_id, user_id, tenant_id)
        tenant = session.get(Tenant, tenant_id)
        if tenant is None:
            raise Unauthorized("this company no longer exists")
        config = load_config(session, tenant_id)
        actor = load_user_actor(session, user_id, tenant_id, config)
        yield Req(Ctx(session, tenant_id, actor, config), tenant, session_id)
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()


# ------------------------------------------------------------------ the browser's cookies

CSRF_COOKIE = "helmos_csrf"
CSRF_HEADER = "x-csrf-token"
WEB_HEADER = "x-helmos-client"  # the web app sends "web": it gets cookies, and never sees a token


def session_cookie() -> str:
    # "__Host-" makes the browser refuse the cookie unless it is Secure and set by this very host.
    return "__Host-helmos_session" if get_settings().https else "helmos_session"


def set_session_cookies(resp: Response, token: str) -> None:
    s = get_settings()
    _, _, sid = read_token(token)
    age = s.token_ttl_minutes * 60
    resp.set_cookie(session_cookie(), token, max_age=age, path="/", httponly=True, secure=s.https, samesite="lax")
    # Readable on purpose: the web app copies it into a header, which another site cannot do.
    resp.set_cookie(CSRF_COOKIE, csrf_token(sid), max_age=age, path="/", secure=s.https, samesite="lax")


def clear_session_cookies(resp: Response) -> None:
    s = get_settings()
    resp.delete_cookie(session_cookie(), path="/", httponly=True, secure=s.https, samesite="lax")
    resp.delete_cookie(CSRF_COOKIE, path="/", secure=s.https, samesite="lax")


def _credentials(
    request: Request, creds: HTTPAuthorizationCredentials | None
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    if creds is not None:
        if creds.scheme.lower() != "bearer":
            raise Unauthorized("sign in first")
        return read_token(creds.credentials)
    cookie = request.cookies.get(session_cookie())
    if not cookie:
        raise Unauthorized("sign in first")
    user_id, tenant_id, sid = read_token(cookie)
    if request.method not in ("GET", "HEAD", "OPTIONS") and not hmac.compare_digest(
        request.headers.get(CSRF_HEADER, ""), csrf_token(sid)
    ):
        raise Forbidden("this request did not come from the Helmos web app; reload the page and try again")
    return user_id, tenant_id, sid


# ------------------------------------------------------------------ signing in


def companies_of(s: Session, user_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = s.execute(
        select(Tenant.id, Tenant.slug, Tenant.name, Membership.roles)
        .join(Membership, Membership.tenant_id == Tenant.id)
        .where(Membership.user_id == user_id)
        .order_by(Tenant.name)
    ).all()
    return [{"id": r.id, "slug": r.slug, "name": r.name, "roles": r.roles} for r in rows]


def sign_in(request: Request, resp: Response, s: Session, user: User, company: str | None = None) -> dict[str, Any]:
    """What every way of signing in ends with: a session for one company. The web app gets it in a
    cookie no script can read; a script or an assistant gets a token in the answer."""
    rows = companies_of(s, user.id)
    if not rows:
        raise Forbidden("this account has no company yet")
    pick = next((r for r in rows if r["slug"] == company), None) if company else rows[0]
    if pick is None:
        raise Forbidden("you are not a member of that company")
    web = request.headers.get(WEB_HEADER) == "web"
    token = sessions.start(
        s,
        user.id,
        pick["id"],
        kind="browser" if web else "token",
        device=sessions.device_label(request.headers.get("user-agent")),
    )
    out: dict[str, Any] = {
        "company": {"slug": pick["slug"], "name": pick["name"]},
        "companies": [{k: r[k] for k in ("slug", "name", "roles")} for r in rows],
    }
    if web:
        set_session_cookies(resp, token)
    else:
        out["token"] = token
    return out
