"""First-request setup for hosted deployments (``HELMOS_AUTO_BOOTSTRAP=true``).

On the first request in a process, under a Postgres advisory lock so concurrent cold starts
take turns: apply migrations, set up the app role (``HELMOS_DB_APP_ROLE``) and, in demo mode,
seed the demo company once. Every step is idempotent. Requests that arrive while it runs wait
for it; if it fails, the request gets an error and the next request tries again.
"""

from __future__ import annotations

import logging
import secrets
import threading
import time
from datetime import UTC, date, datetime
from pathlib import Path

from alembic import command as alembic_command
from alembic.config import Config
from sqlalchemy import Connection, select, text

from .config import ROLE_NAME, get_settings
from .db import get_engine, global_session

log = logging.getLogger("helmos.bootstrap")
BACKEND = Path(__file__).resolve().parents[1]
LOCK_KEY = 7_311_842_906_131  # pg_advisory_lock key for the bootstrap, any fixed bigint

_lock = threading.Lock()
_done = False


def alembic_config(url: str | None = None) -> Config:
    """Alembic settings with no ini file, so it does not reconfigure the process's logging."""
    cfg = Config()
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", (url or get_settings().database_url).replace("%", "%%"))
    return cfg


def refuse_on_bare_preview() -> None:
    if get_settings().preview_without_database:
        raise RuntimeError(
            "this is a preview build with no database of its own; it never touches the live one "
            "(set HELMOS_PREVIEW_DATABASE_URL to give previews a database)"
        )


def migrate() -> None:
    """Bring the database up to this version. One that a later version already changed is left as it
    is, so going back to the version before still starts: migrations only ever add."""
    from . import ops

    refuse_on_bare_preview()
    at = ops.schema_state()["at"]
    if ops.is_newer(at):
        log.warning("the database is from a later version (%s); leaving it as it is", at)
        return
    alembic_command.upgrade(alembic_config(), "head")


def seal_numbers() -> int:
    """Encrypt bank and personal numbers that are still plain, or sealed with an older key."""
    from . import models_all  # noqa: F401  (every table)
    from .kernel import reseal

    with get_engine().connect() as conn:
        return reseal.run(conn)


def setup_app_role(conn: Connection, role: str) -> list[str]:
    """Create ``role`` (NOLOGIN NOBYPASSRLS) if missing, let the login role switch to it, and
    grant it plain data access to everything in ``public``. Returns what it changed.

    The ledger, stock ledger and audit log stay append-only for the role: that is enforced by
    triggers, which the role cannot drop or disable (it owns no table), and it gets no TRUNCATE,
    which would skip them."""
    if not ROLE_NAME.match(role):
        raise ValueError("invalid role name")
    did: list[str] = []
    q = f'"{role}"'
    exists = conn.execute(text("SELECT rolbypassrls FROM pg_roles WHERE rolname = :r"), {"r": role}).first()
    if exists is None:
        conn.execute(text(f"CREATE ROLE {q} NOLOGIN NOBYPASSRLS NOSUPERUSER NOCREATEDB NOCREATEROLE"))
        did.append(f"created role {role}")
    elif exists[0]:
        raise RuntimeError(f"role {role} has BYPASSRLS, so row-level security would not apply; drop or alter it")
    version = int(conn.execute(text("SHOW server_version_num")).scalar_one())
    me = conn.execute(text("SELECT current_user")).scalar_one()
    superuser = conn.execute(text("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")).scalar_one()
    if not superuser:
        priv = "SET" if version >= 160000 else "MEMBER"
        can = conn.execute(text("SELECT pg_has_role(current_user, :r, :p)"), {"r": role, "p": priv}).scalar_one()
        if not can:
            extra = " WITH SET TRUE, INHERIT FALSE" if version >= 160000 else ""
            conn.execute(text(f'GRANT {q} TO "{me}"{extra}'))
            did.append(f"granted {role} to {me}")
    for stmt in (
        f"GRANT USAGE ON SCHEMA public TO {q}",
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {q}",
        f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {q}",
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {q}",
        f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {q}",
        # Only migrations move the schema version.
        f"REVOKE INSERT, UPDATE, DELETE ON TABLE alembic_version FROM {q}",
        f"REVOKE TRUNCATE, TRIGGER, REFERENCES ON ALL TABLES IN SCHEMA public FROM {q}",
    ):
        conn.execute(text(stmt))
    did.append(f"granted data access in public to {role}")
    return did


INSTANCE_TABLE = "helmos_instance"


