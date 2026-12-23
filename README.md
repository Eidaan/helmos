# Helmos

**An open-source ERP where AI agents do the routine work and people stay in charge.**

Helmos is a lean, multi-tenant ERP core with a governed agent layer on top. Agents read
order emails, draft quotes, chase overdue invoices and watch credit risk. Everything they
want to do goes through the same typed commands, permissions, approval rules and audit
log as a person, and anything they are not trusted to do on their own lands in the
**Agent Inbox** for a human to approve, edit or reject.

Modules so far, built for Indian businesses:

- **Order-to-Cash**: customers, quotes, sales orders, deliveries, GST invoices (CGST + SGST
  or IGST), payments and receivables.
- **One order, step by step**: every order says where it stands and the one thing to do next, from
  the customer's email to money in the bank. The demo company has a guided tour that walks a new
  person through it in 7 steps.
- **Finance and GL**: chart of accounts from the industry pack, automatic postings from
  invoices and receipts, manual journals with approval rules, reversals, month-end close,
  GST payment with the statutory set-off of input credit, trial balance, P&L and balance
  sheet. A `books_watch` agent questions odd journals and suggests closing the month.
- **Inventory**: warehouses, stock receipts, transfers and count adjustments on an
  append-only stock ledger, batches with expiry dates (earliest expiry ships first), moving
  average or FIFO valuation, and cost of goods sold posted on delivery. The inventory
  account and the stock ledger always agree. A `reorder_planner` drafts transfers between
  warehouses or flags what to order; an `expiry_watcher` warns about batches that will not
  sell in time and drafts write-offs for expired stock.
- **GST compliance**: e-invoice JSON to the IRP's public schema with plain-English checks
  (a sandbox IRN until a live IRP connection is set up), the 24-hour cancel window,
  GSTR-1 in the portal's offline-tool JSON checked against the ledger, a purchase
  register, GSTR-2B import and matching (exact, probable, mismatch, missing on either
  side), return due dates, and TDS deducted by customers on receipts. A `gst_watch` agent
  prepares e-invoices, sends reporting to the IRP to a person, and flags missing details,
  closing IRP windows, input credit at risk and returns due. Built from public GST rules.
- **Manufacturing**: bills of materials with scrap and conversion cost, a cost roll-up
  through sub-assemblies with margin against the selling price, and work orders that issue
  materials into work in progress, return what was not used, finish goods at their real
  cost (with backflush) and close with the variance posted. Work in progress in the ledger
  always equals the open work orders. A `production_planner` drafts work orders for sales
  orders that stock cannot cover and flags short components, late orders and finished ones
  still to close. Off for traders until switched on; a `manufacturing` pack has it on.
- **People and payroll**: employees with departments and managers, salary structures with
  effective dates, leave with balances by policy, and a monthly payroll run that prorates
  for joining, exits and unpaid leave and works out PF (with the EPS split), ESI,
  professional tax by state and TDS on salary under the new regime, projected over the
  year. Submitting posts salaries and the statutory payables; paying clears them, and a
  due-date view tracks PF, ESI, PT and TDS until they are paid. Pay is private: only people
  with a `read:pay.*` permission see salaries, payslips and payroll, even in the audit log
  and the Inbox. A `payroll_prep` agent prepares the month's run and flags missing
  salaries, leave waiting for a decision, big changes against last month and dues coming
  up. Built from public Indian rules.
- **Projects**: client projects billed on time and materials, a fixed price with milestones,
  or kept internal, with team bill rates, budgets in hours and cost, and timesheets that a
  manager approves (nobody approves their own time). Approved hours are costed from the
  person's salary and the employer's PF and ESI, so cost and margin are pay data and only
  pay viewers see them. One step drafts the GST invoice for approved hours, finished
  milestones and billable expenses, and cancelling that invoice frees the work to bill
  again. A `project_watch` agent drafts last month's project invoices and flags budgets
  running out, late milestones, time waiting for approval and quiet projects. On in the
  `services` pack.
