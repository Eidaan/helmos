"""Request plumbing: JSON encoding, auth, and a tenant-scoped unit of work per request."""

from __future__ import annotations

import json
import time
import uuid
from collections import defaultdict, deque
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from fastapi import Depends, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from ..db import session_factory
from ..kernel.context import Ctx
from ..kernel.errors import Forbidden, HelmosError, Unauthorized
from ..kernel.identity import load_user_actor
from ..kernel.models import Tenant
from ..kernel.security import read_token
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

    def require(self, permission: str) -> None:
        if not self.ctx.actor.can(permission):
            raise Forbidden(f"you don't have access to {permission.removeprefix('read:')}")


def current(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> Iterator[Req]:
    """Authenticate, open a session scoped to the token's company, commit or roll back."""
    if creds is None or creds.scheme.lower() != "bearer":
        raise Unauthorized("sign in first")
    user_id, tenant_id = read_token(creds.credentials)
    session = session_factory()()
    session.info["tenant_id"] = tenant_id
    try:
        tenant = session.get(Tenant, tenant_id)
        if tenant is None:
            raise Unauthorized("this company no longer exists")
        config = load_config(session, tenant_id)
        actor = load_user_actor(session, user_id, tenant_id, config)
        yield Req(Ctx(session, tenant_id, actor, config), tenant)
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()


class RateLimiter:
    """Small in-process sliding window, enough to slow password guessing on one node."""

    def __init__(self, limit: int, window_s: float) -> None:
        self.limit, self.window = limit, window_s
        self.hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        q = self.hits[key]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            raise TooMany("too many attempts; wait a minute and try again")
        q.append(now)


class TooMany(HelmosError):
    status = 429
    code = "rate_limited"


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "?"
