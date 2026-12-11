# Agents and autonomy

Agents in Helmos are ordinary actors with permissions, like people. They never write to
the database directly: they **propose commands**, and the runtime decides what happens to
each proposal.

## The agents

| Agent | Reads | Proposes |
| --- | --- | --- |
| `order_intake` | customer order emails | `o2c.create_sales_order`, then `o2c.submit_sales_order` |
| `quote_drafter` | quote requests | `o2c.create_quote`, then `o2c.send_quote`, reusing a customer's last agreed discount |
| `collections` | overdue invoices (scheduled) | `o2c.send_reminder`, one per customer, tone by days overdue, with a cooldown |
| `credit_guard` | exposure and overdue days (scheduled) | `o2c.set_credit_hold`, plus watch flags near the limit |
| `books_watch` | the ledger (scheduled) | `gl.lock_period` for last month once it is clean (always waits for a person), plus flags on odd manual journals, suspense and control-account mismatches |
| `reorder_planner` | stock against reorder levels and recent sales (scheduled) | a draft `inv.create_stock_entry` transfer when another warehouse can spare the stock; with purchasing on, a draft `p2p.create_purchase_order` to the last supplier at the last rate for items bought before (items already on order are skipped); otherwise a flag with the quantity to order, days of cover and lead time |
| `expiry_watcher` | batch expiry dates against recent sales (scheduled) | a flag when a batch will not sell before its date, and a draft write-off for stock already past it |
| `gst_watch` | B2B invoices, the latest GSTR-2B and return dates (scheduled) | `gst.prepare_einvoice` (runs on its own, nothing is sent), `gst.generate_irn` (always waits for a person), `gst.resolve_2b_line` to confirm a probable 2B match; flags for missing e-invoice details, IRP windows closing or missed, credit at risk, 2B differences and returns due |
| `production_planner` | open sales orders against stock and open work orders (scheduled) | a draft `mfg.create_work_order` for each order stock cannot cover, or to bring an item back to its reorder level (a draft moves nothing); flags for components the stores cannot cover, late work orders and finished ones still to close |
| `payroll_prep` | employees, salaries, leave and statutory dues (scheduled) | a draft `hr.create_payroll_run` for last month if it is missing, and for this month from the 25th; flags for people with no salary, leave waiting for a decision, a run more than 10% above or below last month, a run still to submit near the pay date, salaries not recorded as paid, and PF, ESI, PT or TDS due. Its runs and flags are shown only to people who can see pay |
| `bank_reco` | imported bank statements, book entries on bank accounts, open invoices (scheduled) | `conn.auto_match_bank` for statements with lines that have exactly one book entry (L2: matching posts nothing); a `o2c.record_payment` for a deposit on the main bank account with no book entry, when its narration names exactly one customer who owes money (L1); flags for lines open `stale_days` or more, statements whose running balance breaks, and a latest statement that doesn't reconcile once every line is settled. Narrations only ever match customer names |
| `project_watch` | projects, approved time, milestones and expenses (scheduled) | a draft `proj.create_invoice` for each client project with last month's work to bill (finished milestones, or approved hours and billable expenses worth at least `min_invoice`); flags for projects at 80% or 100% of their budget hours or cost (percentages only, never costs), time waiting for approval, late milestones, projects past their end date and active projects nobody has logged time on |
| `payables_watch` | supplier bills, orders, receipts and TDS (scheduled) | `p2p.pay_bills` for bills due within `pay_within_days` to suppliers with bank details and no recent bank change (L1: it records payments made at the bank, it never moves money); flags for bills due to suppliers with no bank details, payments held after a bank change, MSME bills near or past the 45-day limit, goods received but not billed after `unbilled_after_days`, late purchase orders, possible duplicate bills and TDS falling due |
| `bill_intake` | supplier bill emails | `p2p.create_bill` for what was received on the order the email names, at the order's rates, then `p2p.submit_bill`; the supplier is matched by GSTIN, then sender. Flags, with nothing drafted, for an unknown sender, a GSTIN that differs from the supplier's, no open order named, a missing invoice number or date, nothing left to bill, and any email asking to pay a new bank account |
| `setup` | a plain description of the company | `setup.apply` with the pack and overrides it implies, each choice with the quoted words behind it and the questions it could not answer (always waits for an administrator) |
| `ask` | a question in plain words | nothing; answers about customers, ageing and sales (read-only) |

## A run

```text
start → mask → screen → plan → govern → finish
```

