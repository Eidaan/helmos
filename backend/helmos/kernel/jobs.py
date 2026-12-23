"""Background work that survives a restart and takes effect once.

A job is a row in Postgres. It is written in the same transaction as whatever asked for it, so a
job never exists for a change that was rolled back, and is never lost for one that was saved.

* **Claiming** uses ``FOR UPDATE SKIP LOCKED``, so several workers never take the same job. A
  claimed job has a lease; if its worker dies, another one takes the job over when it runs out.
* **Settling** happens in the transaction that holds the job's own changes, and only if the lease
  is still ours. A worker that was too slow has everything it did rolled back.
* **Failing** is retried with growing pauses. After the last try the job stays as *failed*, is
  shown on the Background jobs screen, and raises an alert.
* A ``dedupe_key`` makes the same request twice into one job ("this agent, this company, today").

Payloads hold ids, never personal details: they are read by people who look after the server.
"""

from __future__ import annotations

import logging
import random
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import event, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..db import session_factory
from .audit import jsonable
from .base import utcnow
from .models import Job

log = logging.getLogger("helmos.jobs")
FIRST_PAUSE_S = 30
LONGEST_PAUSE_S = 6 * 3600


class GiveUp(Exception):
    """Raised by a job that trying again cannot help."""


@dataclass
class Run:
    """What a handler gets: a session that commits together with the job, and nothing else of it."""

    id: uuid.UUID
    session: Session
    tenant_id: uuid.UUID | None
    payload: dict[str, Any]
    attempt: int
    last_try: bool


Handler = Callable[[Run], dict[str, Any] | None]


@dataclass(frozen=True)
class Kind:
    name: str
    fn: Handler
    label: str
    max_attempts: int
    lease_s: int


KINDS: dict[str, Kind] = {}


def job(name: str, *, label: str, max_attempts: int = 5, lease_s: int = 600) -> Callable[[Handler], Handler]:
    def deco(fn: Handler) -> Handler:
        if name in KINDS:
            raise ValueError(f"job {name} registered twice")
        KINDS[name] = Kind(name, fn, label, max_attempts, lease_s)
        return fn

    return deco


@event.listens_for(Session, "after_begin")
def _worker_scope(session: Session, transaction, connection) -> None:  # type: ignore[no-untyped-def]
    if session.info.get("worker"):
        connection.execute(text("SELECT set_config('app.worker', 'on', true)"))


@contextmanager
def worker_session() -> Iterator[Session]:
    """A session that may see every job, whatever company it is for. For the queue itself only."""
    s = session_factory()()
    s.info["worker"] = True
    try:
        yield s
        s.commit()
    except BaseException:
        s.rollback()
        raise
    finally:
        s.close()


# ------------------------------------------------------------------ asking for work


def enqueue(
    s: Session,
    kind: str,
    payload: dict[str, Any] | None = None,
    *,
    tenant_id: uuid.UUID | None = None,
    dedupe_key: str | None = None,
    run_at: datetime | None = None,
    requested_by: str = "system:system",
) -> uuid.UUID | None:
    """Add a job in the caller's transaction. Returns None when the dedupe key was used before."""
    k = KINDS[kind]
    now = utcnow()
    return s.execute(
        insert(Job)
        .values(
            tenant_id=tenant_id,
            kind=kind,
            payload=jsonable(payload or {}),
            dedupe_key=dedupe_key,
            status="queued",
            max_attempts=k.max_attempts,
            run_at=run_at or now,
            requested_by=requested_by,
            created_at=now,
        )
        .on_conflict_do_nothing(index_elements=["dedupe_key"])
        .returning(Job.id)
    ).scalar_one_or_none()


# ------------------------------------------------------------------ doing it


@dataclass
class Claimed:
    id: uuid.UUID
    lease_id: uuid.UUID
    kind: str
    tenant_id: uuid.UUID | None
    payload: dict[str, Any]
    attempt: int
    max_attempts: int


def pause_after(attempt: int) -> float:
    """Seconds until the next try: 30 s, 1 min, 2 min... up to 6 hours, spread a little so that jobs
    that failed together don't all come back together."""
    base = min(FIRST_PAUSE_S * 2 ** (attempt - 1), LONGEST_PAUSE_S)
    return float(base) * random.uniform(0.9, 1.2)


