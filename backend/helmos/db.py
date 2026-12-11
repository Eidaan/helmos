"""Database engine and tenant-scoped sessions.

Every tenant table is protected by Postgres Row-Level Security. A session becomes
tenant-scoped by setting ``app.tenant_id`` for the current transaction; without it
RLS policies return no rows, so a missing scope fails closed.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from .config import get_settings


@lru_cache
def get_engine(url: str | None = None) -> Engine:
    return create_engine(url or get_settings().database_url, pool_pre_ping=True, future=True)


def session_factory(engine: Engine | None = None) -> sessionmaker[Session]:
    return sessionmaker(bind=engine or get_engine(), expire_on_commit=False, future=True)


def _apply_scope(session: Session) -> None:
    tid = session.info.get("tenant_id")
    if tid is not None:
        session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tid)})


@event.listens_for(Session, "after_begin")
def _scope_on_begin(session: Session, transaction, connection) -> None:  # type: ignore[no-untyped-def]
    tid = session.info.get("tenant_id")
    if tid is not None:
        connection.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tid)})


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


__all__ = ["_apply_scope", "get_engine", "global_session", "session_factory", "tenant_session"]
