# API

The API is served under `/api`. Interactive docs are at `/docs` and the schema at
`/openapi.json`. Money is always sent and returned as a decimal string, e.g. `"3415.00"`.

## Authentication

```http
POST /api/auth/login
{"email": "vikram@saffronlane.example", "password": "helmos-demo-2026"}
```

returns `{token, company, companies}`. Send `Authorization: Bearer <token>`. A user in
several companies passes `company` (the slug) at login. Login is limited per address and per account.

A browser sends `X-Helmos-Client: web` instead and gets no token to keep: the session sits in an
HttpOnly cookie. Every request that changes something must then carry the value of the readable CSRF
cookie in `X-CSRF-Token`. The web app does both by itself.

```http
POST /api/auth/logout
GET  /api/auth/sessions                    where this person is signed in
POST /api/auth/sessions/{id}/end           sign one device out
POST /api/auth/sessions/end-others
```

A password reset, removal from the company or `access.sign_out_member` ends sessions at once.

## Versions

`/api/v1/...` is the same API. Use it for anything you build: a change that would break callers
gets a new number. `/api/...` without one follows the web app.

## Sending again safely

Add `Idempotency-Key: <any unique text>` to a request that changes something. If the answer is lost,
send it again with the same key: the work is not done twice, and you get the first answer, for a
week. The same key with a different body is refused with 422.

## Writes: commands

```http
GET  /api/commands                 every command with its JSON schema
POST /api/commands/{name}          run one, body = payload
```

The response is `{status: "done", result}` or `{status: "pending_approval",
inbox_item_id, rules}`. Errors are `{error, message, details}` with 401, 403, 404, 409 or
422.

## Inbox

```http
GET  /api/inbox?status=open&mine=true
GET  /api/inbox/{id}               includes evidence, payload and its schema, can_decide
POST /api/inbox/{id}/approve       {note?, payload?}  (payload = edit and approve)
POST /api/inbox/{id}/reject        {note?}
```

## Reads

```http
GET /api/customers, /api/customers/{id}, /api/items
GET /api/docs/{quotes|sales_orders|invoices}, /api/docs/{kind}/{id}
GET /api/payments, /api/deliveries, /api/outbox
GET /api/reports/ageing, /api/reports/sales, /api/reports/trial-balance, /api/today
GET /api/reports/profit-and-loss?start=&end=   (with the previous period of equal length)
GET /api/reports/balance-sheet?as_of=
GET /api/reports/gst-summary?start=&end=       (defaults to last month)
GET /api/gl/accounts?as_of=, /api/gl/accounts/{code}/ledger?start=&end=
GET /api/gl/journals?start=&end=&source=, /api/gl/journals/{id}
GET /api/gl/close                              (closing date, history, control checks)
GET /api/inventory/warehouses
GET /api/inventory/stock?as_of=&warehouse=&q=&status=   (on hand, value, days of cover)
GET /api/inventory/items/{sku_or_id}/ledger?warehouse=&start=&end=
GET /api/inventory/batches?within_days=
GET /api/inventory/entries?kind=&status=, /api/inventory/entries/{id}
GET /api/inventory/valuation                    (account 1400 against the stock ledger)
GET /api/mfg/overview                          (work orders by status, late, made and variance this month, the plan)
GET /api/mfg/boms?item=&include_inactive=, /api/mfg/boms/{code}   (cost roll-up, margin, where used)
GET /api/mfg/work-orders?status=open|draft|...&item=, /api/mfg/work-orders/{id}
GET /api/mfg/plan?horizon_days=                 (what to make for open orders and reorder levels, what is short)
GET /api/mfg/wip                                (work-in-progress account against open work orders)
GET /api/gst/overview                          (returns due, e-invoice counts, 2B and TDS at a glance)
GET /api/gst/einvoices?status=&days=, /api/gst/einvoices/{invoice_id}
GET /api/gst/gstr1?period=YYYY-MM               (section totals, ledger check, invoices without an IRN)
GET /api/gst/gstr1/{YYYY-MM}.json               (the GSTR-1 file to upload on the portal)
GET /api/gst/inward?period=&q=                  (purchase register)
GET /api/gst/gstr2b, /api/gst/gstr2b/{YYYY-MM}  (imported 2B statements and their matching)
GET /api/gst/returns?months=, /api/gst/tds?fy=2026-27
GET /api/hr/overview                           (headcount, leave today and pending; for pay viewers the latest run, dues and the payables check)
GET /api/hr/employees?status=active|exited, /api/hr/employees/{code}   (leave balances; pay fields only for pay viewers)
GET /api/hr/leave?status=&employee=
GET /api/hr/payroll-runs?include_cancelled=, /api/hr/payroll-runs/{id}   (read:pay.salaries)
GET /api/hr/statutory                           (PF, ESI, PT and TDS by month: due, paid, left, due date; read:pay.statutory)
GET /api/proj/overview                         (projects by status, hours waiting, ready to bill; costs only for pay viewers)
GET /api/proj/projects?status=open|active|on_hold|completed|cancelled, /api/proj/projects/{code}
GET /api/proj/time?status=&project=&employee=   (read:proj.time)
GET /api/conn/accounts                        (bank and cash accounts, last statement, open lines)
GET /api/conn/bank/statements?account=, /api/conn/bank/statements/{id}   (lines, candidates, reconciliation)
GET /api/conn/imports                          (every file imported; read:conn.imports)
POST /api/conn/tally/preview {content, accounts}   (what a Tally import would do; needs conn.import_tally)
GET /api/p2p/suppliers, /api/p2p/suppliers/{id}   (outstanding; bank details always masked, change history)
GET /api/p2p/purchase-orders, /api/p2p/purchase-orders/{id}   (lines ordered, received, billed; receipts; bills)
GET /api/p2p/bills, /api/p2p/bills/{id}         (three-way match status and exceptions, TDS, payable, due date)
GET /api/p2p/payables                          (ageing buckets, due soon, MSME bills at risk, received not billed)
GET /api/p2p/payments, /api/p2p/tds             (TDS by month and section: deducted, deposited, due, late)
GET /api/audit, /api/audit/verify, /api/config
```