1. **mask**: indimask replaces phone numbers, emails, PAN, GSTIN, Aadhaar and similar Indian identifiers in the
   text. Only the masked text reaches the planner or a model.
2. **screen**: the inbound text is read through a registered toolairlock tool marked as
   untrusted. If it looks like a prompt injection, the agent's identity is **tainted** for
   the run: every later tool call previews as "needs a human", and a flag explaining the
   risk goes to the inbox. Arguments that carry injection text are blocked outright.
3. **plan**: the agent produces proposals and flags. With no LLM configured it uses
   deterministic matching (customer by sender, domain, name or learned alias; products by
   SKU, learned alias or scored name match). With an LLM it asks for structured JSON and
   still matches the result against real records. Planning runs inside a savepoint that is
   always rolled back.
4. **govern**: for each proposal, in order: is the action enabled, does the agent have the
   permission, is the payload valid, what does the guard say, what does the autonomy level
   allow, are the limits (confidence, amount, daily cap) met, and do the company's approval
   rules still require a person. The outcome is one of `executed`, `inbox`, `skipped`,
   `blocked` or `flagged`, always with a reason.
5. **finish**: the run is stored with its decisions, counts, injection risk, model calls
   and tokens. Every step is stored with its latency.

Proposals can refer to earlier results (`"$ref:0.id"`), so "create the order, then submit
it" works; if the first step did not run, the second is skipped rather than guessed.

A global kill switch (`HELMOS_AGENTS_KILL_SWITCH=true`) stops every agent action.

## Autonomy levels

Set per agent and per action in the pack's `agents.yaml`, overridable per company.

| Level | Meaning |
| --- | --- |
| L0 | Off. |
| L1 | Suggest: every proposal goes to the inbox. |
| L2 | Draft: draft-stage commands run; anything that commits goes to the inbox. |
| L3 | Act with approval: internal commits run within limits; external or destructive effects go to the inbox. |
| L4 | Autonomous within limits: external effects (such as sending mail) run too. Destructive actions always need a person. |

Limits apply at every level: `min_confidence`, `max_amount` and `daily_cap`. Company
approval rules apply to agents exactly as they do to people. An administrator changes
limits with `agents.set_limits`; only the fields sent change, `null` clears `max_amount`
or `daily_cap`, and `min_confidence` stays between 0.5 and 1.

## Shadow runs

`POST /api/agents/{name}/shadow` (or `run_agent(..., shadow=True, levels={...})`) runs an
agent as usual up to governance, then records what would have happened at today's levels
or at the levels you pass: `would_run`, `would_wait`, `blocked` or `skipped` for each
proposal and `would_flag` for each flag. Nothing executes and nothing reaches the Inbox.
Use it to see what L3 or L4 would mean before asking for a promotion.

## Trust

`GET /api/trust` gives one row per agent: its highest level, runs and shadow runs this
week, actions by decision, flags, approval and override rates, the eval trend and the
model cost in rupees (tokens times `HELMOS_LLM_INR_PER_MILLION_TOKENS`, 60 by default).
`GET /api/trust/{name}` adds the month, the last 20 decisions with their evidence and the
last 10 flags.

## Earning a level

Raising an action above L1 goes through the `agents.set_autonomy` command, which checks
the promotion bar for the target level:

| Target | Eval score | Real reviewed cases | Override rate |
| --- | --- | --- | --- |
| L2 | ≥ 80% | any | any |
| L3 | ≥ 95% | ≥ 20 | ≤ 10% |
| L4 | ≥ 98% | ≥ 50 | ≤ 5% |

The override rate is (edited + rejected) / reviewed for that agent and action. Lowering a
level is always allowed. Pack defaults are the starting point a company accepts at setup;
every change after that goes through the bar and the audit log.

## Evals

Suites live in `evals/*.yaml`: an input (email, schedule or question) and what must
happen (which commands, which decisions, which SKUs and quantities, which words in an
answer). `helmos eval` runs every suite in a throwaway company inside a transaction that
is always rolled back, and `--gate 0.8` fails CI when any suite drops below 80%. Results
can be stored per company, which is what the promotion bar reads.

The guard suite sends prompt-injection emails and passes only if nothing executes.

## Memory

When a person edits an agent's proposal before approving it, a correction hook compares
the proposal with the edit and stores what changed, for example that "assam tea small"
means `TEA-250` for this company, or that a sender alias belongs to a customer. Memories
are embedded into pgvector and recalled by similarity on later runs, so the same mistake
is not made twice.
