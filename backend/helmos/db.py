"""Database engine and tenant-scoped sessions.

Every tenant table is protected by Postgres Row-Level Security. A session becomes
tenant-scoped by setting ``app.tenant_id`` for the current transaction; without it
RLS policies return no rows, so a missing scope fails closed.

Where the login role bypasses RLS (a hosted database's owner role often does), set
``HELMOS_DB_APP_ROLE``: every session transaction, tenant-scoped or not, then runs
``SET LOCAL ROLE`` to that role, which has no BYPASSRLS, so the policies apply again and a
missing scope still fails closed. Sign-in and creating a company only touch the global
tables (no RLS) before they scope, so they work the same. Migrations and the bootstrap use
their own connections and keep the login role.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from .config import ROLE_NAME, get_settings


@lru_cache
def get_engine(url: str | None = None) -> Engine:
    s = get_settings()
    return create_engine(
        url or s.database_url,
        pool_pre_ping=True,
        pool_size=s.db_pool_size,
        max_overflow=s.db_max_overflow,
        pool_recycle=s.db_pool_recycle_s,
        # No server-side prepared statements: they break behind a transaction pooler.
        connect_args={"prepare_threshold": None},
        future=True,
    )


def session_factory(engine: Engine | None = None) -> sessionmaker[Session]:
    return sessionmaker(bind=engine or get_engine(), expire_on_commit=False, future=True)


def app_role() -> str | None:
    role = get_settings().db_app_role
    if role is not None and not ROLE_NAME.match(role):  # checked in settings too; never interpolate otherwise
        raise RuntimeError("invalid HELMOS_DB_APP_ROLE")
    return role


def scope_statements(tenant_id: Any | None) -> list[tuple[Any, dict[str, str]]]:
    """What one transaction runs: switch to the app role (when set), then scope to a tenant."""
    out: list[tuple[Any, dict[str, str]]] = []
    role = app_role()
    if role:
        out.append((text(f'SET LOCAL ROLE "{role}"'), {}))
    if tenant_id is not None:
        out.append((text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)}))
    return out


def _apply_scope(session: Session) -> None:
    for stmt, params in scope_statements(session.info.get("tenant_id")):
        session.execute(stmt, params)


@event.listens_for(Session, "after_begin")
def _scope_on_begin(session: Session, transaction, connection) -> None:  # type: ignore[no-untyped-def]
    for stmt, params in scope_statements(session.info.get("tenant_id")):
        connection.execute(stmt, params)


@contextmanager
def tenant_session(tenant_id: uuid.UUID, engine: Engine | None = None) -> Iterator[Session]:
    """A session whose every transaction is scoped to one tenant. Commits on success."""
    session = session_factory(engine)()
    session.info["tenant_id"] = tenant_id
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()


@contextmanager
def global_session(engine: Engine | None = None) -> Iterator[Session]:
    """A session with no tenant scope: can only see global tables (tenants, users, memberships)."""
    session = session_factory(engine)()
    try:
        yield session
        session.commit()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()


__all__ = [
    "_apply_scope",
    "app_role",
    "get_engine",
    "global_session",
    "scope_statements",
    "session_factory",
    "tenant_session",
]
