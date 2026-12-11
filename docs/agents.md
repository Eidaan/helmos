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
| `reorder_planner` | stock against reorder levels and recent sales (scheduled) | a draft `inv.create_stock_entry` transfer when another warehouse can spare the stock, otherwise a flag with the quantity to order, days of cover and lead time |
| `expiry_watcher` | batch expiry dates against recent sales (scheduled) | a flag when a batch will not sell before its date, and a draft write-off for stock already past it |
| `gst_watch` | B2B invoices, the latest GSTR-2B and return dates (scheduled) | `gst.prepare_einvoice` (runs on its own, nothing is sent), `gst.generate_irn` (always waits for a person), `gst.resolve_2b_line` to confirm a probable 2B match; flags for missing e-invoice details, IRP windows closing or missed, credit at risk, 2B differences and returns due |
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
approval rules apply to agents exactly as they do to people.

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
