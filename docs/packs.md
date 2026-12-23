# Industry packs

A pack is a folder of YAML that gives a new company sensible defaults for its industry.
Helmos ships four: `trading` (goods from stock on credit), `services`, `retail`
(stores paid at the counter, members, brand and MRP on items, no order or quote agents)
and `manufacturing` (trading plus raw material and finished goods stores, work orders on,
a production manager role and the production planner).

| File | Configures |
| --- | --- |
| `pack.yaml` | name, version, description |
| `company.yaml` | company defaults: state, currency, fiscal year start |
| `coa.yaml` | chart of accounts and the accounts each posting uses |
| `gst.yaml` | allowed GST slabs and rounding |
| `numbering.yaml` | document number patterns, e.g. `SO/{fy}/{seq:05d}` |
| `roles.yaml` | roles and their permissions (globs such as `o2c.*`, `read:*`) |
| `approvals.yaml` | the approval matrix (command, condition, required roles, message) |
| `fields.yaml` | custom fields per document as JSON Schema (validated on every write) |
| `agents.yaml` | each agent's permissions, autonomy per action, limits and settings |

A rule with `protected: true` guards payments or access. Making it looser, or removing it for one
company, waits for a finance head as well. The three rules with `locked: true` are what makes it wait;
no company can change those.

## Company overrides

A company stores only its differences from the pack, as a versioned overrides document.
The effective config is the pack deep-merged with the overrides and validated as a whole;
an override that produces an invalid config is refused. Changes go through
`kernel.update_settings` (`PATCH /api/config`), are versioned and audited. Agent autonomy
cannot be changed there: it goes through `agents.set_autonomy` and the promotion bar.

## Setting up from a description

`POST /api/setup/preview`, the Setup screen and `helmos create-company --describe` read a
few sentences about the company with rules, not a model, and return the pack and the
overrides they imply. Each choice carries the words it came from and a confidence;
anything ambiguous, such as a GSTIN that fails its check digit, becomes a question rather
than a guess. E-invoicing is switched on above Rs 5 crore of turnover. Apply the plan with
`setup.apply`, or send the text to the `setup` agent, which proposes it in the Inbox.

## Writing a pack

Copy `packs/trading`, change what differs, and create a company with
`helmos create-company --pack <name>`. Keep sample data synthetic.

## Finance and GL in a pack

`coa.yaml` maps the accounts that postings use. Order-to-Cash needs `receivable`, `bank`,
`cash`, `sales`, `cgst_out`, `sgst_out`, `igst_out` and `round_off`. Finance and GL adds
`cgst_in`, `sgst_in`, `igst_in` (input tax credit), `suspense`, `capital` and
`retained_earnings`. Mapped accounts cannot be switched off, and the receivable account
takes no manual journals because the customer ledger keeps it.

The default approval rules for the books:

| Rule | When | Who approves |
| --- | --- | --- |
| `large_manual_journal` | a manual journal above Rs 1,00,000 | finance head |
| `manual_journal_touches_gst` | a manual journal hits a GST account | finance head |
| `reverse_journal` | always | finance head |
| `settle_gst` | always | finance head |
| `reopen_period` | moving the closing date back | administrator |

Rule variables for `gl.post_journal`: `total`, `touches_gst`, `touches_cash`,
`touches_suspense`, `is_backdated`, `days_back`. For `gl.lock_period`: `reopens`.

## Inventory in a pack

`inventory.yaml` turns stock on and sets the valuation (`moving_average` or `fifo`), the
warehouses and the default one. Packs that keep stock map `inventory`, `cogs`,
`stock_adjustment`, `grni` (goods received, bill to come) and `opening_balance` in
`coa.yaml`. The inventory account takes no manual journals because the stock ledger keeps
it. Items with an HSN starting with 99 (services) are not stocked. The `services` pack
keeps inventory off.

