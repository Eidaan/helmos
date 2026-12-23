"""Endpoints a scheduler calls (Vercel Cron sends ``Authorization: Bearer $CRON_SECRET``)."""

from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Header

from .. import tasks
from ..config import get_settings
from ..kernel import jobs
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
    """The daily round where no worker process runs: queue today's jobs and do what is due, for as
    long as the host lets one call last. What is left over waits for the next call, or for a worker.
    Calling it twice in a day does nothing twice."""
    _check(authorization)
    new = tasks.queue_daily()
    return {"queued": new, **jobs.drain(budget_s=240)}
