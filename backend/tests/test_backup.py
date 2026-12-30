"""Backups: what goes in comes out, anything changed or cut short is refused, and a restored copy is
the same company with the same books. The scripts around this run for real in CI (hosting job)."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from helmos import backup, bootstrap, ops
from helmos.config import get_settings
from helmos.db import get_engine, global_session

HttpxClient = httpx.Client
KEY = "a-backup-key-for-tests-only-0123456789"
DUMP = b"PGDMP" + os.urandom(backup.CHUNK * 2 + 77)


def _sealed(dump: bytes = DUMP, key: str = KEY) -> bytes:
    out = io.BytesIO()
    head = {"made_at": "now", "keys": {"HELMOS_SECRET_KEY": "the-secret", "OTHER": "x"}}
    backup.seal(io.BytesIO(dump), out, key, head, lambda: {"fingerprint": "abc"})
    return out.getvalue()


def test_a_backup_opens_to_the_same_dump_and_shows_no_keys():
    blob = _sealed()
    assert b"the-secret" not in blob and DUMP[:64] not in blob
    out = io.BytesIO()
    info = backup.unseal(io.BytesIO(blob), KEY, out)
    assert out.getvalue() == DUMP
    assert info["fingerprint"] == "abc" and info["dump_bytes"] == len(DUMP) and "keys" not in info
    assert backup.keys_in(io.BytesIO(blob), KEY) == {"HELMOS_SECRET_KEY": "the-secret"}
    assert _sealed() != blob  # a new salt every time


def test_a_damaged_cut_or_foreign_backup_is_refused():
    blob = _sealed()
    flipped = bytearray(blob)
    flipped[len(blob) // 2] ^= 1
    frame = 4 + backup.CHUNK + 16
    start = 24 + 4 + int.from_bytes(blob[24:28])  # after the salt and the header
    end_of_dump_frames = start + 2 * frame
    cases = {
        "changed": bytes(flipped),
        "cut inside a frame": blob[:-5],
        "cut between frames": blob[:end_of_dump_frames],
        "one piece missing": blob[: start + frame] + blob[end_of_dump_frames:],
        "not a backup": b"hello" * 100,
    }
    for why, bad in cases.items():
        with pytest.raises(backup.BackupError):
            backup.unseal(io.BytesIO(bad), KEY)
            pytest.fail(why)
    with pytest.raises(backup.BackupError, match="wrong HELMOS_BACKUP_KEY"):
        backup.unseal(io.BytesIO(blob), KEY + "x")
    with pytest.raises(backup.BackupError, match="too short"):
        _sealed(key="short")


def test_a_failed_dump_never_becomes_a_backup():
    for nothing in (b"", b"pg_dump: error: connection failed"):
        with pytest.raises(backup.BackupError, match="pg_dump failed"):
            _sealed(nothing)


def test_the_bucket_signature_matches_the_example_amazon_publishes():
    # From "Authenticating Requests: Using the Authorization Header", GET Bucket (List Objects).
    b = backup.Bucket("examplebucket", "us-east-1", "AKIAIOSFODNN7EXAMPLE", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY")
    empty = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    h = b.headers(
        "GET",
        "https://examplebucket.s3.amazonaws.com/?max-keys=2&prefix=J",
        empty,
        now=datetime(2013, 5, 24, tzinfo=UTC),
    )
    assert h["authorization"].endswith("34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7")


def _bucket_that_answers(monkeypatch, answers: list[httpx.Response | Exception]) -> list[str]:
    asked: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        asked.append(request.method)
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    monkeypatch.setattr(httpx, "Client", lambda **kw: HttpxClient(transport=httpx.MockTransport(handle)))
    monkeypatch.setattr(httpx, "get", lambda url, headers, timeout: httpx.Client().get(url, headers=headers))
    monkeypatch.setattr(
        httpx, "stream", lambda method, url, headers, timeout: httpx.Client().stream(method, url, headers=headers)
    )
    monkeypatch.setattr(backup, "_pause", lambda s: None)
    return asked


def test_a_busy_bucket_is_asked_again_and_a_no_is_not(monkeypatch):
    b = backup.Bucket("b", "ap-south-1", "key", "secret")
    page = "<ListBucketResult><Contents><Key>helmos/20261230T0-daily.hbk</Key></Contents></ListBucketResult>"
    busy = [httpx.Response(500), httpx.ConnectError("no answer"), httpx.Response(503)]
    assert len(_bucket_that_answers(monkeypatch, [*busy, httpx.Response(200, text=page)])) == 0
    assert b.names() == ["20261230T0-daily.hbk"]

    out = io.BytesIO()
    _bucket_that_answers(monkeypatch, [httpx.Response(503), httpx.Response(200, content=b"abc")])
    b.get("x.hbk", out)
    assert out.getvalue() == b"abc"

    asked = _bucket_that_answers(monkeypatch, [httpx.Response(403, text="<Error><Code>AccessDenied</Code></Error>")])
    with pytest.raises(backup.BackupError, match="403 AccessDenied"):
        b.names()
    assert len(asked) == 1
    asked = _bucket_that_answers(monkeypatch, [httpx.Response(500)] * backup.TRIES)
    with pytest.raises(backup.BackupError, match="500"):
        b.names()
    assert len(asked) == backup.TRIES


def _psql_url(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://")


@pytest.mark.skipif(not os.environ.get("HELMOS_TEST_SUPERUSER_URL"), reason="needs a Postgres superuser")
def test_a_restored_copy_has_the_same_books():
    """Dump, encrypt, decrypt and restore into another database with the real tools, then compare."""
    su = make_url(os.environ["HELMOS_TEST_SUPERUSER_URL"])
    mine = make_url(get_settings().database_url)
    src, copy = f"{mine.database}_live", f"{mine.database}_restored"
    admin = create_engine(su, isolation_level="AUTOCOMMIT")
    pg = lambda db: _psql_url(su.set(database=db).render_as_string(hide_password=False))  # noqa: E731
    env = os.environ | {"HELMOS_BACKUP_KEY": KEY, "HELMOS_SECRET_KEY": get_settings().secret_key}
    env["HELMOS_DATABASE_URL"] = mine.set(database=src).render_as_string(hide_password=False)

    def run(args: list[str], data: bytes = b"", ok: bool = True, **more: str) -> bytes:
        p = subprocess.run(args, input=data, capture_output=True, env=env | more)
        assert (p.returncode == 0) is ok, p.stderr.decode()[-2000:] + p.stdout.decode()[-500:]
        return p.stdout

    helmos = [sys.executable, "-m", "helmos.cli.main"]
    there = {"HELMOS_DATABASE_URL": mine.set(database=copy).render_as_string(hide_password=False)}

    def drop() -> None:
        with admin.connect() as c:
            for db in (src, copy):
                c.execute(text(f'DROP DATABASE IF EXISTS "{db}" WITH (FORCE)'))

    drop()
    with admin.connect() as c:
        for db in (src, copy):
            c.execute(text(f'CREATE DATABASE "{db}" OWNER "{mine.username}"'))
    with create_engine(su.set(database=src), isolation_level="AUTOCOMMIT").connect() as c:
        c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        c.execute(text(f'ALTER SCHEMA public OWNER TO "{mine.username}"'))
    try:
        run([*helmos, "migrate"])
        run([*helmos, "seed-demo"])
        before = run([*helmos, "backup", "fingerprint"]).decode().strip()
        dump = run(["pg_dump", "-Fc", "-d", pg(src)])
        blob = run([*helmos, "backup", "seal", "--before", before], dump)
        info = run([*helmos, "backup", "verify"], blob).decode()
        assert json.loads(info)["fingerprint"] == before
        opened = run([*helmos, "backup", "open"], blob)
        run(["pg_restore", "--exit-on-error", "-d", pg(copy)], opened)
        assert b"same as the backup" in run([*helmos, "check", "--backup", info], **there)
        # A copy that lost one line is noticed, though its books still add up.
        with create_engine(su.set(database=copy), isolation_level="AUTOCOMMIT").connect() as c:
            c.execute(text("SET session_replication_role = replica"))
            c.execute(text("DELETE FROM customers WHERE ctid = (SELECT ctid FROM customers LIMIT 1)"))
        run([*helmos, "check", "--backup", info], ok=False, **there)
        # Without the server's own keys the copy opens, but its bank numbers don't.
        lost = run([*helmos, "check"], ok=False, HELMOS_SECRET_KEY="another-secret-0123456789abcdefghij", **there)
        assert b"cannot be opened" in lost
    finally:
        drop()


def test_a_database_from_a_later_version_is_left_alone():
    with get_engine().begin() as c:
        was = c.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        c.execute(text("UPDATE alembic_version SET version_num = '9999'"))
    try:
        bootstrap.migrate()
        assert ops.ready()[0]
        with get_engine().connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "9999"
    finally:
        with get_engine().begin() as c:
            c.execute(text("UPDATE alembic_version SET version_num = :v"), {"v": was})


def test_a_missing_backup_is_noticed():
    with global_session() as s:
        s.execute(text("DELETE FROM system_events WHERE kind = 'backup'"))
    assert ops.check_backups()  # a server that never made one, such as Vercel, says nothing
    ops.record("backup", "Backup made", level="info", key="backup:info")
    assert ops.check_backups()
    with global_session() as s:
        s.execute(
            text("UPDATE system_events SET last_at = :t WHERE kind = 'backup'"),
            {"t": datetime.now(UTC) - timedelta(hours=31)},
        )
    assert not ops.check_backups()
    assert any("No backup has been made" in e.title for e in ops.events())
