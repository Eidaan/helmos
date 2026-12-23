"""Hosted deployment: settings from the platform's variables, the app role, and the bootstrap.

The end-to-end check (a fresh database, a login role with BYPASSRLS as on Neon, bootstrap
through ``api/index.py``) needs a Postgres superuser to create the database and roles, so it
runs only when ``HELMOS_TEST_SUPERUSER_URL`` is set (for example
``postgresql+psycopg://postgres:postgres@localhost:5432/postgres``).
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from helmos import db
from helmos.config import DEFAULT_SECRET, Settings, get_settings

REPO = Path(__file__).resolve().parents[2]
PLATFORM_VARS = (
    "HELMOS_DATABASE_URL",
    "DATABASE_URL_UNPOOLED",
    "POSTGRES_URL_NON_POOLING",
    "DATABASE_URL",
    "POSTGRES_URL",
    "HELMOS_PUBLIC_URL",
    "VERCEL_PROJECT_PRODUCTION_URL",
    "VERCEL",
    "VERCEL_ENV",
    "VERCEL_TARGET_ENV",
    "HELMOS_PREVIEW_DATABASE_URL",
    "CRON_SECRET",
    "HELMOS_CRON_SECRET",
    "HELMOS_DB_APP_ROLE",
)


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for k in PLATFORM_VARS:
        monkeypatch.delenv(k, raising=False)
    return monkeypatch


def test_database_url_falls_back_to_the_platform_variables(clean_env):
    clean_env.setenv("DATABASE_URL", "postgresql://pooled:pw@ep-x-pooler.neon.example/db?sslmode=require")
    clean_env.setenv("POSTGRES_URL", "postgres://other:pw@elsewhere.example/db")
    assert Settings().database_url == "postgresql+psycopg://pooled:pw@ep-x-pooler.neon.example/db?sslmode=require"
    clean_env.setenv("DATABASE_URL_UNPOOLED", "postgres://direct:pw@ep-x.neon.example/db?sslmode=require")
    assert Settings().database_url == "postgresql+psycopg://direct:pw@ep-x.neon.example/db?sslmode=require"
    clean_env.setenv("HELMOS_DATABASE_URL", "postgresql+psycopg://mine:pw@localhost/helmos")
    assert Settings().database_url == "postgresql+psycopg://mine:pw@localhost/helmos"


def test_a_preview_build_never_gets_the_live_database(clean_env):
    live = "postgresql+psycopg://live:pw@live.example/db"
    for name in ("HELMOS_DATABASE_URL", "DATABASE_URL", "DATABASE_URL_UNPOOLED", "POSTGRES_URL"):
        clean_env.setenv(name, live)
    clean_env.setenv("VERCEL", "1")
    clean_env.setenv("VERCEL_ENV", "production")
    assert Settings().database_url == live and not Settings().preview_without_database
    for env in ("preview", "development"):
        clean_env.setenv("VERCEL_ENV", env)
        assert "live" not in Settings().database_url and Settings().preview_without_database
    clean_env.setenv("VERCEL_ENV", "preview")
    # A database made for previews is used, and only that one.
    clean_env.setenv("HELMOS_PREVIEW_DATABASE_URL", "postgres://p:pw@preview.example/db")
    assert Settings().database_url == "postgresql+psycopg://p:pw@preview.example/db"
    clean_env.delenv("HELMOS_PREVIEW_DATABASE_URL")
    # A custom environment such as staging is not the live site either.
    clean_env.setenv("VERCEL_ENV", "production")
    clean_env.setenv("VERCEL_TARGET_ENV", "staging")
    assert Settings().preview_without_database


BARE_PREVIEW = textwrap.dedent(
    """
    import runpy
    from fastapi.testclient import TestClient

    app = runpy.run_path("api/index.py")["app"]
    from helmos import bootstrap

    c = TestClient(app)
    assert c.get("/api/health").status_code == 200
    for method, path in (("GET", "/api/auth/providers"), ("POST", "/api/auth/demo"), ("GET", "/api/cron/agents")):
        r = c.request(method, path)
        assert r.status_code == 503 and r.json()["error"] == "preview", (path, r.text)
    for step in (bootstrap.migrate, bootstrap.run):
        try:
            step()
        except Exception as exc:
            print(type(exc).__name__)
        else:
            raise SystemExit(f"{step.__name__} ran on a preview")
    """
)


def test_a_preview_build_touches_no_database():
    """The live site's variables, bootstrap and demo mode on, as a branch build gets them."""
    with db.get_engine().connect() as conn:
        before = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        companies = conn.execute(text("SELECT count(*) FROM tenants")).scalar_one()
    env = {k: v for k, v in os.environ.items() if not k.startswith("HELMOS_")} | {
        "VERCEL": "1",
        "VERCEL_ENV": "preview",
        "DATABASE_URL_UNPOOLED": os.environ.get("HELMOS_TEST_DATABASE_URL", ""),
        "HELMOS_ENV": "prod",
        "HELMOS_AUTO_BOOTSTRAP": "true",
        "HELMOS_DEMO_MODE": "true",
        "PYTHONPATH": "",
    }
    out = subprocess.run(  # noqa: S603  (our own script)
        [sys.executable, "-c", BARE_PREVIEW], cwd=REPO, env=env, capture_output=True, text=True, timeout=120
    )
    assert out.returncode == 0, out.stdout + out.stderr
    with db.get_engine().connect() as conn:
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == before
        assert conn.execute(text("SELECT count(*) FROM tenants")).scalar_one() == companies


