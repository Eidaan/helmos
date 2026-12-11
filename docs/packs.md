# Industry packs

A pack is a folder of YAML that gives a new company sensible defaults for its industry.
Helmos ships three: `trading` (goods from stock on credit), `services` and `retail`
(stores paid at the counter, members, brand and MRP on items, no order or quote agents).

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
