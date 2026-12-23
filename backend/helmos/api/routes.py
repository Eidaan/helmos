"""All HTTP routes. Writes go through the command bus; reads use the query layer."""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from .. import agents as agents_pkg
from .. import ops
from ..agents import Trigger, promotion, run_agent
from ..agents import evals as ev
from ..agents import trust as trust_mod
from ..config import get_settings
from ..db import global_session
from ..kernel import audit, commands, inbox, privacy
from ..kernel.base import utcnow
from ..kernel.config import LEVELS, list_packs
from ..kernel.errors import Forbidden, InvalidInput, NotFound, Unauthorized
from ..kernel.idempotency import once
from ..kernel.models import (
    AgentAction,
    AgentEvalResult,
    AgentRun,
    AgentStep,
    AuditEvent,
    InboxItem,
    User,
)
from ..kernel.security import verify_password
from ..mcp import proposals as mcp_proposals
from ..modules.conn import queries as CQ
from ..modules.gl import asset_queries as AQ
from ..modules.gl import controlling as CO
from ..modules.gl import queries as GQ
from ..modules.gst import eway as EWAY
from ..modules.gst import queries as GSTQ
from ..modules.hr import queries as HQ
from ..modules.hr import service as hrs
from ..modules.inv import queries as IQ
from ..modules.inv import service as stock
from ..modules.ledger import service as gl
from ..modules.mfg import queries as MQ
from ..modules.mfg import service as mf
from ..modules.o2c import queries as Q
from ..modules.o2c.journey import journey
from ..modules.o2c.models import SalesInvoice, SalesOrder
from ..modules.org import jobs as company_jobs
from ..modules.org import queries as OQ
from ..modules.p2p import queries as BQ
from ..modules.p2p import service as p2p
from ..modules.proj import queries as PQ
from ..modules.proj import service as prj
from ..modules.setup.commands import has_books
from ..modules.setup.describe import plan_setup
from ..seed import DEMO_SLUG
from .deps import Req, companies_of, current, sign_in
from .limits import RateLimiter, client_ip

router = APIRouter()
IDEMPOTENCY = Header(default=None, alias="Idempotency-Key", max_length=80)
_login_limit = RateLimiter("login", limit=10, window_s=60)
# One account from many addresses: slower guessing, without letting a stranger lock someone out quickly.
_account_limit = RateLimiter("login_account", limit=100, window_s=3600)


# ------------------------------------------------------------------ auth


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=200)
    company: str | None = Field(default=None, description="company slug, when the user belongs to several")


@router.post("/auth/login", tags=["auth"])
def login(body: LoginIn, request: Request, response: Response) -> dict[str, Any]:
    email = body.email.strip().lower()
    _login_limit.check(f"{client_ip(request)}:{email}")
    _account_limit.check(email)
    with global_session() as s:
        user = s.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if user is None or not user.is_active or not verify_password(body.password, user.password_hash):
            raise Unauthorized("wrong email or password")
        return sign_in(request, response, s, user, body.company)


