# Architecture

Helmos is a modular monolith: one FastAPI service, one Postgres database, one web app.
The code is split so that the kernel knows nothing about any business module, and modules
know nothing about agents beyond the command bus.

```text
backend/helmos/
  kernel/      tenants, users, config packs, commands, approvals, inbox, audit, numbering
  modules/
    ledger/    double-entry ledger (append-only, balance-checked)
    o2c/       Order-to-Cash: customers, items, quotes, orders, deliveries, invoices, payments
  agents/      runtime (LangGraph), guard, memory, matching, evals, promotion, the agents
  api/         FastAPI routes and dependencies
  cli/         the `helmos` command
packs/         industry packs (YAML)
evals/         agent eval suites (YAML)
web/           Next.js app
```

## The command bus

Every change to business data is a **command**: a name such as `o2c.submit_sales_order`,
a Pydantic input model, a handler and some metadata.

```python
@command("o2c.submit_sales_order", stage="commit", doc_type="sales_order", amount=_so_amount)
def submit_sales_order(ctx: Ctx, inp: SalesOrderRef) -> dict[str, Any]: ...
```

- **stage**: `draft` (creates or edits a draft) or `commit` (makes something real).
- **effect**: `write` (internal), `external` (sends mail or touches the outside world) or
  `destructive` (cancels or reverses). Agents' autonomy is judged on stage and effect.
- **amount**: how big the action is, used by approval rules and agent limits.

`commands.execute(ctx, name, payload)` validates the payload, checks the actor's
permission, evaluates the approval rules and then either runs the handler or creates an
inbox item and returns `pending_approval`. The UI, the public API and agents all call the
same function, and `GET /api/commands` publishes every command's JSON schema, which is
also what agents use as their tool definitions.

## Approvals and the Agent Inbox

Approval rules live in the pack (`approvals.yaml`) and use a small, safe expression
language (no attribute access, no calls beyond a short whitelist). For example
`grand_total > 500000` or `credit_exceeded`. A rule that matches turns the command into an
inbox item that names the roles allowed to decide it.

Inbox items come from two sources: rules (a person's command needed approval) and agents
(an agent proposed something it may not do alone, or raised a flag). Deciding an item:

- **Approve** runs the original command as the original requester, with the approval
  attached, so the audit log shows both people.
- **Edit and approve** changes the payload first; agents learn from the edit.
- **Reject** closes it with a note.

Maker-checker is enforced: whoever (or whichever agent) asked can never approve their
own request, and the approver must hold one of the required roles.

## Tenancy

Every business table carries `tenant_id` and has `FORCE ROW LEVEL SECURITY` with a policy
on `current_setting('app.tenant_id')`. The API sets that per transaction from the signed
token. The application role is not a superuser and has no `BYPASSRLS`, so a bug in a
query cannot read another company's rows; the tests check this with a raw insert into
another tenant, which Postgres refuses.

## Ledger and GST

Invoices and payments post journal entries to a double-entry ledger. Entries must
balance (checked in Python and by a deferred constraint trigger), and ledger tables are
append-only: corrections are reversals, never updates. GST is computed per line and per
slab: CGST and SGST when the customer's state matches the company's, IGST otherwise, with
rounding to the rupee shown as a round-off line. GSTINs are validated with their checksum.

Production follows the same rule. Materials issued to a work order move from inventory to
work in progress; finished goods leave it at their share of the material cost plus the
BOM's conversion cost; closing posts what is left as a production variance. The production
log is append-only, and `/api/mfg/wip` checks that the work-in-progress account equals the
open work orders, as the close checks do for receivables, output GST and stock.

Payroll posts the same way: submitting a run books salaries and the employer's PF and ESI
against salaries payable and the statutory payables, dated the last day of the month, and
cancelling one reverses that entry. Salary structures and statutory payments are
append-only; a salary changes by adding a structure with a new effective date.

Projects link work to invoices rather than posting it: an approved hour, a finished
milestone or a billable expense carries the invoice it was billed on, and counts as billed
only while that invoice is not cancelled. Project expenses post to the project expenses
account when recorded.

Bank reconciliation links rather than posts too: a bank line points at the one journal
line it is, and a journal line can be one bank line at most. Statements are imported line
by line with a fingerprint (date, amounts, balance, narration, reference and how many times
the same line repeats), so an overlapping statement adds only the new lines and the same
file can't come in twice.

Purchasing posts the mirror of sales. Goods received go into stock at the order rate
against goods received not invoiced; the supplier's bill clears that account at the order
rate, and any difference within the tolerance goes to price variance. Input GST is
claimed, or booked as not claimable, and reverse charge books the GST payable. TDS is
credited to TDS payable and the supplier is credited with the rest. Helmos never moves
money: a payment is the record of a transfer made at the bank, and needs the supplier's
bank details on record. A bill can be cancelled only before it is paid, before its TDS is
deposited and before it is matched in GSTR-2B.

## Audit

`audit_events` is an append-only hash chain: each event stores the hash of the previous
one. `GET /api/audit/verify` recomputes the chain and reports where it breaks. Updates and
deletes on the table are refused by a trigger.

## Numbering and fiscal years

Document numbers follow the pack's pattern, for example `SI/26-27/00042`, with gap-free
sequences per tenant, document type and Indian fiscal year (April to March).
