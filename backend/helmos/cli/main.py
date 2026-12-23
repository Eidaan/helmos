"""Helmos command line: migrate, create companies, seed the demo, run evals and agents."""

from __future__ import annotations

import json
import logging
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import httpx
import typer

from .. import models_all  # noqa: F401
from ..agents import AGENTS, Trigger, run_agent
from ..agents import evals as ev
from ..config import get_settings
from ..db import global_session, session_factory
from ..kernel.context import SYSTEM, Ctx
from ..kernel.settings import load_config
from ..modules import conn, gl, gst, hr, inv, mfg, o2c, org, p2p, proj, setup  # noqa: F401

if TYPE_CHECKING:
    from ..backup import Bucket

app = typer.Typer(help="Helmos: governance-first, agent-native ERP.", no_args_is_help=True)


@app.callback()
def _main(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    logging.basicConfig(
        level=logging.INFO if verbose else logging.WARNING, format="%(levelname)s %(name)s: %(message)s"
    )


@app.command()
def migrate() -> None:
    """Apply database migrations."""
    from .. import bootstrap

    bootstrap.migrate()
    s = get_settings()
    if s.secret_is_default and s.auto_bootstrap:
        return  # the key lives in the database and is loaded at the first start, which also encrypts
    if n := bootstrap.seal_numbers():
        typer.echo(f"encrypted {n} bank and personal numbers")
    typer.echo("database is up to date")


@app.command("create-company")
def create_company(
    slug: str = typer.Option(...),
    admin_email: str = typer.Option(...),
    admin_name: str = typer.Option(...),
    name: str | None = typer.Option(None, help="Legal name; read from --describe when left out."),
    pack: str | None = typer.Option(None, help="Industry pack; read from --describe when left out, else trading."),
    describe: str | None = typer.Option(
        None, "--describe", help="A paragraph about the company. The Setup planner turns it into settings."
    ),
    yes: bool = typer.Option(False, "--yes", "-y", help="Create without showing the plan first."),
    admin_password: str = typer.Option(..., prompt=True, hide_input=True, confirmation_prompt=True),
) -> None:
    """Create a company and its first administrator, optionally set up from a description."""
    from ..modules.setup.describe import plan_setup
    from ..provisioning import create_company as _create

    st = get_settings()
    if st.deployed and st.demo_mode:
        raise typer.BadParameter(
            "this server runs the public demo, which is wiped every day; keep a real company on its own server"
        )
    if st.deployed and not st.https:
        raise typer.BadParameter("a real company needs HTTPS; set HELMOS_PUBLIC_URL to an https:// address first")

    overrides: dict[str, object] = {}
    if describe:
        plan = plan_setup(describe)
        typer.echo(f"pack: {plan.pack}")
        for c in plan.choices[1:]:
            value = c.value if not isinstance(c.value, (list, dict)) else json.dumps(c.value)
            typer.echo(f"  {c.label}: {value}  ({c.reason})")
        for q in plan.questions:
            typer.echo(f"  ? {q}")
        if not yes and not typer.confirm("Create the company with these settings?", default=True):
            raise typer.Exit(1)
        pack = pack or plan.pack
        overrides = plan.overrides
        name = name or (plan.overrides.get("company") or {}).get("legal_name")  # type: ignore[union-attr]
    if not name:
        raise typer.BadParameter("give --name, or a --describe that names the company")
    with global_session() as s:
        p = _create(
            s,
            name=name,
            slug=slug,
            pack=pack or "trading",
            admin_email=admin_email,
            admin_name=admin_name,
            admin_password=admin_password,
            overrides=overrides,
        )
    typer.echo(f"created {slug} ({p.tenant_id})")


@app.command("seed-demo")
def seed_demo() -> None:
    """Create the synthetic demo company, Saffron Lane Traders, with history and agent work."""
    from sqlalchemy import select

    from ..kernel.models import Tenant
    from ..seed import DEMO_PASSWORD, DEMO_SLUG
    from ..seed import seed_demo as _seed

    with global_session() as s:
        if s.execute(select(Tenant.id).where(Tenant.slug == DEMO_SLUG)).first():
            typer.echo(
                f"{DEMO_SLUG} already exists; the audit log and ledger are append-only, so drop the database to start over"
            )
            raise typer.Exit(0)
        demo = _seed(s)
    typer.echo(f"demo company ready: {DEMO_SLUG} ({demo.tenant_id})")
    for user, email in demo.users.items():
        typer.echo(f"  {user:<7} {email}")
    typer.echo(f"  password for all demo users: {DEMO_PASSWORD}")


@app.command("eval")
def run_evals(
    agent: str | None = typer.Option(None),
    gate: float = typer.Option(0.8, help="fail below this score"),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Run the agent eval suites in a throwaway company. Exits 1 if any suite is below the gate."""
    results = ev.run_suites(agent)
    worst = min((r.score for r in results), default=1.0)
    if json_out:
        typer.echo(
            json.dumps(
                [
                    {"agent": r.agent, "suite": r.suite, "score": r.score, "cases": r.cases, "failures": r.failures}
                    for r in results
                ],
                indent=2,
            )
        )
    else:
        for r in results:
            mark = "ok " if r.score >= gate else "LOW"
            typer.echo(f"{mark} {r.suite:<32} {r.passed}/{r.cases}  {r.score:.0%}")
            for f in r.failures:
                typer.echo(f"      - {f['case']}: {f['problem']}")
    if worst < gate:
        sys.exit(1)


@app.command("run-agent")
def run_agent_cli(
    company: str = typer.Argument(..., help="company slug"),
    agent: str = typer.Argument(...),
    text: str | None = typer.Option(None),
    sender: str | None = typer.Option(None),
    subject: str | None = typer.Option(None),
) -> None:
    """Run one agent for a company, for example from cron: helmos run-agent saffron-lane collections"""
    from sqlalchemy import select

    from ..kernel.models import Tenant

    if agent not in AGENTS:
        raise typer.BadParameter(f"unknown agent; choose from {', '.join(sorted(AGENTS))}")
    s = session_factory()()
    try:
        t = s.execute(select(Tenant).where(Tenant.slug == company)).scalar_one_or_none()
        if t is None:
            raise typer.BadParameter("no such company")
        s.info["tenant_id"] = t.id
        s.commit()
        ctx = Ctx(s, t.id, SYSTEM, load_config(s, t.id))
        trig = Trigger("email" if text else "schedule", text=text, sender=sender, subject=subject)
        res = run_agent(ctx, agent, trig)
        s.commit()
    except BaseException:
        s.rollback()
        raise
    finally:
        s.close()
    typer.echo(json.dumps(res.__dict__, indent=2, default=str))


@app.command("daily")
def daily() -> None:
    """The daily round, for a server's cron: queue the demo refresh, the clean-up and every company's
    scheduled agents. Where the worker is running it does them; otherwise they are done here."""
    from .. import bootstrap, ops, tasks
    from ..kernel import jobs

    bootstrap.ensure()
    out: dict[str, object] = {"queued": tasks.queue_daily()}
    if ops.worker_seen_s() is None:
        out |= jobs.drain(budget_s=3000)
    typer.echo(json.dumps(out, indent=2, default=str))
    if out.get("failed"):
        raise typer.Exit(1)


@app.command("worker")
def worker() -> None:
    """Do background jobs until stopped, and start the daily round at 08:00 India time."""
    from .. import bootstrap, logs, tasks

    logs.configure()
    bootstrap.ensure()
    tasks.Worker().run()


@app.command("status")
def status(days: int = typer.Option(7, help="how far back to look")) -> None:
    """How this installation is doing: database, worker, jobs, backups and recent errors."""
    from .. import ops
    from ..kernel import jobs

    ok, state = ops.ready()
    typer.echo(f"{'ready' if ok else 'NOT READY'}: version {state['version']} {str(state['commit'])[:7]}")
    typer.echo(
        f"  database {'ok' if state['database'] else 'NOT REACHABLE'}, migrations {'ok' if state['schema'] else 'BEHIND'}"
    )
    if not state["database"]:
        raise typer.Exit(1)
    typer.echo(f"  worker {'running' if state.get('worker') else 'not running'}, {jobs.waiting()} jobs waiting")
    typer.echo(
        f"  alerts {'are sent out' if ops.alerts_on() else 'are NOT sent: set HELMOS_ALERT_EMAIL or HELMOS_ALERT_WEBHOOK_URL'}"
    )
    for e in ops.events(days):
        if e.kind == "worker":
            continue
        times = f" ({e.count} times)" if e.count > 1 else ""
        typer.echo(f"  {e.last_at:%Y-%m-%d %H:%M} UTC  {e.level:<7} {e.title}{times}")
    if not ok:
        raise typer.Exit(1)


@app.command("note")
def note(
    kind: str = typer.Argument(..., help="backup, restore or update"),
    title: str = typer.Argument(...),
    level: str = typer.Option("info", help="info, warning or error"),
    detail: list[str] = typer.Option([], help="key=value, may be repeated"),
) -> None:
    """Record something a server script did, and send an alert when it went wrong."""
    from .. import ops

    if level not in ("info", "warning", "error"):
        raise typer.BadParameter("level is info, warning or error")
    ops.record(
        kind, title, level=level, detail=dict(d.split("=", 1) for d in detail if "=" in d), key=f"{kind}:{level}"
    )  # type: ignore[arg-type]


@app.command("test-alert")
def test_alert() -> None:
    """Send a test alert to the address or webhook that is set."""
    from .. import ops

    if not ops.alerts_on():
        typer.echo(
            "no alert address is set: HELMOS_ALERT_EMAIL (with HELMOS_RESEND_API_KEY) or HELMOS_ALERT_WEBHOOK_URL"
        )
        raise typer.Exit(1)
    if not ops.send_alert("this is a test", {"what_to_do": "nothing, alerts work"}):
        typer.echo("the alert could not be sent")
        raise typer.Exit(1)
    typer.echo("sent")


@app.command("check")
def check(
    backup: str | None = typer.Option(None, help="what `helmos backup verify` printed: compare with that backup"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Do the books of every company add up, is each audit trail unbroken, and can the encrypted numbers be
    read? With --backup, also whether everything that was in the backup is here."""
    from .. import integrity

    out = integrity.everything()
    if backup:
        was = json.loads(backup)
        out["compared"] = bool(was.get("fingerprint")) and was.get("schema") == out["schema"]
        if out["compared"] and was["fingerprint"] != out["fingerprint"]:
            out["ok"] = False
            out["difference"] = "this copy does not hold exactly what was backed up"
    if as_json:
        typer.echo(json.dumps(out))
    else:
        for c in out["companies"]:
            typer.echo(f"{'ok ' if not c['problems'] else 'BAD'} {c['company']}: {c['rows']} rows")
            for p in c["problems"]:
                typer.echo(f"      - {p}")
        if out.get("difference"):
            typer.echo(f"BAD {out['difference']}")
        elif backup:
            typer.echo("same as the backup" if out["compared"] else "the backup had nothing to compare with")
    if not out["ok"]:
        raise typer.Exit(1)


backup_app = typer.Typer(help="Steps of deploy/lightsail/backup.sh and restore.sh.", no_args_is_help=True)
app.add_typer(backup_app, name="backup")


@contextmanager
def _said_plainly() -> Iterator[str]:
    """The backup key, with problems told in one line instead of a stack trace."""
    from ..backup import BackupError

    try:
        yield os.environ.get("HELMOS_BACKUP_KEY", "").strip()
    except (BackupError, httpx.HTTPError) as exc:
        typer.echo(f"{exc or type(exc).__name__}", err=True)
        raise typer.Exit(1) from exc


@backup_app.command("seal")
def backup_seal(before: str = typer.Option("", help="the fingerprint taken just before the dump started")) -> None:
    """Encrypt the pg_dump on standard input, with this server's keys, to standard output."""
    from .. import backup, integrity

    s = get_settings()
    keys = {"HELMOS_SECRET_KEY": s.secret_key, "HELMOS_DATA_KEY": s.data_key or ""}
    head = {"made_at": datetime.now(UTC).isoformat(timespec="seconds"), "commit": s.commit, "keys": keys}

    def after() -> dict[str, object]:
        try:
            now = integrity.everything()
        except Exception as exc:  # a backup is still worth having; only the comparison is lost
            typer.echo(f"no fingerprint: {type(exc).__name__}", err=True)
            return {}
        # Somebody working during the dump makes the two differ: then there is nothing exact to compare with.
        return {"schema": now["schema"], "fingerprint": now["fingerprint"] if now["fingerprint"] == before else ""}

    with _said_plainly() as key:
        backup.seal(sys.stdin.buffer, sys.stdout.buffer, key, head, after)


@backup_app.command("fingerprint")
def backup_fingerprint() -> None:
    from .. import integrity

    typer.echo(integrity.everything()["fingerprint"])


@backup_app.command("open")
def backup_open() -> None:
    """Decrypt the backup on standard input to a pg_dump on standard output."""
    from .. import backup

    with _said_plainly() as key:
        backup.unseal(sys.stdin.buffer, key, sys.stdout.buffer)


@backup_app.command("verify")
def backup_verify() -> None:
    """Read the whole backup on standard input and print when it was made. Shows no keys."""
    from .. import backup

    with _said_plainly() as key:
        typer.echo(json.dumps(backup.unseal(sys.stdin.buffer, key)))


@backup_app.command("keys")
def backup_keys() -> None:
    """Print the server keys inside the backup on standard input, for restore.sh."""
    from .. import backup

    with _said_plainly() as key:
        for k, v in backup.keys_in(sys.stdin.buffer, key).items():
            typer.echo(f"{k}={v}")


def _bucket() -> Bucket:
    from ..backup import BackupError, Bucket

    b = Bucket.from_env()
    if b is None:
        raise BackupError("no backup bucket is set; run backup.sh --connect-s3")
    return b


@backup_app.command("upload")
def backup_upload(name: str, size: int = typer.Option(...), sha256: str = typer.Option(...)) -> None:
    """Send the file on standard input to the backup bucket."""
    with _said_plainly():
        _bucket().put(name, sys.stdin.buffer, size, sha256)


@backup_app.command("download")
def backup_download(name: str) -> None:
    with _said_plainly():
        _bucket().get(name, sys.stdout.buffer)


@backup_app.command("list")
def backup_list() -> None:
    with _said_plainly():
        for n in _bucket().names():
            typer.echo(n)


@app.command("mcp")
def mcp() -> None:
    """Run the MCP server on stdin and stdout for an AI assistant (Claude Desktop, Claude Code).

    Reads HELMOS_URL and HELMOS_TOKEN (or HELMOS_EMAIL and HELMOS_PASSWORD). The assistant can
    read what that person may see and propose commands for a person to approve."""
    from ..mcp.server import main

    main()


if __name__ == "__main__":
    app()
