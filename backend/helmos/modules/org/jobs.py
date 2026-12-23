"""The company's own background jobs: seeing them, trying one again, calling one off."""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from ...kernel import jobs, privacy
from ...kernel.base import utcnow
from ...kernel.commands import command
from ...kernel.context import Ctx
from ...kernel.errors import InvalidState, NotFound
from ...kernel.models import Job


class JobRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_id: uuid.UUID
    reason: str = Field(default="", max_length=500)


def _job(ctx: Ctx, job_id: uuid.UUID) -> Job:
    j = ctx.session.execute(
        select(Job).where(Job.id == job_id, Job.tenant_id == ctx.tenant_id).with_for_update()
    ).scalar_one_or_none()
    if j is None:
        raise NotFound("no such job")
    return j


@command("jobs.retry", stage="commit", doc_type="job", title=lambda ctx, i: "Try a background job again")
def retry(ctx: Ctx, inp: JobRef) -> dict[str, Any]:
    """Queue a failed job again, with its tries counted from the start."""
    j = _job(ctx, inp.job_id)
    if j.status != "failed":
        raise InvalidState(f"only a failed job can be tried again; this one is {j.status}")
    j.status, j.attempts, j.run_at, j.finished_at = "queued", 0, utcnow(), None
    return {"id": str(j.id), "status": j.status}


@command(
    "jobs.cancel",
    stage="commit",
    effect="destructive",
    doc_type="job",
    title=lambda ctx, i: "Call off a background job",
)
def cancel(ctx: Ctx, inp: JobRef) -> dict[str, Any]:
    """Call off a job that is waiting, or set a failed one aside."""
    j = _job(ctx, inp.job_id)
    if j.status not in ("queued", "failed"):
        raise InvalidState(f"this job is {j.status}, so it can't be called off")
    j.status, j.finished_at = "cancelled", utcnow()
    return {"id": str(j.id), "status": j.status}


def listing(ctx: Ctx, status: str | None = None, limit: int = 100) -> dict[str, Any]:
    pay = privacy.sees_pay(ctx.actor)
    q = select(Job).where(Job.tenant_id == ctx.tenant_id).order_by(Job.created_at.desc()).limit(limit)
    if status:
        q = q.where(Job.status == status)
    counts = dict(
        ctx.session.execute(
            select(Job.status, func.count()).where(Job.tenant_id == ctx.tenant_id).group_by(Job.status)
        ).all()
    )
    return {
        "counts": counts,
        "jobs": [_row(j, pay) for j in ctx.session.execute(q).scalars()],
    }


def _row(j: Job, pay: bool) -> dict[str, Any]:
    kind = jobs.KINDS.get(j.kind)
    agent = j.payload.get("agent")
    hidden = agent in privacy.PRIVATE_AGENTS and not pay
    return {
        "id": str(j.id),
        "kind": j.kind,
        "label": kind.label if kind else j.kind,
        "agent": agent,
        "status": j.status,
        "attempts": j.attempts,
        "max_attempts": j.max_attempts,
        "created_at": j.created_at,
        "run_at": j.run_at,
        "finished_at": j.finished_at,
        "last_error": ("hidden: this job works with pay data" if hidden and j.last_error else j.last_error),
    }