def test_public_url_cron_secret_and_role_name(clean_env):
    assert Settings().public_url == "http://localhost:3000"
    clean_env.setenv("VERCEL_PROJECT_PRODUCTION_URL", "helmos-demo.vercel.app")
    clean_env.setenv("CRON_SECRET", "from-vercel")
    s = Settings()
    assert s.public_url == "https://helmos-demo.vercel.app" and s.cron_secret == "from-vercel"
    clean_env.setenv("HELMOS_PUBLIC_URL", "https://erp.example/")
    assert Settings().public_url == "https://erp.example"
    clean_env.setenv("HELMOS_DB_APP_ROLE", "app; drop table users")
    with pytest.raises(ValueError):
        Settings()


def test_production_needs_a_real_secret(clean_env):
    Settings(env="dev", secret_key=DEFAULT_SECRET).assert_safe_for_production()
    with pytest.raises(RuntimeError):
        Settings(env="prod", secret_key=DEFAULT_SECRET).assert_safe_for_production()
    clean_env.setenv("VERCEL", "1")  # a Vercel deployment counts, whatever HELMOS_ENV says
    with pytest.raises(RuntimeError):
        Settings(env="dev", secret_key=DEFAULT_SECRET).assert_safe_for_production()
    Settings(
        env="prod", secret_key="a-real-secret-0123456789abcdef-0123456789", public_url="https://erp.example"
    ).assert_safe_for_production()
    # With auto-bootstrap the key comes from the database before any request is served.
    Settings(
        env="prod", secret_key=DEFAULT_SECRET, auto_bootstrap=True, public_url="https://erp.example"
    ).assert_safe_for_production()


def test_unset_secret_is_made_once_and_kept_in_the_database(clean_env):
    from helmos import bootstrap

    s = get_settings()
    before = s.secret_key
    try:
        with db.get_engine().connect() as conn:
            conn.execute(text(f"DROP TABLE IF EXISTS {bootstrap.INSTANCE_TABLE}"))
            s.secret_key = DEFAULT_SECRET
            assert bootstrap.load_instance_secret(conn, None)
            first = s.secret_key
            assert first != DEFAULT_SECRET and len(first) == 64
            s.secret_key = DEFAULT_SECRET  # another process starting
            assert bootstrap.load_instance_secret(conn, None)
            assert s.secret_key == first
            assert not bootstrap.load_instance_secret(conn, None)  # a real key is left alone
            conn.execute(text(f"DROP TABLE {bootstrap.INSTANCE_TABLE}"))
            conn.commit()
    finally:
        s.secret_key = before


