"""Encrypt what is still plain, and move old values to the newest key. Safe to run any time."""

from __future__ import annotations

import uuid

from sqlalchemy import Connection, text

from . import crypto
from .base import Base


def sealed_columns() -> list[tuple[str, str]]:
    """Every encrypted column of every company table."""
    return [
        (t.name, c.name) for t in Base.metadata.sorted_tables for c in t.columns if isinstance(c.type, crypto.Sealed)
    ]


def unreadable(conn: Connection, tid: uuid.UUID) -> int:
    """How many of a company's encrypted values no key of this installation opens. Never shows them."""
    bad = 0
    conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tid)})
    for table, column in sealed_columns():
        q = text(f"SELECT {column} FROM {table} WHERE {column} IS NOT NULL")  # noqa: S608  (our own names)
        for (value,) in conn.execute(q).all():
            try:
                crypto.unseal(value)
            except crypto.SealError:
                bad += 1
    return bad


def run(conn: Connection) -> int:
    """Returns how many values were written again. Works company by company, because row-level
    security hides rows from a session with no company, even from the tables' owner."""
    done = 0
    tenants: list[uuid.UUID] = list(conn.execute(text("SELECT id FROM tenants")).scalars())
    current = f"{crypto.PREFIX}{crypto.keyring()[0].id}:%"
    for tid in tenants:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tid)})
        for table, column in sealed_columns():
            q = text(  # names come from our own table definitions
                f"SELECT id, {column} FROM {table} WHERE {column} IS NOT NULL AND {column} NOT LIKE :now FOR UPDATE"  # noqa: S608
            )
            for rid, value in conn.execute(q, {"now": current}).all():
                conn.execute(
                    text(f"UPDATE {table} SET {column} = :v WHERE id = :id"),  # noqa: S608
                    {"v": crypto.seal(crypto.unseal(value)), "id": rid},
                )
                done += 1
        conn.commit()
    return done
