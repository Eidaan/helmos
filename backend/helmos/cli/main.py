"""Helmos command line: migrate, create companies, seed the demo, run evals and agents."""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

import typer
from alembic import command as alembic_command
from alembic.config import Config

from .. import models_all  # noqa: F401
from ..agents import AGENTS, Trigger, run_agent
from ..agents import evals as ev
from ..config import get_settings
from ..db import global_session, session_factory
from ..kernel.context import SYSTEM, Ctx
from ..kernel.settings import load_config
from ..modules import conn, gl, gst, hr, inv, mfg, o2c, org, p2p, proj, setup  # noqa: F401

app = typer.Typer(help="Helmos: governance-first, agent-native ERP.", no_args_is_help=True)
BACKEND = Path(__file__).resolve().parents[2]


def _alembic() -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.set_main_option("sqlalchemy.url", get_settings().database_url)
    return cfg


@app.callback()
def _main(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    logging.basicConfig(
        level=logging.INFO if verbose else logging.WARNING, format="%(levelname)s %(name)s: %(message)s"
    )


@app.command()
def migrate() -> None:
    """Apply database migrations."""
    from .. import bootstrap

    alembic_command.upgrade(_alembic(), "head")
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
    """The once-a-day job for a self-hosted server's cron: refresh the demo company when it is
    older than today, then run every company's scheduled agents. It does what the Vercel cron
    endpoint does, without needing a CRON_SECRET."""
    from .. import bootstrap
    from ..agents.scheduled import run_all

    did = bootstrap.run()
    res = run_all()
    typer.echo(json.dumps({"bootstrap": did, "agents": res}, indent=2, default=str))


if __name__ == "__main__":
    app()


@app.command("mcp")
def mcp() -> None:
    """Run the MCP server on stdin and stdout for an AI assistant (Claude Desktop, Claude Code).

    Reads HELMOS_URL and HELMOS_TOKEN (or HELMOS_EMAIL and HELMOS_PASSWORD). The assistant can
    read what that person may see and propose commands for a person to approve."""
    from ..mcp.server import main

    main()