def test_every_transaction_switches_to_the_app_role_when_set(clean_env):
    get_settings.cache_clear()
    try:
        assert [str(s) for s, _ in db.scope_statements(None)] == []
        assert "set_config" in str(db.scope_statements(uuid.uuid4())[0][0])
        clean_env.setenv("HELMOS_DB_APP_ROLE", "helmos_app")
        get_settings.cache_clear()
        stmts = [str(s) for s, _ in db.scope_statements(uuid.uuid4())]
        assert stmts[0] == 'SET LOCAL ROLE "helmos_app"' and "set_config" in stmts[1]
        assert [str(s) for s, _ in db.scope_statements(None)] == ['SET LOCAL ROLE "helmos_app"']
    finally:
        get_settings.cache_clear()


def test_api_index_exposes_the_app():
    out = subprocess.run(
        [sys.executable, "-c", "import runpy; m = runpy.run_path('api/index.py'); print(type(m['app']).__name__)"],
        cwd=REPO,
        env={**os.environ, "PYTHONPATH": ""},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip().endswith("FastAPI")


E2E = textwrap.dedent(
    """
    import runpy, uuid
    from fastapi.testclient import TestClient
    from sqlalchemy import text

    app = runpy.run_path("api/index.py")["app"]
    from helmos import provisioning
    from helmos.db import get_engine, global_session, session_factory

    c = TestClient(app)
    assert c.get("/api/auth/providers").json()["demo"] is True
    r = c.post("/api/auth/demo")
    assert r.status_code == 200, r.text
    h = {"Authorization": "Bearer " + r.json()["token"]}
    mine = c.get("/api/customers", headers=h).json()
    assert len(mine) >= 7, mine
    # A second company with a customer of its own.
    with global_session() as s:
        p = provisioning.create_company(s, name="Other Co", slug="other-co", pack="trading",
            admin_email="eidaan@other.example", admin_name="Eidaan", admin_password="another-long-password")
        from helmos.kernel import commands
        from helmos.kernel.context import SYSTEM, Ctx
        from helmos.kernel.settings import load_config
        ctx = Ctx(s, p.tenant_id, SYSTEM, load_config(s, p.tenant_id))
        out = commands.execute(ctx, "o2c.create_customer", {"name": "Hidden Customer Pvt Ltd", "state_code": "27"})
        assert out.status == "done", out
        other = p.tenant_id
    names = [x["name"] for x in c.get("/api/customers", headers=h).json()]
    assert "Hidden Customer Pvt Ltd" not in names and len(names) == len(mine)
    # Row-level security itself, not the queries, hides it: as the app role, scoped to the demo,
    # even a query that names the other company sees nothing; the owner role sees everything.
    s = session_factory()()
    s.info["tenant_id"] = uuid.UUID(c.get("/api/auth/me", headers=h).json()["company"]["id"])
    assert s.execute(text("SELECT current_user")).scalar_one() == "helmos_app"
    assert s.execute(text("SELECT count(*) FROM customers WHERE tenant_id = :t"), {"t": other}).scalar_one() == 0
    s.close()
    with get_engine().connect() as raw:
        assert raw.execute(text("SELECT current_user")).scalar_one() == "neon_owner_sim"
        assert raw.execute(text("SELECT count(*) FROM customers WHERE tenant_id = :t"), {"t": other}).scalar_one() == 1
    # Append-only stays append-only for the app role.
    s = session_factory()()
    s.info["tenant_id"] = other
    try:
        s.execute(text("DELETE FROM audit_events"))
        raise SystemExit("audit_events allowed a delete")
    except Exception as exc:
        assert "append-only" in str(exc), exc
    s.rollback(); s.close()
    print("E2E OK")
    """
)

COLD_START = textwrap.dedent(
    """
    import runpy
    from fastapi.testclient import TestClient

    app = runpy.run_path("api/index.py")["app"]
    assert TestClient(app).get("/api/health").status_code == 200
    """
)


@pytest.mark.skipif(not os.environ.get("HELMOS_TEST_SUPERUSER_URL"), reason="needs a Postgres superuser")
def test_neon_like_database_end_to_end():
    su = create_engine(os.environ["HELMOS_TEST_SUPERUSER_URL"], isolation_level="AUTOCOMMIT")
    dbname = f"helmos_e2e_{uuid.uuid4().hex[:8]}"
    url = su.url.set(username="neon_owner_sim", password="neon-owner-pw", database=dbname)
    with su.connect() as c:
        c.execute(text("DROP ROLE IF EXISTS helmos_app"))
        c.execute(text("DROP ROLE IF EXISTS neon_owner_sim"))
        # Like Neon's owner: can log in, create roles and bypasses row-level security; not a superuser.
        c.execute(text("CREATE ROLE neon_owner_sim LOGIN PASSWORD 'neon-owner-pw' CREATEROLE BYPASSRLS"))
        c.execute(text(f'CREATE DATABASE "{dbname}" OWNER neon_owner_sim'))
    with create_engine(su.url.set(database=dbname), isolation_level="AUTOCOMMIT").connect() as c:
        c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))  # Neon lets its owner do this
        c.execute(text("ALTER SCHEMA public OWNER TO neon_owner_sim"))
    try:
        env = {
            k: v for k, v in os.environ.items() if not k.startswith("HELMOS_") and k not in ("DATABASE_URL", "VERCEL")
        }
        env |= {
            "DATABASE_URL_UNPOOLED": url.render_as_string(hide_password=False).replace(
                "postgresql+psycopg://", "postgres://"
            ),
            "HELMOS_SECRET_KEY": "e2e-secret-key-0123456789abcdef-xyz",
            "HELMOS_AUTO_BOOTSTRAP": "true",
            "HELMOS_DEMO_MODE": "true",
            "HELMOS_DB_APP_ROLE": "helmos_app",
            "PYTHONPATH": "",
        }
        # Two cold starts at once: one migrates and seeds, the other waits on the lock and finds it done.
        both = [
            subprocess.Popen(  # noqa: S603  (our own script)
                [sys.executable, "-c", COLD_START], cwd=REPO, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE
            )
            for _ in range(2)
        ]
        with ThreadPoolExecutor(2) as pool:  # read both at once, or a full pipe stops one of them
            logs = list(pool.map(lambda p: p.communicate(timeout=600), both))
        assert all(p.returncode == 0 for p in both), logs
        said = " ".join(err.decode() for _, err in logs)
        assert said.count("seeded the demo company") == 1 and "demo company already there" in said
        out = subprocess.run(  # noqa: S603  (our own script)
            [sys.executable, "-c", E2E], cwd=REPO, env=env, capture_output=True, text=True, timeout=600
        )
        assert out.returncode == 0, out.stdout[-3000:] + out.stderr[-6000:]
        assert "E2E OK" in out.stdout
    finally:
        with su.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)'))
            c.execute(text("DROP ROLE IF EXISTS helmos_app"))
            c.execute(text("DROP ROLE IF EXISTS neon_owner_sim"))
        su.dispose()