- **Purchasing**: suppliers with GSTIN and PAN checks, purchase orders, goods received at
  the order rate into goods received not invoiced, and supplier bills matched three ways
  against the order and the receipt (quantity, price within a tolerance, GST rate, the
  supplier's stated total). A bill that doesn't match, or has no order, waits for a finance
  head. TDS is deducted on bills by section and tracked to its deposit date, MSME bills are
  watched against the 45-day limit, and reverse charge books the GST payable. Bank details
  change only with a finance head, and payments soon after a change need one too. Helmos
  records payments made at the bank; it never moves money. A `payables_watch` agent drafts
  the payment run and flags what needs a person, `bill_intake` drafts bills from supplier
  emails (and never acts on bank details in them), and `reorder_planner` now drafts the
  purchase order for items bought before.
- **Connectors**: bank statement CSVs from any Indian bank (one or two amount columns,
  Dr/Cr, newest first, lakh commas) are imported once, line by line, and matched to the
  book entries they are; matching never posts. The reconciliation statement explains any
  gap between bank and books. A Tally masters export brings in customers, stock items,
  opening stock as a draft and opening balances as a journal that goes through the usual
  approval rules. A `bank_reco` agent matches the clear lines, proposes receipts for
  deposits that name a customer, and flags old open lines and broken statements. An MCP
  server (`helmos mcp`) lets an AI assistant read as you and propose commands that wait in
  your inbox; see [docs/api.md](docs/api.md#ai-assistants-mcp).
- **Configuration**: describe the company in a few sentences and Helmos proposes its setup
  (pack, GSTIN and state, e-invoicing by turnover, fiscal year, warehouses, valuation,
  expiry tracking, which agents run, the approval matrix), each choice with the words it
  came from and the questions it could not answer. Four packs: trading, retail,
  manufacturing and services. Approval rules, custom fields and agent limits are edited as audited commands.
  Shadow runs show what an agent would do at a higher level without doing it, and the
  Trust page shows each agent's actions, approval and override rates, eval trend and cost.

> Status: early but working. The API, agents, web app, demo company, tests and eval gate all
> run locally. Not yet used in production.

## Why it is different

| Idea | What it means in Helmos |
| --- | --- |
| One command bus | Every write is a typed command (a Pydantic model). The same command serves the UI, the API and agents, and its schema is the agent's tool definition. |
| Earned autonomy | Each agent action has a level from L0 (off) to L4 (autonomous within limits). A level goes up only when eval scores, real reviewed cases and the human override rate clear the bar. |
| The inbox is the home screen | People spend their time on the few decisions that need them: approvals, edits and flags, each with the evidence the agent used. |
| Edits teach | When someone fixes an agent's proposal before approving it, the agent remembers the correction (for example a product alias) and gets it right next time. |
| Guarded by default | Untrusted input (emails) is screened for prompt injection by [toolairlock](https://pypi.org/project/toolairlock/); a flagged message taints the run so nothing it asked for can execute without a person. PII is masked by [indimask](https://pypi.org/project/indimask/) before any model sees the text. |
| Works without an LLM | A deterministic planner runs the agents offline. Point Helmos at any OpenAI-compatible endpoint to let a model do extraction, still behind the same guard rails. |
| Configuration, not forks | Industry packs (YAML) set the chart of accounts, GST slabs, numbering, roles, approval matrix, custom fields and agent autonomy. Each company overrides them, versioned. |
| Provable history | The audit log is an append-only hash chain; the ledger is double-entry, append-only and balance-checked in code and by a database trigger. Tenants are isolated with Postgres row-level security. |

## Architecture

```mermaid
flowchart LR
  subgraph Clients
    UI[Web app<br/>Agent Inbox]
    API_C[API clients]
    MAIL[Order emails<br/>schedules]
  end
  subgraph Helmos API [FastAPI]
    BUS[Command bus<br/>permissions, approval rules]
    INBOX[Agent Inbox]
    AG[Agent runtime<br/>LangGraph]
    GUARD[toolairlock guard]
    MASK[indimask PII mask]
  end
  DB[(Postgres<br/>RLS, JSONB, pgvector)]
  LLM[[Optional LLM<br/>OpenAI-compatible]]
  UI --> BUS
  API_C --> BUS
  MAIL --> AG
  AG --> MASK --> GUARD
  AG -->|proposals| BUS
  BUS -->|needs a person| INBOX
  INBOX -->|approve / edit / reject| BUS
  BUS --> DB
  AG -.-> LLM
```

An agent run is a small graph: `start → mask → screen → plan → govern → finish`. Planning
is read-only (it runs in a savepoint that is always rolled back). The govern step decides,
per proposal, whether to execute, send to the inbox, skip or block, and records the
reason. Every step is traced with its latency. See [docs/agents.md](docs/agents.md).

## Quick start

With Docker:

```bash
cp .env.example .env        # change the secrets
docker compose up --build
docker compose exec api helmos seed-demo
```

Open http://localhost:3000 and sign in as `vikram@saffronlane.example` (finance head) with
password `helmos-demo-2026`. The demo company, **Saffron Lane Traders**, is entirely made up:
four months of orders, invoices and payments, plus one morning of agent work, including a
prompt-injection email that the guard catches.

To run it on a server of your own, for a demo or for a real company, with automatic updates and
encrypted backups, see [DEPLOY.md](DEPLOY.md#on-one-server-instead-aws-lightsail).

To host the demo on Vercel's free plan with a free Neon Postgres, see
[DEPLOY.md](DEPLOY.md): two projects from this repository, no LLM key needed. The hosted
demo seeds itself on its first visit and signs visitors in with **Try the demo**.

Without Docker (Python 3.12+, Node 22, Postgres 16 with pgvector):

```bash
# database: run deploy/initdb/01-helmos.sql as a superuser on an empty "helmos" database
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
helmos migrate && helmos seed-demo
uvicorn helmos.api.app:app --reload        # http://localhost:8000/docs

cd ../web
npm ci && npm run dev                       # http://localhost:3000
```

## Demo users

All use the password `helmos-demo-2026`.

| User | Role | Try |
| --- | --- | --- |
| vikram@saffronlane.example | finance_head | Approve the large orders and the credit hold; People and payroll, with last month's run paid and PF due |
| neha@saffronlane.example | sales_manager | Review order emails and reminders |
| arjun@saffronlane.example | sales_exec | Create orders; see what needs approval |
| farah@saffronlane.example | accountant | Invoices and payments |
| asha@saffronlane.example | admin | Settings, agent autonomy, and the Stock screens: the kettle transfer and the coffee write-off the agents drafted |
| dev@saffronlane.example | viewer | Read-only (no pay data) |

## CLI

```text
helmos migrate                          apply database migrations
helmos create-company --name ... --slug ... --admin-email ... --admin-name ...
helmos create-company --describe "Eidaan Traders Pvt Ltd distributes ..." --slug ... --admin-email ... --admin-name ...
                                        read the description, show the plan, confirm, create
helmos seed-demo                        create the synthetic demo company
helmos eval [--agent NAME] [--gate 0.8] run agent eval suites; exit 1 below the gate
helmos run-agent SLUG AGENT [--text ...] run one agent, e.g. from cron
```

## Development

```bash
cd backend && ruff check helmos tests migrations && python -m pytest -q && helmos eval
cd web && npm run lint && npm run typecheck && npm run build
```

Tests need a Postgres database `helmos_test` owned by a **non-superuser** role, so that
row-level security is actually exercised (see `.github/workflows/ci.yml`).

## Docs

- [Architecture](docs/architecture.md): kernel, command bus, tenancy, ledger, audit
- [Agents and autonomy](docs/agents.md): levels, guard, evals, promotion, memory
- [Industry packs](docs/packs.md): what a pack configures and how companies override it
- [API](docs/api.md): authentication and the main endpoints

## License

Apache-2.0. See [LICENSE](LICENSE). All sample companies, people, emails and tax numbers in
this repository are fictional.