| Rule | When | Who approves |
| --- | --- | --- |
| `opening_stock` | a receipt with purpose `opening` | finance head |
| `large_goods_receipt` | a receipt above Rs 5,00,000 | finance head |
| `stock_write_off` | an adjustment that writes off more than Rs 10,000 | finance head |
| `cancel_stock_entry` | cancelling a submitted entry | finance head |

Rule variables for `inv.submit_stock_entry`: `kind`, `purpose`, `value`, `write_off_value`,
`gain_value`, `lines`. The `storekeeper` role receives, moves and counts stock and ships
deliveries.

## Manufacturing in a pack

`manufacturing.yaml` switches work orders on and names the warehouses materials are issued
from and finished goods go into (the default warehouse when left out), whether finishing
backflushes the components still due, and how far above the BOM a line may be issued
(`over_issue_pct`, 10 by default). It needs inventory on and `wip`, `conversion_absorbed`
and `production_variance` mapped in `coa.yaml`. A trader can switch it on to assemble kits
or gift boxes; setup does that when a description says goods are assembled from stock.

| Posting | Debit | Credit |
| --- | --- | --- |
| Issue materials | Work in progress | Inventory |
| Return materials | Inventory | Work in progress (at the issued rate) |
| Finish goods | Inventory | Work in progress (material share), conversion costs absorbed |
| Close with material left | Production variance | Work in progress |

| Rule | When | Who approves |
| --- | --- | --- |
| `production_variance` | closing a work order with a variance above Rs 25,000 either way | finance head |

Rule variables for `mfg.close_work_order`: `variance`, `qty_short`. Issuing has `value`.
The `storekeeper` role issues, returns and books finished goods; the `production_manager`
role in the manufacturing pack keeps BOMs and plans and releases work orders.

## People and payroll in a pack

`hr.yaml` sets the pay day (salaries for a month are paid by the 7th of the next), PF
(12% each side on basic up to the Rs 15,000 wage ceiling, 8.33% of the employer share to
EPS, 0.5% admin and 0.5% EDLI), ESI (0.75% and 3.25% while gross is at most Rs 21,000,
rounded up), professional tax slabs per state code (with women's slabs and the February
amount where a state has them), TDS on salary under the new regime (standard deduction,
the Rs 12 lakh rebate with marginal relief, 4% cess) and the leave kinds with days per
year. Entitlement is prorated from the month a person joins. These follow public rules;
states revise PT, so check the slabs before the first run and override them per company.
Surcharge on very high salaries and ESI's contribution-period rule are not modelled yet.

TDS each month is the tax on the year's projected salary, less what was deducted so far,
spread over the months left. Unpaid leave and days outside employment reduce payable days,
and every component is prorated to the rupee.

| Posting | Debit | Credit |
| --- | --- | --- |
| Submit a payroll run (dated month end) | Salaries (gross), employer PF and ESI | Salaries payable (net), PF, ESI, PT and TDS payable |
| Pay salaries | Salaries payable | Bank |
| Pay a statutory due | PF, ESI, PT or TDS payable | Bank |

The payables are control accounts: a manual journal cannot touch them, and
`/api/hr/statutory` and the month-end checks compare each one with what is owed.

| Rule | When | Who approves |
| --- | --- | --- |
| `payroll_change` | submitting a run more than 10% above or below last month | finance head |
| `salary_raise` | a salary change above 20% | finance head |
| `pay_salaries` | recording salaries as paid | finance head |

Rule variables: `change_pct` for `hr.submit_payroll_run` and `hr.set_salary`. The
`hr_manager` role keeps people, salaries and leave and prepares runs; the finance head
submits and pays them. Pay is behind its own permissions, `read:pay.salaries` and
`read:pay.statutory`: `read:*` does not reach them, only `*` or a pattern that starts
with `read:pay` does.

## Projects in a pack

`projects.yaml` switches projects on (only the `services` pack has them on) and sets the
working hours used for cost rates (8 a day, 22 days a month), the most hours a person may
log in a day (16) and how many days back time may be logged (45). Projects need HR, since
time is costed from salaries.