def test_demo_is_redone_once_a_day():
    from datetime import UTC, date, datetime

    from helmos.bootstrap import demo_is_stale

    seeded = datetime(2026, 12, 17, 23, 50, tzinfo=UTC)
    assert not demo_is_stale(seeded, date(2026, 12, 17))
    assert demo_is_stale(seeded, date(2026, 12, 18))


def test_purge_removes_a_company_and_its_posted_books(make_company):  # type: ignore[no-untyped-def]
    from datetime import date
    from decimal import Decimal

    from helmos import provisioning
    from helmos.kernel.models import Tenant
    from helmos.modules.ledger import service as gl

    c = make_company()
    gl.post(
        c.ctx("admin"),
        on=date(2026, 11, 1),
        memo="Capital introduced by Eidaan",
        lines=[gl.Line("1200", debit=Decimal("1000")), gl.Line("3000", credit=Decimal("1000"))],
        source_type="manual",
    )
    c.session.commit()

    def entries() -> int:
        with db.global_session() as s:
            provisioning.scope(s, c.tenant_id)  # the rows are only visible inside the company
            return s.execute(text("SELECT count(*) FROM journal_entries")).scalar_one()

    assert entries() == 1
    with db.global_session() as s:
        provisioning.purge_tenant(s, c.tenant_id)
    assert entries() == 0
    with db.global_session() as s:
        assert s.get(Tenant, c.tenant_id) is None


def test_demo_revision_fingerprints_the_seed():
    from helmos.bootstrap import demo_revision

    rev = demo_revision()
    assert len(rev) == 16 and rev == demo_revision()
