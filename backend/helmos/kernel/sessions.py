"""Sign-in sessions: one row per place a person is signed in, so any of them can be ended.

A token names its session. Every request looks the row up, so ending it (signing out, choosing a
new password, being removed) works at once, however long the token itself would still last.
"""

from __future__ import annotations

import re
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..config import get_settings
from .base import utcnow
from .errors import Unauthorized
from .models import SignIn
from .security import issue_token

SEEN_EVERY = timedelta(minutes=5)

_BROWSERS = (("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"), ("Chrome/", "Chrome"), ("Safari/", "Safari"))
_SYSTEMS = (
    ("Android", "Android"),
    ("iPhone", "iPhone"),
    ("iPad", "iPad"),
    ("Windows", "Windows"),
    ("Mac OS X", "Mac"),
    ("Linux", "Linux"),
)


def device_label(user_agent: str | None) -> str:
    """ "Chrome on Android": enough to recognise a device, and nothing that tracks a person."""
    ua = user_agent or ""
    system = next((label for mark, label in _SYSTEMS if mark in ua), None)
    browser = next((label for mark, label in _BROWSERS if mark in ua), None)
    if browser:
        return f"{browser} on {system}" if system else browser
    name = re.match(r"[A-Za-z][A-Za-z0-9 ._-]{1,39}", ua)
    return name.group(0).strip() if name else "Unknown device"


def start(s: Session, user_id: uuid.UUID, tenant_id: uuid.UUID, *, kind: str = "token", device: str = "") -> str:
    """Open a session and return its token."""
    now = utcnow()
    row = SignIn(
        user_id=user_id,
        tenant_id=tenant_id,
        kind=kind,
        device=device[:120],
        created_at=now,
        last_seen_at=now,
        expires_at=now + timedelta(minutes=get_settings().token_ttl_minutes),
    )
    s.add(row)
    s.flush()
    return issue_token(user_id, tenant_id, row.id)


def check(s: Session, session_id: uuid.UUID, user_id: uuid.UUID, tenant_id: uuid.UUID) -> SignIn:
    row = s.get(SignIn, session_id)
    now = utcnow()
    if (
        row is None
        or row.revoked_at is not None
        or row.expires_at <= now
        or row.user_id != user_id
        or row.tenant_id != tenant_id
    ):
        raise Unauthorized("you were signed out; sign in again")
    if now - row.last_seen_at > SEEN_EVERY:
        row.last_seen_at = now
    return row


def end(s: Session, reason: str, *where: Any) -> int:
    """End every open session that matches. Returns how many."""
    res = s.execute(
        update(SignIn).where(SignIn.revoked_at.is_(None), *where).values(revoked_at=utcnow(), revoked_reason=reason)
    )
    return int(res.rowcount or 0)


def open_for(s: Session, user_id: uuid.UUID) -> list[SignIn]:
    return list(
        s.execute(
            select(SignIn)
            .where(SignIn.user_id == user_id, SignIn.revoked_at.is_(None), SignIn.expires_at > utcnow())
            .order_by(SignIn.last_seen_at.desc())
        ).scalars()
    )