A person's cost rate is their monthly cost (gross plus the employer's PF, admin and EDLI
and ESI) divided by standard hours, taken from the salary in force on the day worked and
fixed on the entry when it is approved. Labour cost is not posted again: salaries are
already in the books through payroll, so project cost is a management view.

| Posting | Debit | Credit |
| --- | --- | --- |
| Record a project expense | Project expenses | Bank or cash |
| Draft a project invoice | (none until it is submitted, like any invoice) | |

| Rule | When | Who approves |
| --- | --- | --- |
| `project_budget_increase` | raising a budget or contract by more than 20% | finance head |
| `write_off_time` | writing off approved time worth more than Rs 25,000 | finance head |

Rule variables: `change_pct` for `proj.set_budget` and `value` for `proj.write_off_time`.
The `project_manager` role runs projects, approves time and drafts project invoices;
most other roles may log their own time. Hours are billed by person and rate, one invoice
line each, on the project's service item (a stock item is refused when inventory is on).

## Connectors in a pack

Connectors need no settings of their own. Bank statements can be imported for the bank
and cash accounts in the chart (the accounts mapped as `bank` and `cash` and the accounts
under them). A Tally import suggests accounts from the mapping: bank, cash, capital,
retained earnings and suspense, and the property, plant and equipment account for fixed
assets; balances for anything else need an account chosen. Customer, supplier, GST and
stock balances are left out of the opening journal, each with the reason, and the journal
balances to the `opening_balance` account.

The `accountant` role imports and matches statements; the finance head also imports from
Tally. The `bank_reco` agent is on in every pack.

## Purchasing in a pack

`purchasing.yaml` sets the price and quantity tolerances for matching, `msme_max_days`
(45), `bank_cooling_days` (payments this soon after a bank change need a finance head),
the TDS rate for suppliers with no PAN, the TDS deposit day and the TDS sections with
their rates and limits. The rates follow the public rules for 2025-26; check them
against the law in force for your year, since they are pack settings, not code.

| Rule | When | Who approves |
| --- | --- | --- |
| `large_purchase_order` | an order above Rs 5,00,000 | finance head |
| `supplier_bank_change` | any change to where a supplier is paid | finance head |
| `bill_match_exception` | a bill that doesn't match its order or receipt | finance head |
| `bill_without_order` | a bill with no order above Rs 50,000 | finance head |
| `cancel_supplier_bill` | cancelling a submitted bill | finance head |
| `large_supplier_payment` | a payment above Rs 1,00,000 | finance head |
| `payment_after_bank_change` | a payment within the cooling days of a bank change | finance head |
| `payment_run` | a run above Rs 1,00,000 or with a recent bank change | finance head |
| `deposit_supplier_tds` | recording a TDS deposit | finance head |

The `purchaser` role creates suppliers, orders and bills; the storekeeper receives goods;
the accountant books bills, payments and TDS deposits; finance heads get `p2p.*`.

## GST in a pack

`gst.yaml` sets the slabs and, under `einvoice`, whether e-invoicing is on, the `mode`
(`sandbox` makes a local IRN and QR; `live` needs an IRP connection, not built yet),
`report_within_days` (30: the IRP refuses older invoices) and `cancel_within_hours` (24).
It also sets `b2cl_threshold`, `recon_tolerance` (rupees of difference a 2B match may
carry) and the GSTR-1 and GSTR-3B due days. Packs map `tds_receivable` in `coa.yaml` for
TDS that customers deduct from what they pay.

| Rule | When | Who approves |
| --- | --- | --- |
| `cancel_irn` | cancelling an e-invoice at the IRP | finance head |
| `accept_2b_difference` | accepting a 2B difference above Rs 1,000 | finance head |

Rule variables for `gst.resolve_2b_line`: `action`, `difference`, `itc`. The accountant
role runs every GST command; finance heads get `gst.*`.