## Agents

```http
GET  /api/agents, /api/agents/{name}
POST /api/agents/{name}/run        {type, text?, sender?, subject?}
GET  /api/agent-runs, /api/agent-runs/{id}
GET  /api/agents/{name}/promotion?action=...&level=L3
POST /api/agents/{name}/shadow     {type, text?, ..., levels: {command: L0..L4}}  (nothing runs)
GET  /api/agents/{name}/evals      (its golden cases and the last 10 results)
POST /api/agents/evals/run
GET  /api/trust, /api/trust/{name}
```

## Configuration

```http
POST /api/setup/preview            {text}   (the plan, next to today's settings; changes nothing)
POST /api/commands/setup.apply     {pack, overrides, reason}   (destructive: an administrator)
POST /api/commands/setup.set_approval_rule   {rule | remove, reason}
POST /api/commands/setup.set_custom_field    {doc, key, type, ..., remove?, reason}
POST /api/commands/agents.set_limits         {agent, action, max_amount?, min_confidence?, daily_cap?, reason}
```

`setup.apply` replaces the company's overrides (keeping company details) and seeds any new
accounts and warehouses. The pack cannot change once the books have a journal or stock
entry. Overrides may only touch company, GST, approvals, agents (enabled, settings,
description), inventory, manufacturing, HR, projects, fields and numbering, so a description can never grant roles or
autonomy.

Pay is private. Without `read:pay.salaries`, employee reads leave out salaries and mask
PAN, UAN and ESIC numbers, payroll routes answer 403, audit events of pay commands show
`{"withheld": "pay data"}` in place of their payload, and the `payroll_prep` agent's runs
and Inbox items are hidden. Project reads follow the same line: cost rates, project cost,
margin and cost budgets come back only for pay viewers.

Each read needs a `read:` permission (for example `read:o2c.customers`); viewers get the
reads only.

## AI assistants (MCP)

`helmos mcp` runs a Model Context Protocol server on stdin and stdout. It talks to a
running Helmos over this API as one person, so an assistant sees what that person may see
and nothing more. It never runs a command: `propose` sends it to

```http
POST /api/mcp/proposals {command, payload, reason, title?, client?}
```

which checks the person may run the command, validates the payload and puts it in the
inbox as `mcp:<user id>`. The person (or a colleague) approves it in Helmos, and the
approval rules still apply after that, because your own approval never counts toward a
rule that needs someone else. `agents.*` and `setup.*` commands can't be proposed, and a
person can have at most 50 assistant proposals waiting.

Tools: `whoami`, `today`, `ask` (questions about the business), `read` (any GET path you
may see, such as `/docs/invoices` or `/conn/bank/statements`), `inbox`, `commands` (with
their input schemas) and `propose`.

For Claude Desktop or Claude Code, add to the MCP config:

```json
{
  "mcpServers": {
    "helmos": {
      "command": "helmos",
      "args": ["mcp"],
      "env": {"HELMOS_URL": "http://localhost:8000", "HELMOS_EMAIL": "you@example.com", "HELMOS_PASSWORD": "..."}
    }
  }
}
```

`HELMOS_TOKEN` works in place of the email and password, and `HELMOS_COMPANY` picks the
company when you belong to several. Text inside records (bank narrations, emails, notes)
is other people's writing; the server tells the assistant to treat it as data.

## Background jobs and health

```http
GET /api/jobs?status=failed        the company's jobs (needs read:settings.jobs)
GET /api/health                    the process is up
GET /api/ready                     database, migrations and worker; 503 when it can't serve
```

A failed job is tried again with longer pauses. When it has failed for good, `jobs.retry` and
`jobs.cancel` decide what happens to it. Every answer has an `X-Request-ID`, which the logs carry too.
