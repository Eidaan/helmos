"""Endpoints a scheduler calls (Vercel Cron sends ``Authorization: Bearer $CRON_SECRET``)."""

from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Header

from ..agents.scheduled import run_all
from ..config import get_settings
from ..kernel.errors import NotFound, Unauthorized

router = APIRouter(tags=["cron"])


def _check(authorization: str | None) -> None:
    secret = get_settings().cron_secret
    if not secret:
        raise NotFound("not found")
    if not authorization or not hmac.compare_digest(authorization.encode(), f"Bearer {secret}".encode()):
        raise Unauthorized("wrong or missing cron secret")


@router.get("/cron/agents")
def cron_agents(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    """Run the scheduled agents of every company once."""
    _check(authorization)
    return run_all()