def load_instance_secret(conn: Connection, role: str | None) -> bool:
    """Make sure the token signing key is a real secret. When ``HELMOS_SECRET_KEY`` is unset, a
    random key is made once, kept in a small table only the login role can read (the app role
    gets no access to it), and loaded into every process. Returns True if it loaded one."""
    s = get_settings()
    if not s.secret_is_default:
        return False
    conn.execute(text(f"CREATE TABLE IF NOT EXISTS {INSTANCE_TABLE} (key text PRIMARY KEY, value text NOT NULL)"))
    if role and ROLE_NAME.match(role):
        conn.execute(text(f'REVOKE ALL ON TABLE {INSTANCE_TABLE} FROM "{role}"'))
    conn.execute(
        text("INSERT INTO helmos_instance (key, value) VALUES ('secret_key', :v) ON CONFLICT (key) DO NOTHING"),
        {"v": secrets.token_hex(32)},
    )
    s.secret_key = conn.execute(text("SELECT value FROM helmos_instance WHERE key = 'secret_key'")).scalar_one()
    return True


def demo_is_stale(created_at: datetime, today: date) -> bool:
    """The demo's history is dated from the day it was seeded, so it is redone each day:
    otherwise "due today" turns into "late" and the inbox fills with what visitors left."""
    return created_at.astimezone(UTC).date() < today


def demo_revision() -> str:
    """A fingerprint of the demo seed and of the agents that write into it, so a deploy that
    changes the demo data or the agents' wording reseeds it the same day instead of tomorrow."""
    import hashlib

    from . import seed

    h = hashlib.sha256(Path(seed.__file__).read_bytes())
    for f in sorted((Path(seed.__file__).parent / "agents").glob("*.py")):
        h.update(f.read_bytes())
    return h.hexdigest()[:16]


def _demo_revision_seeded(conn: Connection, role: str | None) -> str | None:
    """The fingerprint of the seed the demo was last made from, kept with the instance key
    (owner only: the app role never sees that table)."""
    conn.execute(text(f"CREATE TABLE IF NOT EXISTS {INSTANCE_TABLE} (key text PRIMARY KEY, value text NOT NULL)"))
    if role and ROLE_NAME.match(role):
        conn.execute(text(f'REVOKE ALL ON TABLE {INSTANCE_TABLE} FROM "{role}"'))
    return conn.execute(text("SELECT value FROM helmos_instance WHERE key = 'demo_revision'")).scalar()


def seed_demo_if_missing(today: date | None = None, conn: Connection | None = None) -> str | None:
    """Seed the demo company unless it exists and was seeded today (and, given the owner
    connection, from the current seed); an older one is purged and seeded again. Its users get
    a random password nobody knows: visitors come in through the demo sign-in, never with a
    password."""
    from .kernel.models import Tenant
    from .provisioning import purge_tenant
    from .seed import DEMO_SLUG, seed_demo

    today = today or datetime.now(UTC).date()
    rev = demo_revision() if conn is not None else None
    same_seed = conn is None or _demo_revision_seeded(conn, get_settings().db_app_role) == rev
    if conn is not None:
        conn.commit()
    with global_session() as s:
        row = s.execute(select(Tenant.id, Tenant.created_at).where(Tenant.slug == DEMO_SLUG)).first()
        if row is not None:
            if not demo_is_stale(row.created_at, today) and same_seed:
                return None
            purge_tenant(s, row.id)
        demo = seed_demo(s, today=today, password=secrets.token_urlsafe(24))
    if conn is not None:
        conn.execute(
            text(
                "INSERT INTO helmos_instance (key, value) VALUES ('demo_revision', :v) "
                "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
            ),
            {"v": rev},
        )
        conn.commit()
    return demo.tenant_id


def run() -> list[str]:
    """Do the whole bootstrap once, under the database-wide advisory lock."""
    s = get_settings()
    did: list[str] = []
    started = time.monotonic()
    with get_engine().connect() as conn:
        conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": LOCK_KEY})
        conn.commit()
        try:
            migrate()
            did.append("migrations at head")
            if s.db_app_role:
                did += setup_app_role(conn, s.db_app_role)
                conn.commit()
            if load_instance_secret(conn, s.db_app_role):
                conn.commit()
                did.append("token key loaded from the database")
            if n := seal_numbers():
                did.append(f"encrypted {n} bank and personal numbers")
            if s.demo_mode:
                tid = seed_demo_if_missing(conn=conn)
                did.append(f"seeded the demo company ({tid})" if tid else "demo company already there")
        finally:
            conn.rollback()
            conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK_KEY})
            conn.commit()
    log.warning("bootstrap done in %.1fs: %s", time.monotonic() - started, "; ".join(did))
    return did


def ensure() -> None:
    """Run the bootstrap once per process; concurrent callers wait for the first."""
    global _done
    if _done or not get_settings().auto_bootstrap:
        return
    with _lock:
        if _done:
            return
        run()
        _done = True


def reset_for_tests() -> None:
    global _done
    _done = False