def claim(only: uuid.UUID | None = None) -> Claimed | None:
    now = utcnow()
    with worker_session() as s:
        due = ((Job.status == "queued") & (Job.run_at <= now)) | ((Job.status == "running") & (Job.lease_until < now))
        q = select(Job).where(due).order_by(Job.run_at).limit(1).with_for_update(skip_locked=True)
        if only is not None:
            q = q.where(Job.id == only)
        j = s.execute(q).scalar_one_or_none()
        if j is None:
            return None
        kind = KINDS.get(j.kind)
        if kind is None or (j.status == "running" and j.attempts >= j.max_attempts):
            why = (
                "this version of Helmos has no such job"
                if kind is None
                else "the server stopped while this was running"
            )
            _close(s, j, "failed", why)
            failed = (j.id, j.kind, why)
        else:
            j.status = "running"
            j.attempts += 1
            j.lease_id = uuid.uuid4()
            j.lease_until = now + timedelta(seconds=kind.lease_s)
            return Claimed(j.id, j.lease_id, j.kind, j.tenant_id, dict(j.payload), j.attempts, j.max_attempts)
    _alert(*failed)
    return claim(only) if only is None else None


def _close(s: Session, j: Job, status: str, error: str | None = None) -> None:
    j.status, j.last_error, j.finished_at = status, error, utcnow()
    j.lease_id = j.lease_until = None
    s.flush()


def _alert(job_id: uuid.UUID, kind: str, why: str) -> None:
    from .. import ops

    label = KINDS[kind].label if kind in KINDS else kind
    ops.record("job", f"A background job failed: {label}", detail={"job": str(job_id), "why": why}, key=kind)


def perform(c: Claimed) -> bool:
    """Run one claimed job. True when it succeeded."""
    kind = KINDS[c.kind]
    s = session_factory()()
    if c.tenant_id is None:
        s.info["worker"] = True
    else:
        s.info["tenant_id"] = c.tenant_id
    started = time.monotonic()
    try:
        out = kind.fn(Run(c.id, s, c.tenant_id, c.payload, c.attempt, c.attempt >= c.max_attempts))
        ours = s.execute(
            update(Job)
            .where(Job.id == c.id, Job.lease_id == c.lease_id, Job.status == "running")
            .values(
                status="done",
                result=jsonable(out or {}),
                last_error=None,
                finished_at=utcnow(),
                lease_id=None,
                lease_until=None,
            )
        ).rowcount
        if not ours:  # it took longer than its lease and someone else has it now
            s.rollback()
            log.warning("job %s (%s) lost its lease; its changes were rolled back", c.id, c.kind)
            return False
        s.commit()
        log.info("job %s (%s) done in %.1fs", c.id, c.kind, time.monotonic() - started)
        return True
    except Exception as exc:
        s.rollback()
        _failed(c, exc)
        return False
    finally:
        s.close()


def _failed(c: Claimed, exc: Exception) -> None:
    from ..logs import scrub

    why = scrub(f"{type(exc).__name__}: {exc}")[:500]
    final = isinstance(exc, GiveUp) or c.attempt >= c.max_attempts
    log.log(logging.ERROR if final else logging.WARNING, "job %s (%s) failed: %s", c.id, c.kind, why, exc_info=exc)
    with worker_session() as s:
        j = s.execute(select(Job).where(Job.id == c.id).with_for_update()).scalar_one_or_none()
        if j is None or j.lease_id != c.lease_id:
            return
        if final:
            _close(s, j, "failed", why)
        else:
            j.status, j.last_error = "queued", why
            j.run_at = utcnow() + timedelta(seconds=pause_after(c.attempt))
            j.lease_id = j.lease_until = None
    if final:
        _alert(c.id, c.kind, why)


def drain(budget_s: float = 240.0, limit: int = 10_000) -> dict[str, int]:
    """Run what is due, one after another, until nothing is left or the time is used up. For hosts
    without a worker process (a cron call) and for tests."""
    until = time.monotonic() + budget_s
    done = failed = 0
    while done + failed < limit and time.monotonic() < until:
        c = claim()
        if c is None:
            break
        if perform(c):
            done += 1
        else:
            failed += 1
    return {"done": done, "failed": failed, "waiting": waiting()}


def waiting() -> int:
    with worker_session() as s:
        return int(
            s.execute(select(func.count()).select_from(Job).where(Job.status.in_(("queued", "running")))).scalar_one()
        )


def soon(job_id: uuid.UUID | None) -> None:
    """After a commit: where no worker is running, do this job now instead of leaving it for one."""
    from .. import ops

    if job_id is None or ops.worker_seen_s() is not None:
        return
    c = claim(only=job_id)
    if c is not None:
        perform(c)