@router.get("/auth/me", tags=["auth"])
def me(r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    a = r.ctx.actor
    return {
        "user": {"id": a.id, "name": a.label},
        "company": {"id": str(r.tenant.id), "slug": r.tenant.slug, "name": r.tenant.name, "pack": r.tenant.pack},
        # The made-up company: the guided tour can place practice orders in it.
        "demo": r.tenant.slug == DEMO_SLUG,
        # Any company on a server that also runs the public demo is for practice only.
        "practice": get_settings().demo_mode,
        "roles": list(a.roles),
        "permissions": list(a.permissions),
        # Colleagues' names, so "prepared by user:…" reads as a name on every screen.
        # The companies this person can sign in to.
        "companies": [
            {k: c[k] for k in ("slug", "name", "roles")} for c in companies_of(r.ctx.session, uuid.UUID(a.id))
        ],
        "people": OQ.people_names(r.ctx),
        "modules": OQ.enabled_modules(r.ctx),
    }


@router.get("/health", tags=["meta"])
def health() -> dict[str, str]:
    from .. import __version__

    return {"status": "ok", "version": __version__}


@router.get("/ready", tags=["meta"])
def ready() -> JSONResponse:
    """Whether this server can serve people: the database answers and its migrations are in place."""
    ok, state = ops.ready()
    return JSONResponse({"status": "ready" if ok else "not_ready", **state}, status_code=200 if ok else 503)


@router.get("/jobs", tags=["settings"])
def list_jobs(
    status: Literal["queued", "running", "done", "failed", "cancelled"] | None = None,
    limit: int = Query(100, ge=1, le=500),
    r: Req = Depends(current, scope="function"),
) -> dict[str, Any]:
    """This company's background jobs. Try one again or call it off with the ``jobs.*`` commands."""
    r.require("read:settings.jobs")
    return company_jobs.listing(r.ctx, status, limit)


@router.get("/packs", tags=["meta"])
def packs() -> list[dict[str, Any]]:
    return [p.model_dump() for p in list_packs()]


# ------------------------------------------------------------------ commands


@router.get("/commands", tags=["commands"])
def list_commands(r: Req = Depends(current, scope="function")) -> list[dict[str, Any]]:
    """Every command this user may run, with its input schema (the same schema agents get)."""
    return commands.catalog(r.ctx.actor.can)


@router.post("/commands/{name}", tags=["commands"])
def run_command(
    name: str,
    payload: dict[str, Any],
    r: Req = Depends(current, scope="function"),
    idempotency_key: str | None = IDEMPOTENCY,
) -> dict[str, Any]:
    """Run one command. Send an ``Idempotency-Key`` to be able to send it again safely when the
    answer got lost: the same key gets the first answer, marked ``replayed``."""
    return once(
        r.ctx,
        idempotency_key,
        {"command": name, "payload": payload},
        lambda: commands.execute(r.ctx, name, payload).to_dict(),
    )


# ------------------------------------------------------------------ order-to-cash reads


def _uuid(v: str) -> uuid.UUID:
    try:
        return uuid.UUID(v)
    except ValueError as exc:
        raise NotFound("not found") from exc


@router.get("/customers", tags=["o2c"])
def customers(q: str | None = None, r: Req = Depends(current, scope="function")) -> list[dict[str, Any]]:
    r.require("read:o2c.customers")
    return Q.list_customers(r.ctx, q)


@router.get("/customers/{cid}", tags=["o2c"])
def customer(cid: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    r.require("read:o2c.customers")
    return Q.get_customer(r.ctx, _uuid(cid))


@router.get("/items", tags=["o2c"])
def items(q: str | None = None, r: Req = Depends(current, scope="function")) -> list[dict[str, Any]]:
    r.require("read:o2c.items")
    return Q.list_items(r.ctx, q)


DocKind = Literal["quotes", "sales_orders", "invoices", "credit_notes"]
FlowKind = Literal["quotes", "sales_orders", "deliveries", "invoices", "credit_notes", "payments"]
_FLOW_READ = {"deliveries": "read:o2c.deliveries", "payments": "read:o2c.payments"}


@router.get("/docs/{kind}", tags=["o2c"])
def docs(
    kind: DocKind,
    status: str | None = None,
    customer_id: str | None = None,
    r: Req = Depends(current, scope="function"),
) -> list[dict[str, Any]]:
    r.require(f"read:o2c.{kind}")
    return Q.list_docs(r.ctx, kind, status, _uuid(customer_id) if customer_id else None)


@router.get("/docs/{kind}/{doc_id}", tags=["o2c"])
def doc(kind: DocKind, doc_id: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    r.require(f"read:o2c.{kind}")
    d = Q.get_doc(r.ctx, kind, _uuid(doc_id))
    d["activity"] = _doc_activity(r, doc_id)
    return d


@router.get("/docs/{kind}/{doc_id}/flow", tags=["o2c"])
def doc_flow(kind: FlowKind, doc_id: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    """Every linked sales document, quote to receipt, with the journal entries each posted."""
    r.require(_FLOW_READ.get(kind, f"read:o2c.{kind}"))
    return Q.document_flow(r.ctx, kind, _uuid(doc_id))


@router.get("/docs/{kind}/{doc_id}/journey", tags=["o2c"])
def doc_journey(
    kind: Literal["sales_orders", "invoices"], doc_id: str, r: Req = Depends(current, scope="function")
) -> dict[str, Any]:
    """Where an order stands between the customer's request and the money, and what to do next."""
    r.require(f"read:o2c.{kind}")
    return journey(r.ctx, kind, _uuid(doc_id))


@router.get("/docs/{kind}/{doc_id}/journals", tags=["o2c"])
def doc_journals(kind: FlowKind, doc_id: str, r: Req = Depends(current, scope="function")) -> list[dict[str, Any]]:
    """The journal entries a sales document posted, with their lines."""
    r.require(_FLOW_READ.get(kind, f"read:o2c.{kind}"))
    r.require("read:gl.journals")
    return GQ.journals_for(r.ctx, [doc_id])


# Pay data stays with people who hold read:pay.* permissions, wherever it would show up.
def _sees_pay(r: Req) -> bool:
    return privacy.sees_pay(r.ctx.actor)


def _agent_permissions(r: Req) -> Callable[[str], list[str]]:
    agents = r.ctx.config.agents
    return lambda name: list(agents[name].permissions) if name in agents else []


def _sees_item(r: Req, i: InboxItem) -> bool:
    return privacy.sees_item(r.ctx.actor, i, _agent_permissions(r))


def _sees_agent(r: Req, name: str) -> bool:
    return privacy.sees_agent(r.ctx.actor, name, _agent_permissions(r)(name))


def _open_agent(r: Req, name: str) -> None:
    """Refuse to show, or run and show, what an agent finds in an area this role can't read."""
    if name in privacy.PRIVATE_AGENTS and not _sees_pay(r):
        raise Forbidden("this agent works with pay data, which your role can't see")
    if name in r.ctx.config.agents and not _sees_agent(r, name):
        raise Forbidden("this agent works in an area your role can't see")


def _doc_activity(r: Req, doc_id: str) -> list[dict[str, Any]]:
    rows = r.ctx.session.execute(
        select(AuditEvent).where(AuditEvent.doc_id == doc_id).order_by(AuditEvent.seq)
    ).scalars()
    pay = _sees_pay(r)
    return [_event(e, pay) for e in rows]


@router.get("/payments", tags=["o2c"])
def payments(r: Req = Depends(current, scope="function")) -> list[dict[str, Any]]:
    r.require("read:o2c.payments")
    return Q.list_payments(r.ctx)


@router.get("/deliveries", tags=["o2c"])
def deliveries(r: Req = Depends(current, scope="function")) -> list[dict[str, Any]]:
    r.require("read:o2c.deliveries")
    return Q.list_deliveries(r.ctx)


@router.get("/outbox", tags=["o2c"])
def outbox(r: Req = Depends(current, scope="function")) -> list[dict[str, Any]]:
    r.require("read:o2c.outbox")
    return Q.outbox(r.ctx)


# ------------------------------------------------------------------ reports


@router.get("/reports/ageing", tags=["reports"])
def ageing(r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    r.require("read:reports.ageing")
    return Q.ageing(r.ctx)


@router.get("/reports/sales", tags=["reports"])
def sales(
    start: date | None = None, end: date | None = None, r: Req = Depends(current, scope="function")
) -> dict[str, Any]:
    r.require("read:reports.sales")
    end = end or r.ctx.today
    start = start or end.replace(day=1)
    return Q.sales_summary(r.ctx, start, end)


@router.get("/reports/trial-balance", tags=["reports"])
def trial_balance(as_of: date | None = None, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    r.require("read:reports.trial_balance")
    return gl.trial_balance(r.ctx, as_of)


@router.get("/reports/profit-and-loss", tags=["reports"])
def profit_and_loss(
    start: date | None = None, end: date | None = None, r: Req = Depends(current, scope="function")
) -> dict[str, Any]:
    r.require("read:reports.profit_and_loss")
    end = end or r.ctx.today
    start = start or end.replace(day=1)
    if start > end:
        raise InvalidInput("start must be on or before end")
    return GQ.profit_and_loss(r.ctx, start, end)


@router.get("/reports/balance-sheet", tags=["reports"])
def balance_sheet(as_of: date | None = None, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    r.require("read:reports.balance_sheet")
    return GQ.balance_sheet(r.ctx, as_of or r.ctx.today)


@router.get("/reports/dashboard", tags=["reports"])
def dashboard(
    months: int = Query(default=6, ge=1, le=24), r: Req = Depends(current, scope="function")
) -> dict[str, Any]:
    r.require("read:reports.dashboard")
    return GQ.dashboard(r.ctx, months)


@router.get("/reports/gst-summary", tags=["reports"])
def gst_summary(
    start: date | None = None, end: date | None = None, r: Req = Depends(current, scope="function")
) -> dict[str, Any]:
    r.require("read:reports.gst")
    if end is None:
        end = r.ctx.today.replace(day=1) - timedelta(days=1)
    start = start or end.replace(day=1)
    if start > end:
        raise InvalidInput("start must be on or before end")
    return GQ.gst_summary(r.ctx, start, end)


# ------------------------------------------------------------------ finance and GL reads


@router.get("/gl/accounts", tags=["gl"])
def gl_accounts(as_of: date | None = None, r: Req = Depends(current, scope="function")) -> list[dict[str, Any]]:
    r.require("read:gl.accounts")
    return GQ.list_accounts(r.ctx, as_of)


@router.get("/gl/accounts/{code}/ledger", tags=["gl"])
def gl_account_ledger(
    code: str, start: date | None = None, end: date | None = None, r: Req = Depends(current, scope="function")
) -> dict[str, Any]:
    r.require("read:gl.ledger")
    end = end or r.ctx.today
    start = start or end.replace(day=1)
    if start > end:
        raise InvalidInput("start must be on or before end")
    return GQ.account_ledger(r.ctx, code, start, end)


@router.get("/gl/journals", tags=["gl"])
def gl_journals(
    start: date | None = None,
    end: date | None = None,
    source: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=200, ge=1, le=1000),
    r: Req = Depends(current, scope="function"),
) -> list[dict[str, Any]]:
    r.require("read:gl.journals")
    return GQ.list_journals(r.ctx, start, end, source, limit)


@router.get("/gl/journals/{entry_id}", tags=["gl"])
def gl_journal(entry_id: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    r.require("read:gl.journals")
    d = GQ.get_journal(r.ctx, _uuid(entry_id))
    d["activity"] = _doc_activity(r, entry_id)
    return d


@router.get("/gl/close", tags=["gl"])
def gl_close(r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    """Where the books stand: the closing date and the checks a close depends on."""
    r.require("read:gl.close")
    return {
        **GQ.lock_status(r.ctx),
        "checks": {
            "receivables": GQ.receivables_check(r.ctx),
            "output_gst": GQ.output_gst_check(r.ctx),
            **({"payables": GQ.payables_check(r.ctx)} if r.ctx.config.purchasing.enabled else {}),
            **({"inventory": IQ.valuation_check(r.ctx)} if stock.enabled(r.ctx) else {}),
            **({"wip": MQ.wip_check(r.ctx)} if mf.enabled(r.ctx) else {}),
            **({"payroll": HQ.payroll_check(r.ctx)} if hrs.enabled(r.ctx) else {}),
        },
        "month_end": AQ.month_end_status(r.ctx),
    }


# ------------------------------------------------------------------ fixed assets and recurring journals


def _assets_on(r: Req) -> None:
    if not r.ctx.config.assets.enabled:
        raise NotFound("this company does not keep a fixed asset register")


@router.get("/gl/assets", tags=["gl"])
def gl_assets(
    status: str | None = Query(default=None, pattern="^(draft|active|disposed)$"),
    r: Req = Depends(current, scope="function"),
) -> dict[str, Any]:
    r.require("read:gl.assets")
    _assets_on(r)
    return AQ.asset_register(r.ctx, status) | {"runs": AQ.list_runs(r.ctx), "next_run": AQ.next_run_date(r.ctx)}


@router.get("/gl/assets/preview", tags=["gl"])
def gl_depreciation_preview(period_end: date, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    r.require("read:gl.assets")
    _assets_on(r)
    return AQ.depreciation_preview(r.ctx, period_end)


@router.get("/gl/assets/{asset_id}", tags=["gl"])
def gl_asset(asset_id: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    r.require("read:gl.assets")
    _assets_on(r)
    d = AQ.asset_detail(r.ctx, _uuid(asset_id))
    d["activity"] = _doc_activity(r, asset_id)
    return d


@router.get("/gl/recurring", tags=["gl"])
def gl_recurring(r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    r.require("read:gl.journals")
    return AQ.list_recurring(r.ctx)


@router.get("/gl/recurring/{rid}/entries", tags=["gl"])
def gl_recurring_entries(rid: str, r: Req = Depends(current, scope="function")) -> list[dict[str, Any]]:
    r.require("read:gl.journals")
    return AQ.recurring_entries(r.ctx, _uuid(rid))


# ------------------------------------------------------------------ controlling


def _co(r: Req) -> None:
    r.require("read:gl.controlling")
    if not r.ctx.config.controlling.enabled:
        raise NotFound("this company does not use cost centres and budgets")


@router.get("/gl/cost-centres", tags=["gl"])
def gl_cost_centres(as_of: date | None = None, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _co(r)
    return CO.list_cost_centres(r.ctx, as_of)


@router.get("/gl/cost-centres/pnl", tags=["gl"])
def gl_cost_centre_pnl(
    start: date | None = None, end: date | None = None, r: Req = Depends(current, scope="function")
) -> dict[str, Any]:
    _co(r)
    end = end or r.ctx.today
    start = start or CO.fy_bounds(r.ctx, end)[0]
    if start > end:
        raise InvalidInput("start must be on or before end")
    return CO.cost_centre_pnl(r.ctx, start, end)


@router.get("/gl/budgets", tags=["gl"])
def gl_budgets(r: Req = Depends(current, scope="function")) -> list[dict[str, Any]]:
    _co(r)
    return CO.list_budgets(r.ctx)


@router.get("/gl/budgets/actuals", tags=["gl"])
def gl_budget_actuals(
    fy_start: date | None = None,
    through: date | None = None,
    centre: str | None = Query(default=None, pattern="^[A-Z0-9]{2,12}$"),
    r: Req = Depends(current, scope="function"),
) -> dict[str, Any]:
    _co(r)
    return CO.budget_vs_actual(r.ctx, fy_start, through, centre)


@router.get("/gl/budgets/suggest", tags=["gl"])
def gl_budget_suggest(
    fy_start: date, uplift: float = Query(default=0, ge=-50, le=200), r: Req = Depends(current, scope="function")
) -> dict[str, Any]:
    _co(r)
    return CO.suggest_budget(r.ctx, fy_start, Decimal(str(uplift)))


@router.get("/gl/budgets/{budget_id}", tags=["gl"])
def gl_budget(budget_id: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _co(r)
    d = CO.budget_detail(r.ctx, _uuid(budget_id))
    d["activity"] = _doc_activity(r, budget_id)
    return d


# ------------------------------------------------------------------ inventory reads


def _inv(r: Req, permission: str) -> None:
    r.require(permission)
    stock.require_enabled(r.ctx)


@router.get("/inventory/warehouses", tags=["inventory"])
def inv_warehouses(r: Req = Depends(current, scope="function")) -> list[dict[str, Any]]:
    _inv(r, "read:inventory.stock")
    return IQ.warehouses(r.ctx)


@router.get("/inventory/stock", tags=["inventory"])
def inv_stock(
    as_of: date | None = None,
    warehouse: str | None = Query(default=None, max_length=20),
    q: str | None = Query(default=None, max_length=100),
    status: Literal["ok", "low", "out"] | None = None,
    r: Req = Depends(current, scope="function"),
) -> dict[str, Any]:
    _inv(r, "read:inventory.stock")
    return IQ.stock_summary(r.ctx, as_of=as_of, warehouse=warehouse, q=q, status=status)


@router.get("/inventory/items/{ref}/ledger", tags=["inventory"])
def inv_item_ledger(
    ref: str,
    warehouse: str | None = Query(default=None, max_length=20),
    start: date | None = None,
    end: date | None = None,
    r: Req = Depends(current, scope="function"),
) -> dict[str, Any]:
    _inv(r, "read:inventory.ledger")
    if start and end and start > end:
        raise InvalidInput("start must be on or before end")
    return IQ.stock_ledger(r.ctx, ref, warehouse=warehouse, start=start, end=end)


@router.get("/inventory/batches", tags=["inventory"])
def inv_batches(
    within_days: int | None = Query(default=None, ge=0, le=3650), r: Req = Depends(current, scope="function")
) -> dict[str, Any]:
    _inv(r, "read:inventory.stock")
    return IQ.batch_list(r.ctx, within_days=within_days)


@router.get("/inventory/entries", tags=["inventory"])
def inv_entries(
    kind: Literal["receipt", "transfer", "adjustment"] | None = None,
    status: Literal["draft", "submitted", "cancelled"] | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    r: Req = Depends(current, scope="function"),
) -> list[dict[str, Any]]:
    _inv(r, "read:inventory.entries")
    return IQ.list_entries(r.ctx, kind=kind, status=status, limit=limit)


@router.get("/inventory/entries/{entry_id}", tags=["inventory"])
def inv_entry(entry_id: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _inv(r, "read:inventory.entries")
    d = IQ.get_entry(r.ctx, _uuid(entry_id))
    d["activity"] = _doc_activity(r, entry_id)
    return d


@router.get("/inventory/inspections", tags=["inventory"])
def inv_inspections(
    status: Literal["open", "decided", "cancelled", "rejected"] | None = None,
    r: Req = Depends(current, scope="function"),
) -> dict[str, Any]:
    _inv(r, "read:inventory.quality")
    return {"summary": IQ.inspection_summary(r.ctx), "lots": IQ.inspection_lots(r.ctx, status=status)}


@router.get("/inventory/inspections/{lot_id}", tags=["inventory"])
def inv_inspection(lot_id: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _inv(r, "read:inventory.quality")
    d = IQ.inspection_lot(r.ctx, _uuid(lot_id))
    d["activity"] = _doc_activity(r, lot_id)
    return d


@router.get("/inventory/counts", tags=["inventory"])
def inv_counts(
    status: Literal["open", "counted", "posted", "cancelled"] | None = None, r: Req = Depends(current, scope="function")
) -> list[dict[str, Any]]:
    _inv(r, "read:inventory.counts")
    return IQ.stock_counts(r.ctx, status=status)


@router.get("/inventory/counts/{count_id}", tags=["inventory"])
def inv_count(count_id: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _inv(r, "read:inventory.counts")
    d = IQ.stock_count(r.ctx, _uuid(count_id))
    d["activity"] = _doc_activity(r, count_id)
    return d


@router.get("/inventory/reports/statement", tags=["inventory"])
def inv_statement(
    start: date | None = None,
    end: date | None = None,
    warehouse: str | None = Query(default=None, max_length=20),
    q: str | None = Query(default=None, max_length=100),
    r: Req = Depends(current, scope="function"),
) -> dict[str, Any]:
    _inv(r, "read:inventory.ledger")
    end = end or r.ctx.today
    start = start or end.replace(day=1)
    if start > end:
        raise InvalidInput("start must be on or before end")
    return IQ.stock_statement(r.ctx, start=start, end=end, warehouse=warehouse, q=q)


@router.get("/inventory/reports/ageing", tags=["inventory"])
def inv_ageing(
    warehouse: str | None = Query(default=None, max_length=20), r: Req = Depends(current, scope="function")
) -> dict[str, Any]:
    _inv(r, "read:inventory.stock")
    return IQ.stock_ageing(r.ctx, warehouse=warehouse)


@router.get("/inventory/docs/{kind}/{doc_id}/journals", tags=["inventory"])
def inv_doc_journals(
    kind: Literal["entry", "inspection", "count"], doc_id: str, r: Req = Depends(current, scope="function")
) -> list[dict[str, Any]]:
    """The journal entries an inventory document posted, with their lines."""
    _inv(
        r,
        {"entry": "read:inventory.entries", "inspection": "read:inventory.quality", "count": "read:inventory.counts"}[
            kind
        ],
    )
    r.require("read:gl.journals")
    return GQ.journals_for(r.ctx, IQ.journal_sources(r.ctx, kind, _uuid(doc_id)))


@router.get("/inventory/valuation", tags=["inventory"])
def inv_valuation(r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _inv(r, "read:inventory.stock")
    return IQ.valuation_check(r.ctx)


# ------------------------------------------------------------------ manufacturing reads


def _mfg(r: Req, permission: str) -> None:
    r.require(permission)
    mf.require_enabled(r.ctx)


@router.get("/mfg/overview", tags=["manufacturing"])
def mfg_overview(r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _mfg(r, "read:mfg.work_orders")
    return MQ.overview(r.ctx)


@router.get("/mfg/boms", tags=["manufacturing"])
def mfg_boms(
    item: str | None = Query(default=None, max_length=60),
    include_inactive: bool = False,
    r: Req = Depends(current, scope="function"),
) -> list[dict[str, Any]]:
    _mfg(r, "read:mfg.boms")
    return MQ.list_boms(r.ctx, item=item, include_inactive=include_inactive)


@router.get("/mfg/boms/{code}", tags=["manufacturing"])
def mfg_bom(code: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _mfg(r, "read:mfg.boms")
    return MQ.bom_detail(r.ctx, code)


@router.get("/mfg/work-orders", tags=["manufacturing"])
def mfg_work_orders(
    status: Literal["open", "draft", "released", "in_progress", "completed", "closed", "cancelled"] | None = None,
    item: str | None = Query(default=None, max_length=60),
    limit: int = Query(default=200, ge=1, le=500),
    r: Req = Depends(current, scope="function"),
) -> list[dict[str, Any]]:
    _mfg(r, "read:mfg.work_orders")
    return MQ.list_work_orders(r.ctx, status=status, item=item, limit=limit)


@router.get("/mfg/work-orders/{wo_id}", tags=["manufacturing"])
def mfg_work_order(wo_id: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _mfg(r, "read:mfg.work_orders")
    d = MQ.get_work_order(r.ctx, _uuid(wo_id))
    d["activity"] = _doc_activity(r, wo_id)
    return d


@router.get("/mfg/plan", tags=["manufacturing"])
def mfg_plan(
    horizon_days: int = Query(default=30, ge=1, le=365), r: Req = Depends(current, scope="function")
) -> dict[str, Any]:
    _mfg(r, "read:mfg.plan")
    return MQ.plan(r.ctx, horizon_days=horizon_days)


@router.get("/mfg/work-centres", tags=["manufacturing"])
def mfg_work_centres(r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _mfg(r, "read:mfg.work_orders")
    return MQ.list_work_centres(r.ctx)


@router.get("/mfg/capacity", tags=["manufacturing"])
def mfg_capacity(
    weeks: int = Query(default=6, ge=1, le=26), r: Req = Depends(current, scope="function")
) -> dict[str, Any]:
    _mfg(r, "read:mfg.work_orders")
    return MQ.capacity(r.ctx, weeks=weeks)


@router.get("/mfg/work-centres/{code}/queue", tags=["manufacturing"])
def mfg_dispatch(code: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _mfg(r, "read:mfg.work_orders")
    return MQ.dispatch(r.ctx, code)


@router.get("/mfg/wip", tags=["manufacturing"])
def mfg_wip(r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _mfg(r, "read:mfg.work_orders")
    return MQ.wip_check(r.ctx)


# ------------------------------------------------------------------ HR reads
# Pay figures need read:pay.* permissions; a plain read:* does not reach them.


def _hr(r: Req, permission: str) -> None:
    r.require(permission)
    hrs.require_enabled(r.ctx)


@router.get("/hr/overview", tags=["hr"])
def hr_overview(r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _hr(r, "read:hr.employees")
    return HQ.overview(r.ctx, pay=_sees_pay(r))


@router.get("/hr/employees", tags=["hr"])
def hr_employees(
    status: Literal["active", "exited"] | None = None,
    r: Req = Depends(current, scope="function"),
) -> list[dict[str, Any]]:
    _hr(r, "read:hr.employees")
    return HQ.list_employees(r.ctx, status=status, pay=_sees_pay(r))


@router.get("/hr/employees/{code}", tags=["hr"])
def hr_employee(code: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _hr(r, "read:hr.employees")
    d = HQ.employee_detail(r.ctx, code, pay=_sees_pay(r))
    d["activity"] = _doc_activity(r, d["id"])
    return d


@router.get("/hr/leave", tags=["hr"])
def hr_leave(
    status: Literal["requested", "approved", "rejected", "cancelled"] | None = None,
    employee: str | None = Query(default=None, max_length=20),
    r: Req = Depends(current, scope="function"),
) -> list[dict[str, Any]]:
    _hr(r, "read:hr.leave")
    return HQ.list_leave(r.ctx, status=status, employee=employee)


@router.get("/hr/payroll-runs", tags=["hr"])
def hr_runs(include_cancelled: bool = False, r: Req = Depends(current, scope="function")) -> list[dict[str, Any]]:
    _hr(r, "read:pay.salaries")
    return HQ.list_runs(r.ctx, include_cancelled=include_cancelled)


@router.get("/hr/payroll-runs/{run_id}", tags=["hr"])
def hr_run(run_id: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _hr(r, "read:pay.salaries")
    d = HQ.run_detail(r.ctx, _uuid(run_id))
    d["activity"] = _doc_activity(r, run_id)
    return d


@router.get("/hr/advances", tags=["hr"])
def hr_advances(
    status: Literal["open", "closed", "cancelled"] | None = None,
    r: Req = Depends(current, scope="function"),
) -> dict[str, Any]:
    _hr(r, "read:pay.salaries")
    return HQ.advances(r.ctx, status=status)


@router.get("/hr/employees/{code}/full-final", tags=["hr"])
def hr_full_final_preview(
    code: str,
    carried_leave_days: Decimal = Query(default=Decimal("0"), ge=0, le=300),
    notice_short_days: int = Query(default=0, ge=0, le=180),
    r: Req = Depends(current, scope="function"),
) -> dict[str, Any]:
    _hr(r, "read:pay.salaries")
    e = hrs.employee(r.ctx, code)
    return hrs.full_final(r.ctx, e, carried_leave_days=carried_leave_days, notice_short_days=notice_short_days)


@router.get("/org/access", tags=["org"])
def org_access(r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    """Who has access, what they can do and the duties that clash (an access review)."""
    r.require("read:settings.access")
    return OQ.access_review(r.ctx)


@router.get("/org/structure", tags=["org"])
def org_structure(r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    r.require("read:settings.config")
    return OQ.structure(r.ctx)


@router.get("/org/controls", tags=["org"])
def org_controls(r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    """The key controls and where each stands now."""
    r.require("read:audit.events")
    return OQ.controls(r.ctx)


@router.get("/hr/statutory", tags=["hr"])
def hr_statutory(r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _hr(r, "read:pay.statutory")
    return HQ.statutory(r.ctx)


# ------------------------------------------------------------------ project reads
# Costs, cost rates and margins come from salaries, so they need read:pay.salaries too.


def _proj(r: Req, permission: str) -> None:
    r.require(permission)
    prj.require_enabled(r.ctx)


@router.get("/proj/overview", tags=["projects"])
def proj_overview(r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    r.require("read:proj.projects")
    return PQ.overview(r.ctx, pay=_sees_pay(r))


@router.get("/proj/projects", tags=["projects"])
def proj_projects(
    status: Literal["open", "active", "on_hold", "completed", "cancelled"] | None = None,
    r: Req = Depends(current, scope="function"),
) -> list[dict[str, Any]]:
    _proj(r, "read:proj.projects")
    return PQ.list_projects(r.ctx, status=status, pay=_sees_pay(r))


@router.get("/proj/projects/{code}", tags=["projects"])
def proj_project(code: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _proj(r, "read:proj.projects")
    d = PQ.project_detail(r.ctx, code, pay=_sees_pay(r))
    d["activity"] = _doc_activity(r, d["id"])
    return d


@router.get("/proj/time", tags=["projects"])
def proj_time(
    status: Literal["submitted", "approved", "rejected"] | None = None,
    project: str | None = Query(default=None, max_length=20),
    employee: str | None = Query(default=None, max_length=20),
    since: date | None = None,
    r: Req = Depends(current, scope="function"),
) -> list[dict[str, Any]]:
    _proj(r, "read:proj.time")
    return PQ.list_time(r.ctx, status=status, project=project, employee=employee, since=since, pay=_sees_pay(r))


# ------------------------------------------------------------------ procure-to-pay reads
# Supplier bank accounts are always masked; nothing here can show a full account number.


def _buy(r: Req, permission: str) -> None:
    r.require(permission)
    p2p.require_enabled(r.ctx)


@router.get("/p2p/suppliers", tags=["purchasing"])
def p2p_suppliers(
    q: str | None = Query(default=None, max_length=80), r: Req = Depends(current, scope="function")
) -> list[dict[str, Any]]:
    _buy(r, "read:p2p.suppliers")
    return BQ.list_suppliers(r.ctx, q=q)


@router.get("/p2p/suppliers/{sid}", tags=["purchasing"])
def p2p_supplier(sid: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _buy(r, "read:p2p.suppliers")
    d = BQ.supplier_detail(r.ctx, _uuid(sid))
    d["activity"] = _doc_activity(r, sid)
    return d


@router.get("/p2p/purchase-orders", tags=["purchasing"])
def p2p_orders(
    status: Literal["open", "draft", "partly_received", "received", "closed", "cancelled"] | None = None,
    supplier_id: str | None = None,
    r: Req = Depends(current, scope="function"),
) -> list[dict[str, Any]]:
    _buy(r, "read:p2p.orders")
    return BQ.list_orders(r.ctx, status=status, supplier_id=_uuid(supplier_id) if supplier_id else None)


@router.get("/p2p/purchase-orders/{po_id}", tags=["purchasing"])
def p2p_order(po_id: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _buy(r, "read:p2p.orders")
    d = BQ.order_detail(r.ctx, _uuid(po_id))
    d["activity"] = _doc_activity(r, po_id)
    return d


@router.get("/p2p/bills", tags=["purchasing"])
def p2p_bills(
    status: Literal["open", "draft", "unpaid", "partly_paid", "paid", "cancelled"] | None = None,
    supplier_id: str | None = None,
    r: Req = Depends(current, scope="function"),
) -> list[dict[str, Any]]:
    _buy(r, "read:p2p.bills")
    return BQ.list_bills(r.ctx, status=status, supplier_id=_uuid(supplier_id) if supplier_id else None)


@router.get("/p2p/bills/{bill_id}", tags=["purchasing"])
def p2p_bill(bill_id: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _buy(r, "read:p2p.bills")
    d = BQ.bill_detail(r.ctx, _uuid(bill_id))
    d["activity"] = _doc_activity(r, bill_id)
    return d


@router.get("/p2p/receipts", tags=["purchasing"])
def p2p_receipts(
    supplier_id: str | None = None,
    q: str | None = Query(default=None, max_length=40),
    r: Req = Depends(current, scope="function"),
) -> list[dict[str, Any]]:
    _buy(r, "read:p2p.orders")
    return BQ.list_receipts(r.ctx, supplier_id=_uuid(supplier_id) if supplier_id else None, q=q)


@router.get("/p2p/returns", tags=["purchasing"])
def p2p_returns(supplier_id: str | None = None, r: Req = Depends(current, scope="function")) -> list[dict[str, Any]]:
    _buy(r, "read:p2p.orders")
    return BQ.list_returns(r.ctx, supplier_id=_uuid(supplier_id) if supplier_id else None)


@router.get("/p2p/returns/{rid}", tags=["purchasing"])
def p2p_return(rid: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _buy(r, "read:p2p.orders")
    d = BQ.return_detail(r.ctx, _uuid(rid))
    d["activity"] = _doc_activity(r, rid)
    return d


@router.get("/p2p/debit-notes", tags=["purchasing"])
def p2p_debit_notes(
    status: Literal["open", "applied"] | None = None,
    supplier_id: str | None = None,
    r: Req = Depends(current, scope="function"),
) -> list[dict[str, Any]]:
    _buy(r, "read:p2p.bills")
    return BQ.list_debit_notes(r.ctx, status=status, supplier_id=_uuid(supplier_id) if supplier_id else None)


@router.get("/p2p/debit-notes/{nid}", tags=["purchasing"])
def p2p_debit_note(nid: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _buy(r, "read:p2p.bills")
    d = BQ.debit_note_detail(r.ctx, _uuid(nid))
    d["activity"] = _doc_activity(r, nid)
    return d


PurchaseFlowKind = Literal[
    "purchase_orders",
    "goods_receipts",
    "purchase_returns",
    "purchase_bills",
    "supplier_debit_notes",
    "supplier_payments",
]
_BUY_READ = {
    "purchase_orders": "read:p2p.orders",
    "goods_receipts": "read:p2p.orders",
    "purchase_returns": "read:p2p.orders",
    "purchase_bills": "read:p2p.bills",
    "supplier_debit_notes": "read:p2p.bills",
    "supplier_payments": "read:p2p.payments",
}


@router.get("/p2p/docs/{kind}/{doc_id}/flow", tags=["purchasing"])
def p2p_doc_flow(kind: PurchaseFlowKind, doc_id: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    """Every linked purchase document, order to payment, with the journal entries each posted."""
    _buy(r, _BUY_READ[kind])
    return BQ.document_flow(r.ctx, kind, _uuid(doc_id))


@router.get("/p2p/docs/{kind}/{doc_id}/journals", tags=["purchasing"])
def p2p_doc_journals(
    kind: PurchaseFlowKind, doc_id: str, r: Req = Depends(current, scope="function")
) -> list[dict[str, Any]]:
    """The journal entries a purchase document posted, with their lines."""
    _buy(r, _BUY_READ[kind])
    r.require("read:gl.journals")
    ids = [doc_id]
    if kind == "goods_receipts":  # a receipt posts through its stock entry
        from ..modules.p2p.models import GoodsReceipt

        g = r.ctx.session.get(GoodsReceipt, _uuid(doc_id))
        if g is not None:
            ids.append(str(g.stock_entry_id))
    elif kind == "purchase_returns":  # goods already billed come off through the return's debit notes
        from ..modules.p2p.models import SupplierDebitNote

        ids += [
            str(n)
            for n in r.ctx.session.scalars(
                select(SupplierDebitNote.id).where(SupplierDebitNote.return_id == _uuid(doc_id))
            )
        ]
    return GQ.journals_for(r.ctx, ids)


@router.get("/p2p/payables", tags=["purchasing"])
def p2p_payables(
    within_days: int = Query(default=7, ge=0, le=90), r: Req = Depends(current, scope="function")
) -> dict[str, Any]:
    _buy(r, "read:p2p.bills")
    return BQ.payables(r.ctx, within_days=within_days)


@router.get("/p2p/payments", tags=["purchasing"])
def p2p_payments(supplier_id: str | None = None, r: Req = Depends(current, scope="function")) -> list[dict[str, Any]]:
    _buy(r, "read:p2p.payments")
    return BQ.list_payments(r.ctx, supplier_id=_uuid(supplier_id) if supplier_id else None)


@router.get("/p2p/tds", tags=["purchasing"])
def p2p_tds(r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _buy(r, "read:p2p.tds")
    return BQ.tds(r.ctx)


# ------------------------------------------------------------------ connectors


@router.get("/conn/accounts", tags=["connectors"])
def conn_accounts(r: Req = Depends(current, scope="function")) -> list[dict[str, Any]]:
    r.require("read:conn.bank")
    return CQ.accounts(r.ctx)


@router.get("/conn/bank/statements", tags=["connectors"])
def conn_statements(
    account: str | None = Query(default=None, max_length=20), r: Req = Depends(current, scope="function")
) -> list[dict[str, Any]]:
    r.require("read:conn.bank")
    return CQ.list_statements(r.ctx, account)


@router.get("/conn/bank/statements/{sid}", tags=["connectors"])
def conn_statement(sid: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    r.require("read:conn.bank")
    d = CQ.statement_detail(r.ctx, _uuid(sid))
    d["activity"] = _doc_activity(r, sid)
    return d


@router.get("/conn/imports", tags=["connectors"])
def conn_imports(r: Req = Depends(current, scope="function")) -> list[dict[str, Any]]:
    r.require("read:conn.imports")
    return CQ.imports(r.ctx)


class TallyPreviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=20, max_length=20_000_000)
    accounts: dict[str, str] | None = None


@router.post("/conn/tally/preview", tags=["connectors"])
def conn_tally_preview(body: TallyPreviewIn, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    """What a Tally import would create, without creating anything."""
    r.require("conn.import_tally")
    return CQ.tally_preview(r.ctx, body.content, body.accounts)


# ------------------------------------------------------------------ AI assistants (MCP)


class ProposalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command: str = Field(min_length=3, max_length=120)
    payload: dict[str, Any]
    reason: str = Field(min_length=3, max_length=1000)
    title: str | None = Field(default=None, max_length=300)
    client: str = Field(default="assistant", min_length=1, max_length=80)


@router.post("/mcp/proposals", tags=["assistants"])
def mcp_propose(
    body: ProposalIn, r: Req = Depends(current, scope="function"), idempotency_key: str | None = IDEMPOTENCY
) -> dict[str, Any]:
    """Put a command an assistant suggests into the inbox for a person to approve. Nothing
    runs until someone approves it in Helmos."""

    def go() -> dict[str, Any]:
        item = mcp_proposals.propose(
            r.ctx, body.command, body.payload, client=body.client, reason=body.reason, title=body.title
        )
        return {"status": "proposed", "inbox_item_id": str(item.id), "title": item.title}

    return once(r.ctx, idempotency_key, {"propose": body.model_dump(mode="json")}, go)


@router.get("/today", tags=["reports"])
def today(r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    """The home screen numbers: what needs a person, what's late, what the agents did."""
    s, ctx = r.ctx.session, r.ctx
    start = datetime.combine(ctx.today, time.min, tzinfo=utcnow().tzinfo)
    open_items = sum(_sees_item(r, i) for i in s.execute(select(InboxItem).where(InboxItem.status == "open")).scalars())
    can = r.ctx.actor.can
    # Each figure needs the same right as the screen it comes from; without it, it is null.
    overdue = orders_today = acts = month = top = None
    if can("read:o2c.invoices"):
        amount, n = s.execute(
            select(func.coalesce(func.sum(SalesInvoice.outstanding), 0), func.count()).where(
                SalesInvoice.status.in_(("unpaid", "partly_paid")), SalesInvoice.due_date < ctx.today
            )
        ).one()
        overdue = {"amount": amount, "invoices": n}
        top = Q.top_overdue(ctx, 5)
    if can("read:o2c.sales_orders"):
        n, value = s.execute(
            select(func.count(), func.coalesce(func.sum(SalesOrder.grand_total), 0)).where(SalesOrder.date == ctx.today)
        ).one()
        orders_today = {"count": n, "value": value}
    if can("read:reports.sales"):
        month = Q.sales_summary(ctx, ctx.today.replace(day=1), ctx.today)
    if can("read:agents.list"):
        acts = dict(
            s.execute(
                select(AgentAction.decision, func.count()).where(AgentAction.at >= start).group_by(AgentAction.decision)
            ).all()
        )
    return {
        "date": ctx.today,
        "inbox_open": open_items,
        "overdue": overdue,
        "orders_today": orders_today,
        "month": month,
        "agents_today": acts,
        "top_overdue": top,
    }


# ------------------------------------------------------------------ agent inbox


def _item(i: InboxItem) -> dict[str, Any]:
    return {
        "id": str(i.id),
        "kind": i.kind,
        "status": i.status,
        "source_type": i.source_type,
        "source": i.source,
        "title": i.title,
        "summary": i.summary,
        "command": i.command,
        "payload": privacy.masked(i.command, i.payload),
        "evidence": i.evidence,
        "confidence": i.confidence,
        "autonomy": i.autonomy,
        "amount": i.amount,
        "required_roles": i.required_roles,
        "required_count": i.required_count,
        "approvals": i.approvals,
        "doc_type": i.doc_type,
        "doc_id": i.doc_id,
        "run_id": str(i.run_id) if i.run_id else None,
        "requested_by": i.requested_by,
        "created_at": i.created_at,
        "decided_by": i.decided_by,
        "decided_at": i.decided_at,
        "decision_note": i.decision_note,
        "result": i.result,
    }


def _can_decide(r: Req, i: InboxItem) -> bool:
    a = r.ctx.actor
    if i.status != "open" or i.requested_by == a.key or any(x.get("user_id") == a.id for x in i.approvals):
        return False
    if i.command is None:
        return True
    if i.source_type == "rule":
        return bool(set(a.roles) & set(i.required_roles))
    return a.can(i.command)


@router.get("/inbox", tags=["inbox"])
def list_inbox(
    status: Literal["open", "approved", "rejected", "dismissed", "all"] = "open",
    mine: bool = False,
    limit: int = Query(100, ge=1, le=500),
    r: Req = Depends(current, scope="function"),
) -> list[dict[str, Any]]:
    q = select(InboxItem).order_by(InboxItem.created_at.desc())
    if status != "all":
        q = q.where(InboxItem.status == status)
    out: list[dict[str, Any]] = []
    # What this role can't see is skipped, and doesn't use up the limit.
    for i in r.ctx.session.execute(q.execution_options(yield_per=200)).scalars():
        if len(out) >= limit:
            break
        if not _sees_item(r, i):
            continue
        d = _item(i) | {"can_decide": _can_decide(r, i)}
        if not mine or d["can_decide"]:
            out.append(d)
    return out


@router.get("/inbox/{item_id}", tags=["inbox"])
def get_inbox(item_id: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    i = r.ctx.session.get(InboxItem, _uuid(item_id))
    if i is None:
        raise NotFound("inbox item not found")
    if not _sees_item(r, i):
        raise Forbidden("this item is from an area your role can't see")
    d = _item(i) | {"can_decide": _can_decide(r, i)}
    if i.command:
        d["schema"] = commands.spec(i.command).input.model_json_schema()
    return d


class DecideIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str | None = Field(default=None, max_length=2000)
    payload: dict[str, Any] | None = None


def _decidable(r: Req, item_id: str) -> None:
    i = r.ctx.session.get(InboxItem, _uuid(item_id))
    if i is not None and not _sees_item(r, i):
        raise Forbidden("this item is from an area your role can't see")


@router.post("/inbox/{item_id}/approve", tags=["inbox"])
def approve(
    item_id: str,
    body: DecideIn,
    r: Req = Depends(current, scope="function"),
    idempotency_key: str | None = IDEMPOTENCY,
) -> dict[str, Any]:
    _decidable(r, item_id)
    return once(
        r.ctx,
        idempotency_key,
        {"approve": item_id, "body": body.model_dump(mode="json")},
        lambda: inbox.approve(r.ctx, _uuid(item_id), note=body.note, edited_payload=body.payload),
    )


@router.post("/inbox/{item_id}/reject", tags=["inbox"])
def reject(
    item_id: str,
    body: DecideIn,
    r: Req = Depends(current, scope="function"),
    idempotency_key: str | None = IDEMPOTENCY,
) -> dict[str, Any]:
    _decidable(r, item_id)
    return once(
        r.ctx,
        idempotency_key,
        {"reject": item_id, "note": body.note},
        lambda: inbox.reject(r.ctx, _uuid(item_id), note=body.note),
    )


# ------------------------------------------------------------------ agents


@router.get("/agents", tags=["agents"])
def list_agents(r: Req = Depends(current, scope="function")) -> list[dict[str, Any]]:
    r.require("read:agents.list")
    out = []
    for name, cfg in r.ctx.config.agents.items():
        if name not in agents_pkg.AGENTS:
            continue
        out.append(
            {
                "name": name,
                "description": cfg.description,
                "enabled": cfg.enabled,
                "actions": {k: v.model_dump(mode="json") for k, v in cfg.actions.items()},
                "stats": promotion.stats(r.ctx, name),
            }
        )
    return out


@router.get("/agents/{name}", tags=["agents"])
def get_agent(name: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    r.require("read:agents.list")
    cfg = r.ctx.config.agents.get(name)
    if cfg is None:
        raise NotFound("unknown agent")
    actions = {}
    for cmd, a in cfg.actions.items():
        i = LEVELS.index(a.autonomy)
        actions[cmd] = a.model_dump(mode="json") | {
            "stats": promotion.stats(r.ctx, name, cmd),
            "next": promotion.check(r.ctx, name, cmd, LEVELS[i + 1]) if i + 1 < len(LEVELS) else None,
        }
    return {
        "name": name,
        "description": cfg.description,
        "enabled": cfg.enabled,
        "permissions": cfg.permissions,
        "settings": cfg.settings,
        "actions": actions,
        "stats": promotion.stats(r.ctx, name),
        "promotion": r.ctx.config.promotion.model_dump(),
    }


class RunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal["email", "schedule", "manual", "question"] = "manual"
    text: str | None = Field(default=None, max_length=20000)
    sender: str | None = Field(default=None, max_length=320)
    subject: str | None = Field(default=None, max_length=300)


@router.post("/agents/{name}/run", tags=["agents"])
def run(
    name: str,
    body: RunIn,
    r: Req = Depends(current, scope="function"),
    idempotency_key: str | None = IDEMPOTENCY,
) -> dict[str, Any]:
    if name == "ask":
        r.require("read:agents.ask")
    else:
        r.require("agents.run")
        _open_agent(r, name)
    trig = Trigger(body.type, text=body.text, sender=body.sender, subject=body.subject)
    return once(
        r.ctx,
        idempotency_key,
        {"run": name, "body": body.model_dump(mode="json")},
        lambda: run_agent(r.ctx, name, trig).__dict__,
    )


@router.get("/agent-runs", tags=["agents"])
def runs(
    agent: str | None = None, limit: int = Query(50, ge=1, le=200), r: Req = Depends(current, scope="function")
) -> list[Any]:
    r.require("read:agents.runs")
    q = select(AgentRun).order_by(AgentRun.started_at.desc()).limit(limit)
    if agent:
        q = q.where(AgentRun.agent == agent)
    return [_run(x) for x in r.ctx.session.execute(q).scalars() if _sees_agent(r, x.agent)]


def _run(x: AgentRun) -> dict[str, Any]:
    return {
        "id": str(x.id),
        "agent": x.agent,
        "trigger_type": x.trigger_type,
        "trigger_ref": x.trigger_ref,
        "status": x.status,
        "started_at": x.started_at,
        "finished_at": x.finished_at,
        "planner": x.planner,
        "pii_masked": x.pii_masked,
        "llm_calls": x.llm_calls,
        "tokens": x.tokens,
        "summary": x.summary,
        "error": x.error,
    }


@router.get("/agent-runs/{run_id}", tags=["agents"])
def run_trace(run_id: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    r.require("read:agents.runs")
    x = r.ctx.session.get(AgentRun, _uuid(run_id))
    if x is None:
        raise NotFound("run not found")
    _open_agent(r, x.agent)
    steps = r.ctx.session.execute(select(AgentStep).where(AgentStep.run_id == x.id).order_by(AgentStep.seq)).scalars()
    acts = r.ctx.session.execute(
        select(AgentAction).where(AgentAction.run_id == x.id).order_by(AgentAction.at)
    ).scalars()
    return _run(x) | {
        "masked_input": x.masked_input,
        "steps": [{"seq": s.seq, "name": s.name, "data": s.data, "latency_ms": s.latency_ms} for s in steps],
        "actions": [
            {
                "command": a.command,
                "payload": privacy.masked(a.command, a.payload),
                "decision": a.decision,
                "autonomy": a.autonomy,
                "confidence": a.confidence,
                "reason": a.reason,
                "inbox_item_id": str(a.inbox_item_id) if a.inbox_item_id else None,
                "outcome": a.outcome,
            }
            for a in acts
        ],
    }


@router.get("/agents/{name}/promotion", tags=["agents"])
def promotion_check(
    name: str, action: str, level: Literal["L0", "L1", "L2", "L3", "L4"], r: Req = Depends(current, scope="function")
) -> dict[str, Any]:
    r.require("read:agents.list")
    return promotion.check(r.ctx, name, action, level)


class ShadowIn(RunIn):
    levels: dict[str, Literal["L0", "L1", "L2", "L3", "L4"]] = Field(default_factory=dict)


@router.post("/agents/{name}/shadow", tags=["agents"])
def shadow_run(name: str, body: ShadowIn, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    """Run an agent in shadow mode: it plans as usual and the answer says what governance would do (at the
    current autonomy, or at ``levels``), but nothing runs and nothing reaches the Inbox."""
    r.require("agents.run")
    _open_agent(r, name)
    trig = Trigger(body.type, text=body.text, sender=body.sender, subject=body.subject)
    res = run_agent(r.ctx, name, trig, shadow=True, levels=dict(body.levels))
    return res.__dict__


@router.get("/agents/{name}/evals", tags=["agents"])
def agent_evals(name: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    """The golden cases this agent is scored on, and its latest failures."""
    r.require("read:agents.list")
    if name not in r.ctx.config.agents:
        raise NotFound("unknown agent")
    suites = []
    for suite in ev.load_suites():
        if suite.get("agent") != name:
            continue
        cases = []
        for c in suite.get("cases", []):
            trig = c.get("email") or {}
            cases.append(
                {
                    "id": c["id"],
                    "today": str(c["today"]) if c.get("today") else None,
                    "input": c.get("question") or c.get("description") or trig.get("body"),
                    "subject": trig.get("subject"),
                    "sender": trig.get("from"),
                    "setup_steps": [s_.get("command") for s_ in c.get("setup", [])],
                    "expect": c.get("expect", {}),
                }
            )
        suites.append({"suite": suite.get("suite", suite["_file"]), "file": suite["_file"], "cases": cases})
    history = [
        {
            "suite": x.suite,
            "score": float(x.score),
            "cases": x.cases,
            "passed": x.passed,
            "run_at": x.run_at,
            "failures": (x.details or {}).get("failures", []),
        }
        for x in r.ctx.session.execute(
            select(AgentEvalResult)
            .where(AgentEvalResult.agent == name)
            .order_by(AgentEvalResult.run_at.desc())
            .limit(10)
        ).scalars()
    ]
    return {"agent": name, "suites": suites, "history": history}


@router.post("/agents/evals/run", tags=["agents"])
def run_evals(r: Req = Depends(current, scope="function")) -> list[dict[str, Any]]:
    r.require("agents.run_evals")
    results = ev.run_suites()
    ev.store(r.ctx, results)
    audit.record(r.ctx, "agents.run_evals", payload={x.suite: round(x.score, 4) for x in results})
    return [
        {
            "agent": x.agent,
            "suite": x.suite,
            "score": x.score,
            "cases": x.cases,
            "passed": x.passed,
            "failures": x.failures,
        }
        for x in results
    ]


# ------------------------------------------------------------------ audit and settings


def _event(e: AuditEvent, pay: bool = True) -> dict[str, Any]:
    payload = e.payload if pay or e.command not in privacy.PAY_COMMANDS else {"withheld": "pay data"}
    if isinstance(payload, dict) and "input" in payload:
        # Entries written before numbers were masked in the log itself are masked here.
        payload = payload | {"input": privacy.masked(e.command, payload["input"])}
    return {
        "seq": e.seq,
        "at": e.at,
        "actor_type": e.actor_type,
        "actor_id": e.actor_id,
        # The chain keeps "order_intake agent"; people read "Order intake agent".
        "actor_label": (e.actor_label.replace("_", " ").capitalize() if e.actor_type == "agent" else e.actor_label),
        "on_behalf_of": e.on_behalf_of,
        "command": e.command,
        "doc_type": e.doc_type,
        "doc_id": e.doc_id,
        "payload": payload,
        "hash": e.hash,
    }


@router.get("/audit", tags=["audit"])
def audit_list(
    before: int | None = None,
    actor_type: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    r: Req = Depends(current, scope="function"),
) -> list[dict[str, Any]]:
    r.require("read:audit.events")
    q = select(AuditEvent).order_by(AuditEvent.seq.desc()).limit(limit)
    if before:
        q = q.where(AuditEvent.seq < before)
    if actor_type:
        q = q.where(AuditEvent.actor_type == actor_type)
    pay = _sees_pay(r)
    return [_event(e, pay) for e in r.ctx.session.execute(q).scalars()]


@router.get("/audit/verify", tags=["audit"])
def audit_verify(r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    r.require("read:audit.events")
    return audit.verify(r.ctx.session)


@router.get("/config", tags=["settings"])
def get_config(r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    r.require("read:settings.config")
    return r.ctx.config.model_dump(mode="json")


class ConfigPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patch: dict[str, Any]
    reason: str = Field(min_length=3, max_length=500)


@router.patch("/config", tags=["settings"])
def patch_config(body: ConfigPatch, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    """The new settings, or, when the change loosens a guard, the approval it now waits for."""
    r.require("kernel.update_settings")
    out = commands.execute(r.ctx, "setup.update_settings", body.model_dump())
    if out.status != "done":
        return out.to_dict()
    return r.ctx.config.model_dump(mode="json")


_ = timedelta  # reserved for date-range helpers


# ------------------------------------------------------------------ configuration


@router.get("/trust", tags=["trust"])
def trust(r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    """Every agent's autonomy, this week's actions, approval and override rates, eval trend and cost."""
    r.require("read:agents.list")
    return trust_mod.overview(r.ctx)


@router.get("/trust/{name}", tags=["trust"])
def trust_agent(name: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    """One agent's record, with its last 20 decisions and the evidence behind each."""
    r.require("read:agents.list")
    _open_agent(r, name)
    return trust_mod.detail(r.ctx, name)


class DescribeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=30, max_length=5000)


def _at(cfg: dict[str, Any], dotted: str) -> Any:
    cur: Any = cfg
    for k in dotted.split("."):
        if not isinstance(cur, dict) or k not in cur:
            return None
        cur = cur[k]
    return cur


@router.post("/setup/preview", tags=["settings"])
def setup_preview(body: DescribeIn, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    """Read a description of the company and return the setup it implies, next to today's settings.
    Nothing changes; apply the plan with the ``setup.apply`` command."""
    r.require("read:settings.config")
    plan = plan_setup(body.text, r.tenant.pack).to_dict()
    now = r.ctx.config.model_dump(mode="json")
    rules = {x["id"]: x for x in now.get("approvals", [])}
    for c in plan["choices"]:
        if c["key"] == "pack":
            c["current"] = r.tenant.pack
        elif c["key"].startswith("approvals."):
            c["current"] = (rules.get(c["key"].split(".", 1)[1]) or {}).get("message")
        else:
            c["current"] = _at(now, c["key"])
        c["changes"] = c["current"] != c["value"]
    plan["pack_locked"] = has_books(r.ctx)
    plan["packs"] = [p.model_dump() for p in list_packs()]
    return plan


# ------------------------------------------------------------------ GST


def _gst(r: Req, area: str) -> None:
    r.require(f"read:gst.{area}")


_PERIOD = Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$", description="return period as YYYY-MM")


@router.get("/gst/overview", tags=["gst"])
def gst_overview(r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _gst(r, "returns")
    return GSTQ.overview(r.ctx)


@router.get("/gst/einvoices", tags=["gst"])
def gst_einvoices(
    r: Req = Depends(current, scope="function"),
    status: Literal["not_prepared", "ready", "invalid", "generated", "cancelled"] | None = None,
    days: int = Query(60, ge=1, le=400),
) -> dict[str, Any]:
    _gst(r, "einvoices")
    return GSTQ.einvoices(r.ctx, status=status, days=days)


@router.get("/gst/einvoices/{invoice_id}", tags=["gst"])
def gst_einvoice(invoice_id: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _gst(r, "einvoices")
    return GSTQ.einvoice_detail(r.ctx, _uuid(invoice_id))


@router.get("/gst/eway-bills", tags=["gst"])
def gst_eway_bills(r: Req = Depends(current, scope="function"), days: int = Query(60, ge=1, le=400)) -> dict[str, Any]:
    _gst(r, "einvoices")
    return EWAY.eway_bills(r.ctx, days=days)


@router.get("/gst/eway-bills/{eway_bill_id}", tags=["gst"])
def gst_eway_bill(eway_bill_id: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _gst(r, "einvoices")
    return EWAY.eway_detail(r.ctx, _uuid(eway_bill_id))


@router.get("/gst/gstr3b", tags=["gst"])
def gst_gstr3b(r: Req = Depends(current, scope="function"), period: str = _PERIOD) -> dict[str, Any]:
    _gst(r, "returns")
    out = GSTQ.gstr3b(r.ctx, period)
    out.pop("json")
    return out


@router.get("/gst/gstr3b/{period}.json", tags=["gst"])
def gst_gstr3b_file(period: str, r: Req = Depends(current, scope="function")) -> JSONResponse:
    """The GSTR-3B summary as JSON in the portal's layout, to check against the portal's draft."""
    _gst(r, "returns")
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period):
        raise InvalidInput("period must be YYYY-MM")
    out = GSTQ.gstr3b(r.ctx, period)
    name = f"GSTR3B_{r.ctx.config.company.gstin or 'company'}_{period.replace('-', '')}.json"
    return JSONResponse(
        jsonable_encoder(out["json"]), headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )


@router.get("/gst/gstr1", tags=["gst"])
def gst_gstr1(r: Req = Depends(current, scope="function"), period: str = _PERIOD) -> dict[str, Any]:
    _gst(r, "returns")
    out = GSTQ.gstr1(r.ctx, period)
    out.pop("json")
    return out


@router.get("/gst/gstr1/{period}.json", tags=["gst"])
def gst_gstr1_file(period: str, r: Req = Depends(current, scope="function")) -> JSONResponse:
    """The GSTR-1 JSON in the portal's offline-tool shape, to upload on the GST portal."""
    _gst(r, "returns")
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period):
        raise InvalidInput("period must be YYYY-MM")
    out = GSTQ.gstr1(r.ctx, period)
    name = f"GSTR1_{r.ctx.config.company.gstin or 'company'}_{period.replace('-', '')}.json"
    return JSONResponse(
        jsonable_encoder(out["json"]), headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )


@router.get("/gst/inward", tags=["gst"])
def gst_inward(
    r: Req = Depends(current, scope="function"),
    period: str | None = Query(None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    q: str | None = Query(None, max_length=80),
) -> dict[str, Any]:
    _gst(r, "purchases")
    return GSTQ.inward(r.ctx, period=period, q=q)


@router.get("/gst/gstr2b", tags=["gst"])
def gst_2b_periods(r: Req = Depends(current, scope="function")) -> list[dict[str, Any]]:
    _gst(r, "purchases")
    return GSTQ.gstr2b_periods(r.ctx)


@router.get("/gst/gstr2b/{period}", tags=["gst"])
def gst_2b(period: str, r: Req = Depends(current, scope="function")) -> dict[str, Any]:
    _gst(r, "purchases")
    return GSTQ.gstr2b(r.ctx, period)


@router.get("/gst/returns", tags=["gst"])
def gst_returns(
    r: Req = Depends(current, scope="function"), months: int = Query(12, ge=1, le=36)
) -> list[dict[str, Any]]:
    _gst(r, "returns")
    return GSTQ.returns(r.ctx, months=months)


@router.get("/gst/tds", tags=["gst"])
def gst_tds(
    r: Req = Depends(current, scope="function"), fy: str | None = Query(None, pattern=r"^\d{4}-\d{2}$")
) -> dict[str, Any]:
    _gst(r, "returns")
    return GSTQ.tds(r.ctx, fy)
