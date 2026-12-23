"""The background jobs Helmos has, the daily round, and the worker process that does them."""

from __future__ import annotations

import logging
import signal
import threading
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from datetime import time as dtime
from typing import Any
from urllib.parse import urlencode

from sqlalchemy import delete, select, text

from . import bootstrap, mailer, ops
from .agents import AGENTS, Trigger, run_agent
from .agents.scheduled import scheduled_agents
from .api.limits import clear_old
from .config import get_settings
from .db import global_session, tenant_session
from .kernel import idempotency, jobs
from .kernel.base import utcnow
from .kernel.context import SYSTEM, Ctx
from .kernel.models import IdempotencyKey, Job, SignIn, Tenant, User
from .kernel.security import issue_purpose_token, password_fingerprint
from .kernel.settings import load_config
from .seed import DEMO_SLUG

log = logging.getLogger("helmos.worker")
RESET_MINUTES = 30
DAILY_AT = dtime(2, 30)  # UTC, 08:00 in India
KEEP_DAYS = 30


# ------------------------------------------------------------------ the jobs


@jobs.job("agents.run", label="Daily agent run", max_attempts=4)
def _agent(run: jobs.Run) -> dict[str, Any]:
    """One scheduled agent in one company. Everything it files is saved with the job or not at all."""
    assert run.tenant_id is not None
    name = str(run.payload["agent"])
    config = load_config(run.session, run.tenant_id)
    cfg = config.agents.get(name)
    if cfg is None or not cfg.enabled or name not in AGENTS:
        return {"status": "off"}  # turned off after it was queued
    res = run_agent(Ctx(run.session, run.tenant_id, SYSTEM, config), name, Trigger("schedule", ref=str(run.id)))
    return {"status": res.status, "decisions": len(res.decisions)}


@jobs.job("auth.reset_email", label="Password reset email", max_attempts=4, lease_s=120)
def _reset_email(run: jobs.Run) -> dict[str, Any]:
    """The link is made here and not when it was asked for, so it is never stored anywhere."""
    asked_at = datetime.fromisoformat(run.payload["asked_at"])
    if utcnow() - asked_at > timedelta(minutes=RESET_MINUTES):
        raise jobs.GiveUp("the email could not be sent while it was still wanted")
    user = run.session.get(User, uuid.UUID(run.payload["user_id"]))
    if user is None or not user.is_active:
        return {"sent": False}
    token = issue_purpose_token(
        "reset", {"sub": str(user.id), "fp": password_fingerprint(user.password_hash)}, RESET_MINUTES
    )
    link = f"{get_settings().public_url}/reset-password?{urlencode({'token': token})}"
    ok = mailer.send(
        user.email,
        "Reset your Helmos password",
        f"Hello {user.full_name},\n\nTo choose a new Helmos password, open this link within {RESET_MINUTES} minutes:\n\n"
        f"{link}\n\nThe link works once. If you did not ask for this, ignore this email; your password stays as it is.\n",
        # The provider drops a second message with the same key, should this run twice.
        key=str(run.id),
    )
    if not ok:
        raise RuntimeError("the email service did not accept the message")
    return {"sent": True}


@jobs.job("demo.refresh", label="Demo company refresh", max_attempts=3)
def _demo(run: jobs.Run) -> dict[str, Any]:
    if not get_settings().demo_mode:
        return {"status": "off"}
    did = bootstrap.run()
    with global_session() as s:  # the refresh may have replaced the company, and its jobs with it
        demo = s.execute(select(Tenant.id).where(Tenant.slug == DEMO_SLUG)).scalar_one_or_none()
    return {"did": did, "queued": queue_daily(tenant_ids=[demo]) if demo else 0}


