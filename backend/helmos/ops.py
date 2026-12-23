"""What whoever runs the server needs to know: errors, failed jobs, backups, updates.

Events are kept in one table, counted instead of repeated, with no personal details. The ones
that matter are sent out, at most once every few hours each, to the address or webhook set in
``HELMOS_ALERT_EMAIL`` and ``HELMOS_ALERT_WEBHOOK_URL``. ``helmos status`` prints the rest.
"""

from __future__ import annotations

import hashlib
import logging
import traceback
from datetime import timedelta
from typing import Any, Literal

import httpx
from alembic.script import ScriptDirectory
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from . import __version__, mailer
from .config import get_settings
from .db import get_engine, global_session
from .kernel.base import utcnow
from .kernel.models import SystemEvent

log = logging.getLogger("helmos.ops")
Level = Literal["info", "warning", "error"]
ALERT_AGAIN = timedelta(hours=6)
WORKER_STALE_S = 180


def record(
    kind: str,
    title: str,
    *,
    level: Level = "error",
    detail: dict[str, Any] | None = None,
    key: str = "",
    alert: bool = True,
) -> None:
    """Note something about this installation, and tell someone when it is a problem. Never raises:
    it is called while something else is already going wrong."""
    now = utcnow()
    fp = hashlib.sha256(f"{kind}:{key or title}".encode()).hexdigest()[:32]
    try:
        with global_session() as s:
            row = {"level": level, "title": title[:300], "detail": detail or {}, "last_at": now}
            ins = insert(SystemEvent).values(kind=kind, fingerprint=fp, first_at=now, count=1, **row)
            prev = s.execute(
                ins.on_conflict_do_update(
                    index_elements=["kind", "fingerprint"], set_={**row, "count": SystemEvent.count + 1}
                ).returning(SystemEvent.id, SystemEvent.alerted_at)
            ).one()
            due = level != "info" and alert and (prev.alerted_at is None or now - prev.alerted_at > ALERT_AGAIN)
            if due:
                s.execute(text("UPDATE system_events SET alerted_at = :n WHERE id = :i"), {"n": now, "i": prev.id})
    except Exception:
        log.exception("could not record an event: %s", title)
        due = level != "info" and alert  # the database may be the problem, so still tell someone
    if due:
        send_alert(title, detail or {})


def alerts_on() -> bool:
    s = get_settings()
    return bool(s.alert_webhook_url or (s.alert_email and mailer.configured()))


def send_alert(title: str, detail: dict[str, Any]) -> bool:
    s = get_settings()
    where = (s.public_url or "").removeprefix("https://").removeprefix("http://")
    lines = [f"Helmos on {where}: {title}", *(f"{k.replace('_', ' ')}: {v}" for k, v in detail.items())]
    body = "\n".join(lines)[:3000]
    sent = False
    if s.alert_webhook_url:
        try:
            # {"text": ...} is what Slack, Mattermost and Google Chat read.
            httpx.post(s.alert_webhook_url, json={"text": body}, timeout=10.0).raise_for_status()
            sent = True
        except httpx.HTTPError as exc:
            log.warning("could not send an alert to the webhook: %s", type(exc).__name__)
    if s.alert_email and mailer.configured():
        sent = mailer.send(s.alert_email, f"Helmos alert: {title}"[:200], body + "\n") or sent
    return sent


def record_error(exc: BaseException, *, where: str, request_id: str | None = None) -> None:
    """An unexpected error, grouped by its type and the line of Helmos it came from. The message
    itself is left out, because it often repeats what somebody typed."""
    frames = [f for f in traceback.extract_tb(exc.__traceback__) if "/helmos/" in f.filename]
    last = frames[-1] if frames else None
    at = f"{last.filename.rsplit('/helmos/', 1)[-1]}:{last.lineno}" if last else "unknown"
    name = last.name if last else ""
    detail = {"where": where, "at": at, "function": name, "last_request": request_id, "version": __version__}
    record("error", f"{type(exc).__name__} in {at}", detail=detail, key=f"{type(exc).__name__}:{at}")


# ------------------------------------------------------------------ is it well


def beat() -> None:
    record("worker", "The background worker is running", level="info", key="beat")


def worker_seen_s() -> float | None:
    """Seconds since a worker last said it was running, or None when none has lately."""
    with global_session() as s:
        at = s.execute(select(SystemEvent.last_at).where(SystemEvent.kind == "worker")).scalar_one_or_none()
    ago = (utcnow() - at).total_seconds() if at else None
    return ago if ago is not None and ago <= WORKER_STALE_S else None


def schema_state() -> dict[str, Any]:
    from .bootstrap import alembic_config

    scripts = ScriptDirectory.from_config(alembic_config())
    head = scripts.get_current_head()
    with get_engine().connect() as c:
        if not c.execute(text("SELECT to_regclass('alembic_version')")).scalar():
            return {"at": None, "wants": head, "ok": False}
        at = c.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
    return {"at": at, "wants": head, "ok": at == head or is_newer(at)}


def is_newer(at: str | None) -> bool:
    """The database was migrated by a later version. That happens for a moment while an update is
    being rolled out or taken back; migrations only add, so this version still works on it."""
    from .bootstrap import alembic_config

    known = {r.revision for r in ScriptDirectory.from_config(alembic_config()).walk_revisions()}
    return bool(at) and at not in known and at > max(known)


def ready() -> tuple[bool, dict[str, Any]]:
    """Whether this process can serve people now. Says nothing a stranger could use."""
    out: dict[str, Any] = {"version": __version__, "commit": get_settings().commit, "database": False, "schema": False}
    try:
        out["schema"] = schema_state()["ok"]
        out["database"] = True
        out["worker"] = worker_seen_s() is not None
    except Exception as exc:
        log.warning("not ready: %s", type(exc).__name__)
    return bool(out["database"] and out["schema"]), out


BACKUP_LATE = timedelta(hours=30)


def check_backups() -> bool:
    """Say so when this server used to make backups and the last good one is more than a day old.
    A backup that fails tells about itself; this catches one that never started."""
    with global_session() as s:
        q = select(SystemEvent.last_at).where(SystemEvent.kind == "backup", SystemEvent.level == "info")
        at = s.execute(q.order_by(SystemEvent.last_at.desc()).limit(1)).scalar_one_or_none()
    if at is None or utcnow() - at < BACKUP_LATE:
        return True
    record("backup", "No backup has been made since " + f"{at:%d %b %Y %H:%M} UTC", key="late")
    return False


def events(days: int = 7) -> list[SystemEvent]:
    with global_session() as s:
        q = select(SystemEvent).where(SystemEvent.last_at > utcnow() - timedelta(days=days))
        return list(s.execute(q.order_by(SystemEvent.last_at.desc()).limit(100)).scalars())