@jobs.job("maintenance.cleanup", label="Clean-up", max_attempts=3)
def _cleanup(run: jobs.Run) -> dict[str, Any]:
    """Remove what is only useful for a while: ended sessions, old sign-in counts, answered keys,
    finished jobs. Business records and the audit log are never touched."""
    old = utcnow() - timedelta(days=KEEP_DAYS)
    ops.check_backups()
    gone = {"limits": clear_old()}
    gone["sessions"] = int(run.session.execute(delete(SignIn).where(SignIn.expires_at < old)).rowcount or 0)
    gone["jobs"] = int(
        run.session.execute(
            delete(Job).where(Job.finished_at < old, Job.status.in_(("done", "cancelled")), Job.id != run.id)
        ).rowcount
        or 0
    )
    gone["keys"] = 0
    stale = utcnow() - timedelta(days=idempotency.KEEP_DAYS)
    for tid in run.session.execute(select(Tenant.id)).scalars():
        with tenant_session(tid) as s:
            q = delete(IdempotencyKey).where(IdempotencyKey.created_at < stale)
            gone["keys"] += int(s.execute(q).rowcount or 0)
    return gone


# ------------------------------------------------------------------ the daily round


def queue_daily(day: date | None = None, tenant_ids: list[uuid.UUID] | None = None) -> int:
    """Ask for today's work: the demo refresh, a clean-up, and each company's scheduled agents.
    Calling it again on the same day adds nothing. Returns how many jobs were new."""
    day = day or datetime.now(UTC).date()
    new = 0
    with jobs.worker_session() as s:
        if tenant_ids is None:
            for kind in ("maintenance.cleanup", *(("demo.refresh",) if get_settings().demo_mode else ())):
                new += jobs.enqueue(s, kind, dedupe_key=f"{kind}:{day}") is not None
        q = select(Tenant.id)
        if tenant_ids is not None:
            q = q.where(Tenant.id.in_(tenant_ids))
        elif get_settings().demo_mode:
            q = q.where(Tenant.slug != DEMO_SLUG)  # its refresh queues these when it is done
        tenants = list(s.execute(q).scalars())
    for tid in tenants:
        with tenant_session(tid) as s:
            agents = load_config(s, tid).agents
            for name in scheduled_agents():
                if name in agents and agents[name].enabled:
                    key = f"agent:{tid}:{name}:{day}"
                    new += jobs.enqueue(s, "agents.run", {"agent": name}, tenant_id=tid, dedupe_key=key) is not None
    return new


def queue_reset_email(user_id: uuid.UUID) -> uuid.UUID | None:
    with jobs.worker_session() as s:
        return jobs.enqueue(s, "auth.reset_email", {"user_id": str(user_id), "asked_at": utcnow().isoformat()})


# ------------------------------------------------------------------ the worker


class Worker:
    """One process that does jobs until it is asked to stop. It finishes the job in hand first."""

    def __init__(self, idle_s: float = 2.0) -> None:
        self.idle_s = idle_s
        self.stop = threading.Event()
        self._beat = 0.0
        self._round: date | None = None

    def tick(self) -> bool:
        """Do one job if there is one. Returns whether there was."""
        now = datetime.now(UTC)
        if time.monotonic() - self._beat > 60 or not self._beat:
            ops.beat()
            self._beat = time.monotonic()
        if self._round != now.date() and now.time() >= DAILY_AT:
            queue_daily(now.date())  # safe with several workers: the jobs have one key a day
            self._round = now.date()
        c = jobs.claim()
        if c is None:
            return False
        jobs.perform(c)
        return True

    def run(self) -> None:
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: self.stop.set())
        pause = self.idle_s
        while not self.stop.is_set():
            try:
                busy = self.tick()
                pause = self.idle_s
            except Exception as exc:  # the database is away: keep trying, more and more slowly
                log.exception("the worker could not look for jobs")
                ops.record_error(exc, where="worker")
                busy, pause = False, min(pause * 2, 60)
            if not busy:
                self.stop.wait(pause)
        with global_session() as s:  # let others know at once that nobody is working
            s.execute(text("DELETE FROM system_events WHERE kind = 'worker'"))


__all__ = ["Worker", "queue_daily", "queue_reset_email"]
