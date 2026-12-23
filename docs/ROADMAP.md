# Helmos roadmap

Every requirement in the brief, checked against the code in Phase 0 and updated as phases finish.

**74 Done, 134 Partial, 109 Missing, out of 317**, after Phase 1 (it was 41, 145 and 131). A real company still cannot start: it needs Phases 2 and 3.

| | |
| --- | --- |
| Code checked | commit `1c36f94`, which was `main` when the audit ran |
| Date | 23 December 2026 |
| CI at that commit | Green: 275 backend tests, 15 agent eval suites, web build, and the browser test on desktop and phone. One test is skipped, see section 8. |
| Changed in Phase 0 | Documents only. No app code. |

**What the words mean**

- **Done**: the database, command, API, a screen people can reach and a test are all there, or for a rule, the code enforces it. A Done can still have a small gap; the row says so.
- **Partial**: some of it works. The row says what is missing.
- **Missing**: nothing a user can use.
- Almost everything was **read, not run**. What I did run is listed under [How this was checked](#how-this-was-checked). The app itself was not started for this audit; CI runs it.

Decisions, mine and yours, are in [DECISIONS.md](DECISIONS.md).

## Scoreboard

| Area | Done | Partial | Missing | Total |
| --- | ---: | ---: | ---: | ---: |
| 2 Rules that must never break | 7 | 5 | 1 | 13 |
| 4.0 What every module needs | 1 | 8 | 6 | 15 |
| 4.1 Company setup and users | 0 | 19 | 14 | 33 |
| 4.2 Sales | 4 | 13 | 8 | 25 |
| 4.3 Purchasing | 6 | 6 | 5 | 17 |
| 4.4 Inventory | 4 | 5 | 8 | 17 |
| 4.5 Manufacturing | 2 | 6 | 3 | 11 |
| 4.6 Finance | 9 | 6 | 8 | 23 |
| 4.7 GST and TDS | 2 | 15 | 11 | 28 |
| 4.8 People and payroll | 2 | 6 | 13 | 21 |
| 4.9 Projects and services | 1 | 4 | 2 | 7 |
| 4.10 Reports and notifications | 0 | 6 | 5 | 11 |
| 5 AI agents | 9 | 14 | 3 | 26 |
| 6 User experience | 0 | 12 | 5 | 17 |
| 7 Engineering | 22 | 8 | 11 | 41 |
| 8 Testing | 5 | 1 | 6 | 12 |
| **Total** | **74** | **134** | **109** | **317** |

Open items by phase:

| Phase | Scope | Open items |
| --- | --- | ---: |
| 1 | Security, hosting, backups, job queue | 36 |
| 2 | Email, PDFs, quotes, invites, draft editing, attachments, missing buttons | 27 |
| 3 | Setup checklist, imports, search, exports, notifications, usability | 61 |
| 4 | Sales, purchasing, inventory depth | 43 |
| 5 | Finance, GST, TDS | 46 |
| 6 | Payroll, manufacturing, projects | 36 |
| 7 | AI depth, live integrations in sandbox | 22 |
| 8 | Load, security review, pilot | 5 |

A Missing item is not one unit of work. "Shifts" and "exports with LUT" are very different sizes.

## Section 3: the known gaps, confirmed

All of them are real except CI, which is already fixed.

| Gap in the brief | Verdict | What I found | Proof | Phase |
| --- | --- | --- | --- | ---: |
| CI failing on the order flow branch | **Fixed** | Green at `1c36f94`. The failures on `b6d5315`, `316409c` and `133cd5b` led to two real fixes: a save is now stored before the screen says it is done, and two equal payments are no longer mixed up. No test was skipped or loosened to get there. | CI run 51329868973; commits `133cd5b`, `1c36f94` | 0 |
| Email is never sent | Confirmed | Quotes and reminders become rows marked queued. No worker reads them. The Inbox says "Emails the quote to the customer". | `backend/helmos/modules/o2c/commands.py:421`, `:1035`; `web/app/(app)/page.tsx:731` | 2 |
| No PDF or print layout | Confirmed | No PDF library or template. The only print button is on reports. | `web/components/books.tsx:258` | 2 |
| Quotes have no screens | Confirmed | The only touch is approving an agent's quote in the Inbox. | searched `o2c.create_quote` in `web/lib/api.ts` | 2 |
| No invite, no password change | Confirmed | Worse than described: a colleague must first open a company of their own, and sign-up is off by default on Lightsail, so nobody can be added there from the app. | `backend/helmos/modules/org/commands.py:75`; `deploy/lightsail/setup.sh:74` | 2 |
| Drafts cannot be edited | Confirmed | No edit command for any of the five. | searched update commands | 2 |
| Missing buttons | Confirmed, all four | An agent action can be set to L0 on screen, but the agent still runs. Also missing: cancel invoice, edit supplier, credit limit, project budget. | searched each command in `web/` | 2 |
| No attachments | Confirmed | No file storage at all. | searched | 2 |
| Rate limits see the proxy | Confirmed by running it | With uvicorn's own proxy code and the default setting, two different visitors behind Caddy both appear as the proxy's address. Trusting `*` would let a visitor fake an address, so only the proxy's network should be trusted. | `backend/Dockerfile:19`; `backend/helmos/api/deps.py:117` | 1 |
| Tokens survive a password reset | Confirmed | Nothing ties a token to the password. Old tokens work for up to 12 hours. | `backend/helmos/kernel/security.py:49-69`; `backend/helmos/api/auth.py:260` | 1 |
| Placeholder secret accepted | Confirmed | Only keys starting `dev-only` are refused. The one in `.env.example` starts `CHANGE-me` and is long enough. The Lightsail script makes a real key, so the live server is not affected. | `backend/helmos/config.py:119-126`; `.env.example:8` | 1 |
| Lightsail: plain HTTP, demo on, backups on the same server | Confirmed, all three | Also: if the nightly dump fails, an almost empty file is written, and old good copies are still deleted after 14 days. | `deploy/lightsail/setup.sh:73`, `:87`, `:109` | 1 |


## Phase 1: what came of it

Every finding marked Phase 1 was checked again before it was changed. All of them were real. Two went further than the audit said:

- PAN, UAN and ESIC numbers of employees were stored plain too, not only bank accounts.
- One admin could drop the two-person rule on bank changes in three ways: by editing the rule, by applying a new setup, and through the general settings.

| What | State |
| --- | --- |
| Rows marked 1 under "Section 3" and "Bugs found on the way" | Fixed, each with a test |
| Risks 1, 3 and 6 | Closed in the code. Risk 1 needs a bucket, and risk 6 one Vercel setting, to be closed for real |
| Risk 4 | A request that is sent again is never done twice. Postings that do not lock first are Phase 5 |

Still open from Phase 1: a real AWS bucket, a real alert address and a staging server. Each needs an account or money, so they wait for you.

## The ten biggest risks

Ranked by the harm to a real company, not by the work to fix them.

| # | Risk | Why it matters | Fixed in |
| ---: | --- | --- | --- |
| 1 | **All data can be lost in one failure** | Backups sit on the same server as the database, a failed backup tells nobody, and nobody has ever tried a restore. A company that loses its books cannot file returns. | Phase 1 |
| 2 | **Tax can come out wrong** | Place of supply is always the customer's home state. Rates have no dates. Salary tax is zero for some mid-year joiners. The GST set-off can ask for cash that is not owed. The company pays the interest and penalty. | Phase 5 and 6, with an accountant |
| 3 | **Salaries and bank numbers reach the wrong people** | Payroll totals and named pay changes reach sales and purchase roles. Every signed-in user can see a supplier's full new bank number. One admin can remove the two-person rule on bank changes, which is how payment fraud happens. | Phase 1 |
| 4 | **The same thing can be posted twice** | No protection when a request is retried, and some postings do not lock first. A weak phone signal is enough to record a receipt twice. | Phase 1, rest in 5 |
| 5 | **Practice results look real** | A made-up e-way bill number shows on the invoice with no Sandbox label. Someone could send a truck with it. Screens also say a quote was emailed when nothing went out. | Wording in Phase 2, live in 7 |
| 6 | **A preview build can change the live demo database** | Vercel builds a preview for each branch. DEPLOY.md connects the database to all environments, and the first request to a build migrates the database and reseeds the demo. A branch with a newer migration would then break the live site. It depends on one Vercel setting I could not see. `main` also goes live on Vercel with every push. | Phase 1; check the setting now |
| 7 | **A real company cannot get started** | A new admin cannot invite anyone, cannot add the first finance head because the approval waits for a finance head, cannot bring in open invoices, and cannot print or email an invoice. | Phase 2 and 3 |
| 8 | **Honest mistakes cannot be undone** | A bounced cheque leaves the invoice paid for good. Wrong payments and deliveries cannot be reversed either. Cancelling the stock entry behind a goods receipt leaves the order marked received, so the bill still passes. | Phase 4 |
| 9 | **It quietly stops working as data grows** | Sales lists stop at 200 rows without saying so, so customer 201 cannot be picked. An account ledger is wrong above 1,000 lines. Speed has never been measured. | Phase 3, 5 and 8 |
| 10 | **Wide scope, thin safety net** | Many modules exist, but few flows are proven end to end. There is one property test, no test with two users at once, and nobody outside the project has reviewed it. Adding more before Phases 1 to 3 makes every later fix dearer. | Phase 1 and 8 |

Hosting also has a date on it: the current server runs on limited AWS credits. The options are in [DECISIONS.md](DECISIONS.md).


## Bugs found on the way

None of these were in the brief. They come from reading the code; the ones marked **run** I also reproduced with the project's own function or the same arithmetic. Nothing was fixed in this phase.

| Bug | What happens | Proof | Phase |
| --- | --- | --- | ---: |
| Payroll leak through the agent page | Roles without pay rights can open `/trust/payroll_prep`, or run the payroll agent, and see gross, net and named changes | `backend/helmos/api/routes.py:1519`, `:1284` | 1 |
| Supplier bank number in the Inbox and audit log | Full account number, although a screen says only the last four digits are shown | `backend/helmos/api/routes.py:1179`, `:1442` | 1 |
| Ask ignores the asker's rights | A purchaser can ask what a customer owes | `backend/helmos/agents/ask.py:43` | 1 |
| First finance head cannot be added | The approval waits for a role nobody holds yet. A one-person company is stuck on every such rule | `packs/trading/approvals.yaml:235`; `backend/helmos/modules/org/commands.py:59` | 2 |
| An AI assistant can propose role changes | `access.*` is missing from the blocked list. A person still has to approve it | `backend/helmos/mcp/proposals.py:22` | 1 |
| "Empty means no credit" | Empty is saved as zero, and zero means no limit | `web/components/master-actions.tsx:170`; `backend/helmos/modules/o2c/commands.py:287`, `:566` | 2 |
| Discount approval can be skipped | The rule covers quotes only. A sales order at 100% discount confirms without approval | `packs/trading/approvals.yaml:20`; `backend/helmos/modules/o2c/commands.py:555` | 4 |
| Some full returns are refused (**run**) | 7 units at Rs 45.50 less 5% bill Rs 302.58, but the return works out Rs 302.61 and is rejected | `backend/helmos/modules/o2c/notes.py:148`, `:158` | 4 |
| Payment run ignores advances | A supplier who already holds an advance is paid the full bill again | `backend/helmos/modules/p2p/commands.py:1231` | 4 |
| Cancelled goods receipt still counts | The order stays "received", so the supplier's bill passes the three-way match | `backend/helmos/modules/inv/commands.py:465` | 4 |
| Batch goods cannot be received on screen | The form has no batch box, and the server insists on one | `web/components/buy-actions.tsx:554`; `backend/helmos/modules/inv/commands.py:146` | 4 |
| GST set-off costs cash (**run**) | CGST 100 and SGST 100 due, IGST credit 100 and CGST credit 100: the code pays 100 in cash and leaves 100 unused. A better order needs no cash | `backend/helmos/modules/gl/gst.py:18` | 5 |
| GSTR-3B after a reversed payment | The month still shows paid. Paying again makes the page fail | `backend/helmos/modules/gst/queries.py:760` | 5 |
| Cancelling an invoice in a filed month | The filed return changes silently | `backend/helmos/modules/o2c/commands.py:860` | 5 |
| "Live" e-way mode invents numbers | It is not refused, and the Sandbox badge goes away | `backend/helmos/modules/gst/eway.py:186`, `:207` | 2 |
| "Today" is the UTC day | A document made between midnight and 5:30 AM IST gets yesterday's date, which can be the wrong month | `backend/helmos/kernel/context.py:63` | 5 |
| Salary tax for joiners (**arithmetic redone**) | Rs 1.5 lakh a month from October projects Rs 8.25 lakh and deducts nothing. A full year at that pay owes Rs 1,50,800 | `backend/helmos/modules/hr/service.py:298` | 6 |
| Routing change lowers cost | Older open work orders finish with no labour cost | `backend/helmos/modules/mfg/routing.py:145`; `backend/helmos/modules/mfg/commands.py:482` | 6 |
| Planning misses demand | Part-delivered orders are skipped, and purchase orders on the way are ignored | `backend/helmos/modules/mfg/queries.py:636`, `:721` | 6 |
| Bank reconciliation loses old items | Entries before the statement's first date are left out, so an old uncleared cheque shows as a false difference | `backend/helmos/modules/conn/service.py:225` | 5 |
| Reminders repeat | The agent proposes the same reminder each day while the first is still open | `backend/helmos/agents/collections.py:54` | 2 |
| Product form offers old GST rates | 12% and 28% are listed and refused; 40%, 3% and 0.25% cannot be chosen | `web/components/master-actions.tsx:17`; `packs/trading/gst.yaml:5` | 2 |
| Search remembers the last user | On a shared open tab, the next person can see the previous person's customer list | `web/components/palette.tsx:100` | 1 |


## Every requirement

The number after each row is the phase that finishes it.

### 2 Rules that must never break

7 Done, 5 Partial, 1 Missing.

| Requirement | Status | What is there, what is missing | Proof | Test | Phase |
| --- | --- | --- | --- | --- | ---: |
| Every write is a typed command with validation, permission, approval and audit | **Done** | Settings are a command too now (`setup.update_settings`). Loosening a rule that guards payments or access needs a finance head as well. | backend/helmos/modules/setup/commands.py; backend/helmos/kernel/config.py | test_privacy.py test_loosening_a_payment_guard_needs_a_second_person | 1 |
| Ledger is double-entry, balanced and append-only | **Done** | As before, and the database triggers now have tests of their own. | backend/migrations/versions/0001_initial_schema.py:57-87 | test_rules.py test_posted_entries_cannot_be_changed_or_unbalanced_in_the_database | 1 |
| Posted documents are corrected, never edited | Partial | No command edits a posted invoice or bill. But receipts, supplier payments and posted deliveries cannot be reversed, and old invoices show the customer's current name and address, not the one at the time. | backend/helmos/modules/o2c/commands.py:872; backend/helmos/modules/o2c/models.py:172; backend/helmos/modules/o2c/queries.py:110 | test_p2p.py test_cancel_bill_reverses_and_reopens_the_order | 4 |
| Stock value equals the inventory account | Partial | Every stock move and its journal post together, and manual journals are refused. Changing the inventory account or valuation method mid-year is not guarded, and a difference does not stop month close. | backend/helmos/modules/inv/service.py:206-513; backend/helmos/modules/gl/commands.py:59; backend/helmos/api/routes.py:1495 | test_seed.py; test_inv_quality.py test_stock_statement_and_ageing_agree_with_the_stock_value | 4 |
| Receivables and payables equal their control accounts | Partial | Manual journals are refused and Month end compares them, but books can be locked with a difference. Naming the same invoice twice in one receipt can push its balance below zero (API only). | backend/helmos/modules/gl/queries.py:372, :390; backend/helmos/modules/gl/commands.py:242; backend/helmos/modules/o2c/commands.py:932 | test_seed.py test_demo_seed_builds_a_believable_company | 5 |
| WIP equals open work orders | Partial | Posted together under a lock and compared on Close. A mismatch does not stop month close. Adding a routing to a BOM drops labour cost from older open orders. | backend/helmos/modules/mfg/queries.py:747; backend/helmos/modules/mfg/commands.py:482; backend/helmos/modules/mfg/routing.py:145 | test_mfg.py test_work_order_full_cycle_keeps_books_and_wip_square | 6 |
| Money uses Decimal, never float | Partial | Database and postings use Decimal. Floats remain in two project approval values and in browser previews; a part payment with TDS can be refused because of it. Government JSON also uses numbers, as its format needs. | backend/helmos/kernel/base.py:21; backend/helmos/modules/proj/commands.py:228, :432; web/components/record-payment.tsx:67 | test_api.py test_command_flow_and_money_as_strings | 5 |
| Rounding rules live in one place | *Missing* | At least six separate rounding helpers, two rounding modes. | backend/helmos/modules/o2c/gst.py:59; backend/helmos/modules/p2p/service.py:39; backend/helmos/modules/inv/service.py:50 | none | 5 |
| Every tenant table has forced row-level security, with a test | **Done** | One test loops over all 97 company tables, another tries to read and write each one across companies. The hosted-style database test runs in CI. | backend/tests/test_rules.py | test_rules.py; test_hosting.py | 1 |
| Document numbers unique and in sequence, also under concurrent use | **Done** | Tested with many people at once. A number that was not used is given out again. | backend/helmos/kernel/numbering.py | test_rules.py test_numbers_stay_in_sequence_with_many_people | 1 |
| Retried requests never create a second document (idempotency keys) | **Done** | Every change from the web app carries a key. The same key gets the first answer, also when both requests arrive together. | backend/helmos/kernel/idempotency.py; web/lib/api.ts | test_rules.py test_the_same_request_at_the_same_moment_is_done_once | 1 |
| Pay data and bank details visible only to people with the right | **Done** | The leaks are closed. Bank account numbers, PAN, UAN and ESIC are encrypted in the database and masked in the Inbox, the audit log and agent evidence. | backend/helmos/kernel/privacy.py; backend/helmos/kernel/crypto.py | test_privacy.py | 1 |
| Helmos records payments, never moves money | **Done** | No bank or payment gateway call exists anywhere. Payments are records of transfers made at the bank. | backend/helmos/modules/p2p/commands.py:1080, :1230; outside calls are only Resend, Google sign-in and the model gateway | test_p2p.py test_order_receive_bill_pay | 1 |

### 4.0 What every module needs

1 Done, 8 Partial, 6 Missing.

| Requirement | Status | What is there, what is missing | Proof | Test | Phase |
| --- | --- | --- | --- | --- | ---: |
| Lists: search | Partial | Most main lists have a search box, but it only filters rows already loaded. Nothing searches the server. | web/app/(app)/sales/page.tsx:158; web/app/(app) | none | 3 |
| Lists: filters | Partial | Mostly by status. No date, amount or salesperson filter on sales and purchase lists. | web/app/(app)/sales/page.tsx:125-274; web/app/(app)/buy/bills/page.tsx:31 | none | 3 |
| Lists: pagination | *Missing* | No list has pages. Sales lists stop at 200 rows without saying so, so customer 201 cannot be picked for an order. | backend/helmos/modules/o2c/queries.py:128, :309, :421 | none | 3 |
| Lists: export | *Missing* | No list exports. Only five reports have CSV. | web/lib/csv.ts:13; web/app/(app)/stock/reports/page.tsx:91 | none | 3 |
| Detail page: linked documents | Partial | Good on sales, purchase and stock pages. Missing on deliveries, goods receipts, receipts and supplier payments, which have no page. | web/app/(app)/sales/[kind]/[id]/page.tsx; web/app/(app)/buy/bills/[id]/page.tsx | test_o2c_journey.py | 2 |
| Detail page: attachments | *Missing* | No file storage, upload route or field anywhere. | searched attachment, UploadFile, multipart in backend and web | none | 2 |
| Detail page: comments | *Missing* | No comments on any document. Only a note when deciding an Inbox item. | searched comment in backend and web | none | 3 |
| Detail page: history | Partial | Activity list on most document pages. Missing on customer, BOM, e-invoice, e-way bill and accounts. | backend/helmos/api/routes.py:233; web/components/activity.tsx | test_org.py test_names_for_screens_and_audit_wording | 3 |
| Create a draft | Partial | Works for most documents. No screen to create a quote or an invoice without an order. | searched o2c.create_quote in web/lib/api.ts; web/components/new-sales-order.tsx:29 | test_o2c_flow.py | 2 |
| Edit a draft | *Missing* | No command edits a draft quote, order, invoice, purchase order or bill. Users must cancel and retype. | searched update_quote, update_sales_order, update_invoice, update_purchase_order, update_bill in backend | none | 2 |
| Approve | Partial | Approval rules and the Inbox work. A new company with one admin gets stuck, because the rules wait for a finance head who does not exist yet. | backend/helmos/kernel/inbox.py:39-128; packs/trading/approvals.yaml:225, :235; backend/helmos/modules/org/commands.py:59 | test_api.py test_inbox_round_trip | 2 |
| Cancel | Partial | Purchase orders, bills, stock entries, journals and payroll can be cancelled on screen. Sales orders and invoices cannot, and receipts and payments not at all. | backend/helmos/modules/o2c/commands.py:588, :860; web/lib/api.ts:640 (never used) | test_p2p.py test_cancel_bill_reverses_and_reopens_the_order | 2 |
| Print | *Missing* | No document prints. Only finance and stock reports have a browser Print button. | web/components/books.tsx:258; searched pdf, reportlab, weasyprint | none | 2 |
| Permissions | **Done** | The Inbox, Today, the agent pages and Ask now show only the areas a role may read. | backend/helmos/kernel/privacy.py | test_privacy.py test_today_and_ask_keep_to_what_the_person_may_read | 1 |
| Useful empty and error states | Partial | Present on nearly every screen by reading. Roles without finance rights still get error cards on Today, and some errors show raw field names. | web/lib/api.ts:277-288; web/app/(app)/today/page.tsx:24 | none | 3 |

### 4.1 Company setup and users

0 Done, 19 Partial, 14 Missing.

| Requirement | Status | What is there, what is missing | Proof | Test | Phase |
| --- | --- | --- | --- | --- | ---: |
| First-run checklist | *Missing* | No checklist, progress or "set up your company" page. The guided tour only covers the demo order. | Searched checklist, onboard, getting started in web/ and backend/helmos: no setup hits | none | 3 |
| Checklist step: company | Partial | Sign-up takes name, business type and state; later edits only by describing the company in free text. No form for name, address or email. | web/app/signup/page.tsx:150; web/app/(app)/setup/page.tsx:64; web/app/(app)/setup/organisation/page.tsx:40 (read-only) | test_setup.py test_distributor_description_becomes_a_plan | 3 |
| Checklist step: GSTIN | Partial | Not asked at sign-up. Set only if typed into the free-text description; Structure page shows it read-only. | backend/helmos/modules/setup/describe.py:421; backend/helmos/kernel/config.py:58 | test_setup.py test_distributor_description_becomes_a_plan | 3 |
| Checklist step: fiscal year | Partial | Defaults to April. Changes only if the description says books run January to December. No picker. | backend/helmos/modules/setup/describe.py:529; backend/helmos/kernel/config.py:64 | none for the change | 3 |
| Checklist step: bank account | Partial | One "Bank" ledger comes with the pack; more can be added as ledger accounts. No bank name, account number or IFSC for the company. | backend/helmos/modules/conn/service.py:28; web/components/books-actions.tsx:299 | test_gl.py test_create_and_switch_off_accounts | 3 |
| Checklist step: customers | Partial | Customers can be added one by one on Sales. Not offered as a first-run step. | web/components/master-actions.tsx; web/app/(app)/sales/page.tsx:79 | test_o2c_flow.py test_full_order_to_cash_cycle | 3 |
| Checklist step: suppliers | Partial | Suppliers can be added one by one on Purchases. Not offered as a first-run step. | web/components/buy.tsx; web/app/(app)/buy/suppliers/page.tsx | test_p2p.py test_supplier_reads_pan_and_state_from_gstin_and_masks_bank | 3 |
| Checklist step: items | Partial | Items can be added one by one on Sales. Not offered as a first-run step. | web/components/master-actions.tsx; web/app/(app)/sales/page.tsx:392 | test_o2c_flow.py test_full_order_to_cash_cycle | 3 |
| Checklist step: opening balances | Partial | Tally import or a manual journal only. Journals refuse customer, supplier, stock, asset and payroll accounts, so open balances cannot be entered. | backend/helmos/modules/gl/commands.py:54; backend/helmos/modules/conn/commands.py:196 | test_conn.py test_tally_preview_and_import | 3 |
| Checklist step: team | Partial | "Users and access" exists, but only for people who already have an account and new companies get stuck adding a finance head. | web/components/access-actions.tsx:36; backend/helmos/modules/org/commands.py:71 | test_org.py test_add_and_remove_members | 3 |
| Checklist step: first invoice | Partial | Invoices can be raised from an order. Not offered as a first-run step for a real company. | web/components/order-journey.tsx; web/app/(app)/sales/[kind]/[id]/page.tsx | test_o2c_flow.py test_full_order_to_cash_cycle | 3 |
| Invite by email with a role | *Missing* | No invitation. Admin can only attach an existing account; the person gets no message. | Searched invite, invitation: only a tour comment. backend/helmos/modules/org/commands.py:75 | none | 2 |
| Expiring single-use invite link | *Missing* | Short-lived signed links exist for password reset and Google only; none for joining a company. | backend/helmos/kernel/security.py:72 (used for reset and Google) | none | 2 |
| Deactivate a user | Partial | "Remove" takes access to this company away at once. No deactivate or reactivate; the account's active flag is never set to false anywhere. | backend/helmos/modules/org/commands.py:143; backend/helmos/kernel/models.py:49; web/components/access-actions.tsx:114 | test_org.py test_add_and_remove_members | 2 |
| Roles | Partial | 9 to 11 pack roles, several per person, changed on screen. No screen to create or edit a role; only a raw settings call can. | packs/trading/roles.yaml:2; backend/helmos/modules/org/commands.py:115; web/components/access-actions.tsx:77 | test_org.py test_role_changes_need_an_admin_and_a_second_person_for_clashes | 2 |
| Segregation of duties | Partial | Nine clash rules flag people, roles and agents, and a finance head can accept a clash until a date. Gaps: salary advances are not covered, and a new company cannot add its first finance head. | packs/trading/controls.yaml:4, :56; packs/trading/approvals.yaml:125, :235; web/app/(app)/setup/access/page.tsx:83 | test_org.py test_access_review_flags_clashing_duties, test_accepting_a_clash_with_a_mitigating_control | 2 |
| Approval delegation during leave | *Missing* | Approvals go to anyone holding the role. No stand-in, dates or handover, and approved leave has no effect on approvals. | Searched delegat, out of office, stand-in; backend/helmos/kernel/inbox.py:64 | none | 5 |
| Several GSTINs per company | *Missing* | One GSTIN and one state per company. | backend/helmos/kernel/config.py:58 | none | 5 |
| Branches | *Missing* | No branch record. Warehouses, cost centres and profit centres exist but carry no GSTIN or invoice identity. | Searched branch in backend, web, packs; backend/helmos/kernel/config.py:178, :380 | none | 5 |
| Branch-wise numbering | *Missing* | One series per document type and year. Pattern accepts only number and year. | backend/helmos/kernel/numbering.py:24; packs/trading/numbering.yaml:3 | none | 5 |
| Branch-wise reports | *Missing* | Profit and loss by cost or profit centre exists; it is not by branch or GSTIN and has no balance sheet. | backend/helmos/modules/gl/controlling.py:464 | none (centres: test_controlling.py) | 5 |
| Import: template to download | *Missing* | No sample file for any import. | Searched template, sample, xlsx in web/ and backend/helmos/modules/conn | none | 3 |
| Import: preview | Partial | Tally import has a full preview. Bank statement import has none. | backend/helmos/api/routes.py:1075; web/app/(app)/banking/tally/page.tsx:236 | test_conn.py test_tally_preview_and_import | 3 |
| Import: row-level errors | Partial | Tally shows a problem beside each customer, item and ledger, and lists what it skipped. No other data import exists. | backend/helmos/modules/conn/commands.py:225, :338 | test_conn.py test_tally_preview_and_import | 3 |
| Import: undo | *Missing* | An import cannot be reversed as a whole, and the same file is then refused. | backend/helmos/modules/conn/commands.py:40; searched undo, rollback, revert | none | 3 |
| Import customers | Partial | From Tally only: name, GSTIN, state, address, email, with preview and duplicates skipped. No CSV and no undo. | backend/helmos/modules/conn/commands.py:225, :338; web/app/(app)/banking/tally/page.tsx:290 | test_conn.py test_tally_preview_and_import | 3 |
| Import suppliers | *Missing* | Creditor ledgers are read and left out, with a note saying they come "with purchasing". No such import exists. | backend/helmos/modules/conn/commands.py:196 | none | 3 |
| Import items | Partial | Brings name, unit, HSN and GST rate at a zero selling price. Items with no HSN are skipped. | backend/helmos/modules/conn/commands.py:338; backend/helmos/modules/conn/tally.py:173 | test_conn.py test_tally_preview_and_import | 3 |
| Import stock | Partial | Makes one draft opening receipt, first 200 items, one warehouse, no batches. The rest cannot follow because the file is then refused. | backend/helmos/modules/conn/commands.py:415, :342; backend/helmos/modules/conn/tally.py:265 | test_conn.py test_tally_preview_and_import | 3 |
| Import open invoices | *Missing* | Debtor balances are left out; the note says they "come in as open invoices", but nothing does that. | backend/helmos/modules/conn/commands.py:196 | none | 3 |
| Import open bills | *Missing* | Creditor balances are left out and nothing else brings them in. | backend/helmos/modules/conn/commands.py:196 | none | 3 |
| Import trial balance | Partial | One opening journal, balanced through "Opening balance". Leaves out debtors, creditors, GST and stock, so it is not a full trial balance. | backend/helmos/modules/conn/commands.py:196, :225 | test_conn.py test_tally_preview_and_import | 3 |
| Tally bill-wise open items | *Missing* | The reader takes only each ledger's opening total; it does not read bill allocations. | backend/helmos/modules/conn/tally.py:195; searched BILLALLOCATIONS, bill-wise | none | 3 |

### 4.2 Sales

4 Done, 13 Partial, 8 Missing.

| Requirement | Status | What is there, what is missing | Proof | Test | Phase |
| --- | --- | --- | --- | --- | ---: |
| Enquiry | *Missing* | No enquiry record, list or screen. An agent can read a pasted enquiry and draft a quote, but no screen starts it for real (only a shadow run). | Searched enquir, inquir, lead, crm in backend and web; `backend/helmos/agents/order_intake.py:157`; `web/components/agent-studio.tsx:102` | none (enquiry); agent eval suites only | 4 |
| Quote | Partial | Model, create, send, accept, reject commands and a read-only list and page. No create, send, accept or reject button. | `backend/helmos/modules/o2c/commands.py:366-498`; web/app/(app)/sales/[kind]/[id]/page.tsx `:91-148` has no quote action; `web/app/(app)/sales/page.tsx:187` | test_o2c_flow.py test_quote_to_order (backend only) | 2 |
| Order | Partial | Create, confirm, list, page and next-step card work. No screen to edit or cancel one, and a part-delivered order can never be closed. | `backend/helmos/modules/o2c/commands.py:522,571`; `web/components/new-sales-order.tsx:29`; `web/components/order-journey.tsx:22` | test_o2c_flow.py test_full_order_to_cash_cycle; e2e order-to-payment.spec.ts | 2 |
| Delivery | Partial | Created and posted from the order. No delivery page or list, no challan, and a posted delivery cannot be reversed. | `backend/helmos/modules/o2c/commands.py:624,678`; `web/components/sales-actions.tsx:148-156` | test_o2c_flow.py test_cannot_overdeliver_or_double_submit; e2e | 4 |
| Invoice | Partial | Made from an order, draft or posted, with freight. No invoice without an order, no cancel button, no print. | `backend/helmos/modules/o2c/commands.py:708,803`; `web/components/sales-actions.tsx:283` | test_o2c_flow.py test_full_order_to_cash_cycle; e2e | 2 |
| Receipt | Partial | Records money, TDS withheld, oldest first or a named invoice. A wrong or bounced receipt cannot be reversed. | `backend/helmos/modules/o2c/commands.py:902`; `web/components/record-payment.tsx:16` | test_o2c_flow.py test_full_order_to_cash_cycle; test_gst.py test_tds_on_receipt | 4 |
| Partial delivery | **Done** | Quantity per line can be reduced; order shows partly delivered; over-delivery refused. | `backend/helmos/modules/o2c/commands.py:624-705`; `web/components/sales-actions.tsx:117` | test_o2c_flow.py test_cannot_overdeliver_or_double_submit | 4 |
| Partial billing | Partial | Bills whatever was delivered and not yet billed, or the whole order. User cannot choose lines, quantity, percent or milestone. | `backend/helmos/modules/o2c/commands.py:712-735`; `backend/helmos/modules/o2c/schemas.py` CreateInvoice; `web/components/sales-actions.tsx:263` | none for two bills on one order; test_o2c_journey.py test_an_order_billed_first_still_has_goods_to_send covers bill-first | 4 |
| Advances | **Done** | Receipt kept on account, applied later, refunded. No proforma or receipt voucher; no link from the advance to an order. | `backend/helmos/modules/o2c/commands.py:935`; `backend/helmos/modules/o2c/notes.py:428`; web/app/(app)/sales/[kind]/[id]/page.tsx `:530`; `web/components/record-payment.tsx:67` | test_o2c_notes.py test_advance_on_account_then_cleared_against_an_invoice; test_india_compliance.py test_refund_an_advance_needs_a_finance_head_above_the_limit | 4 |
| Returns | Partial | Return through a credit note puts stock back at cost. Batch goods are refused, and some full returns are refused by paise rounding (I re-worked one by hand: 7 at Rs 45.50 less 5%). | `backend/helmos/modules/o2c/notes.py:148-159,226`; `web/components/sales-actions.tsx:427` | test_o2c_notes.py test_return_credit_note_reverses_sale_and_takes_stock_back_at_cost | 4 |
| Credit notes | **Done** | Create, post, apply, cancel draft; approval above Rs 50,000; GST deadline check; page with accounting entries. | `backend/helmos/modules/o2c/notes.py:103,271,327`; web/app/(app)/sales/[kind]/[id]/page.tsx `:93-122,143` | test_o2c_notes.py test_price_credit_note_moves_no_stock | 4 |
| Price lists by customer group | *Missing* | One price per item. Customer "segment" is a label only; nothing prices by it. | `backend/helmos/modules/o2c/models.py` Item.rate, `backend/helmos/modules/o2c/commands.py:104`; searched price_list, pricelist | none | 4 |
| Price lists by date | *Missing* | Changing the item price overwrites it. No validity dates, no history table. | `backend/helmos/modules/o2c/commands.py:336-349`; searched valid_from, price_list | none | 4 |
| Quantity breaks | *Missing* | Nothing. | Searched quantity break, qty_break, slab in o2c, packs, web | none | 4 |
| Discount limits with approval | Partial | Approval above 10% (retail 5%) only when sending a quote, which has no screen. Sales orders, which do have a discount box, are never checked. | `packs/trading/approvals.yaml:20`; `backend/helmos/modules/o2c/commands.py:555-568`; `web/components/new-sales-order.tsx:118` | test_o2c_flow.py test_quote_to_order (quotes only) | 4 |
| Multiple addresses | *Missing* | One free-text billing address. No delivery address, so place of supply is always the customer's own state. | `backend/helmos/modules/o2c/models.py:28`; `backend/helmos/modules/o2c/commands.py:536`; searched ship_to, shipping_address | none | 4 |
| Multiple contacts | *Missing* | One email and one phone per customer. | `backend/helmos/modules/o2c/models.py:18-36`; searched contacts, contact_person | none | 4 |
| Payment terms | Partial | Days per customer set the due date. Cannot be set per order or invoice; no split, milestone, or early-payment terms. | `backend/helmos/modules/o2c/models.py:30`; `web/components/master-actions.tsx:160` | test_o2c_flow.py test_ageing_buckets (15-day terms) | 4 |
| Salesperson | Partial | Only an optional free-text customer field in two packs. Not on orders or invoices, not in the customer form, no report. | `packs/trading/fields.yaml:9`; `web/components/master-actions.tsx:101-127` never sends `extra` | none | 4 |
| Customer statement | *Missing* | Customer page lists open invoices and credits only. No dated ledger with opening and closing balance, no send or print. | Searched "statement of account", customer statement; web/app/(app)/sales/[kind]/[id]/page.tsx `:493`; `backend/helmos/modules/o2c/queries.py:136` | none | 4 |
| Customer ageing | **Done** | Five buckets per customer on Today, clickable. Always as of today; unapplied advances not netted; no export. | `backend/helmos/modules/o2c/queries.py:466`; `backend/helmos/api/routes.py:262`; `web/app/(app)/today/page.tsx:103,233` | test_o2c_flow.py test_ageing_buckets | 4 |
| Reminders | Partial | Agent drafts a reminder; a person approves it in the Inbox. It only creates a "queued" row; nothing sends it. No manual reminder button. | `backend/helmos/modules/o2c/commands.py:1009-1046`; `backend/helmos/agents/collections.py:38`; `backend/helmos/kernel/models.py:223` | test_agents.py test_collections_drafts_reminder_and_respects_cooldown (checks the row, not sending) | 2 |
| Credit limit | Partial | Checked when an order is confirmed. The form says empty means no credit, but empty means no limit. No screen to change it later. | `backend/helmos/modules/o2c/commands.py:278,555`; `web/components/master-actions.tsx:170,183` | test_o2c_flow.py test_credit_limit_rule | 4 |
| Credit hold | Partial | Hold blocks order confirmation via approval. Only an agent suggestion can set it; no screen to set or release it. Ignored in the services pack. | `backend/helmos/modules/o2c/commands.py:306`; `packs/services/approvals.yaml:7-11` has no hold rule; `web/lib/api.ts` has no set_credit_hold | test_agents.py test_credit_guard_suggests_hold_for_long_overdue (suggestion only) | 4 |
| Recurring invoices | *Missing* | Only recurring journals exist in the ledger. | `backend/helmos/modules/gl/recurring.py`; searched recurring in o2c | none | 4 |

### 4.3 Purchasing

6 Done, 6 Partial, 5 Missing.

| Requirement | Status | What is there, what is missing | Proof | Test | Phase |
| --- | --- | --- | --- | --- | ---: |
| Purchase request | *Missing* | No request document. A reorder agent drafts a purchase order straight away. | Searched requisition, purchase request; `backend/helmos/agents/stock_agents.py` | none | 4 |
| Supplier quotes | *Missing* | Nothing to ask for or store supplier prices. | Searched rfq, supplier quote | none | 4 |
| Quote comparison | *Missing* | Nothing. | Searched compare, rfq in p2p and web purchase screens | none | 4 |
| Purchase order | Partial | Draft, submit with approval, close and cancel work. It never reaches the supplier though the screen says "placed with", and it cannot be printed or edited. | `backend/helmos/modules/p2p/commands.py:241,320,339,352`; `web/components/buy-actions.tsx:510`; `web/app/(app)/buy/orders/[id]/page.tsx:67` | test_p2p.py test_order_receive_bill_pay; cancel and close have none | 2 |
| Goods receipt | Partial | Partial receipt, over-receipt refused, inspection. The screen has no batch field, so batch-tracked items cannot be received. No reversal; no receipt page. | `backend/helmos/modules/p2p/commands.py:406`; `web/components/buy-actions.tsx:522-640`; `backend/helmos/modules/inv/commands.py:146` | test_p2p.py test_order_receive_bill_pay | 4 |
| Supplier bill | **Done** | Draft, match, submit, cancel with reversal; order, item, expense and freight lines; TDS and reverse charge. | `backend/helmos/modules/p2p/commands.py:700,900,1016`; `web/app/(app)/buy/bills/[id]/page.tsx` | test_p2p.py test_order_receive_bill_pay, test_cancel_bill_reverses_and_reopens_the_order | 4 |
| Supplier payment | Partial | Records money already paid. A wrong or failed payment cannot be reversed. | `backend/helmos/modules/p2p/commands.py:1080,1153`; `web/components/buy-actions.tsx:1248` | test_p2p.py test_order_receive_bill_pay | 4 |
| Three-way match | **Done** | Checks quantity, price, GST rate, lines not ordered and stated total; rechecked at submit; mismatches need a finance head. | `backend/helmos/modules/p2p/commands.py:545-620,885`; `web/app/(app)/buy/bills/[id]/page.tsx` MatchCard | test_p2p.py test_price_over_tolerance_waits_for_finance_head | 4 |
| Match tolerances | Partial | Price 2% and receipt quantity 0%, per company settings. No screen shows or changes them; no rupee tolerance or per-item value. | `packs/trading/purchasing.yaml:8-9`; `backend/helmos/modules/p2p/commands.py:434,548`; searched tolerance in web (none) | test_p2p.py test_price_over_tolerance_waits_for_finance_head | 4 |
| Supplier advances | **Done** | Advance on account, set against bills, refund received. Not tied to an order and no TDS taken on it. | `backend/helmos/modules/p2p/commands.py:1168`; `backend/helmos/modules/p2p/notes.py:546`; `web/components/buy-actions.tsx:1332` | test_p2p_returns.py test_price_debit_note_and_an_advance_set_against_a_bill | 4 |
| Purchase returns | **Done** | Before or after billing, with automatic debit note, GST reversal and return page. | `backend/helmos/modules/p2p/notes.py:305`; `web/components/buy-notes.tsx:41`; `web/app/(app)/buy/returns/[id]/page.tsx` | test_p2p_returns.py test_return_before_billing_clears_goods_received_not_invoiced, test_return_after_billing_raises_a_debit_note_on_the_bill | 4 |
| Landed cost | **Done** | Freight bill line spread over one receipt by value; sold part goes to cost of sales. No split by weight or quantity, or across receipts. | `backend/helmos/modules/p2p/commands.py:637`; `web/components/buy-actions.tsx:994`; `web/app/(app)/buy/bills/[id]/page.tsx` LandedCard | test_p2p_returns.py test_landed_cost_goes_to_stock_on_hand_and_the_rest_to_cost_of_sales | 4 |
| Expense claims | *Missing* | No claim, bill photo, approval or repayment to staff. Project expenses only record money the company already paid. | `backend/helmos/modules/proj/commands.py` record_expense; searched claim, reimburse | none for claims | 4 |
| MSME due-date tracking | Partial | 45-day due date, warning list and agent flag work. Flag can be set only when adding a supplier (no edit screen); no 15-day rule or interest. | `backend/helmos/modules/p2p/service.py:97`; `web/app/(app)/buy/page.tsx:122,273`; `web/lib/api.ts` has no update_supplier | test_p2p.py test_msme_bill_is_due_within_45_days, test_payables_watch_proposes_a_run_and_flags_msme | 4 |
| Payment run with approval | Partial | Picks due bills, one payment per supplier, finance head above Rs 1 lakh. It ignores advances and open debit notes, so a supplier can be paid twice for that part. | backend/helmos/modules/p2p/commands.py:1231; packs/trading/approvals.yaml:190; web/components/buy-actions.tsx:1346 | test_p2p.py test_pay_bills_needs_bank_details_and_holds_after_a_change | 4 |
| Bank upload file | *Missing* | Screen tells the user to send the money from the bank by hand. | `web/components/buy-actions.tsx:1397`; searched bank file, nach, h2h, neft file | none | 4 |
| Supplier bank change needs a second person | **Done** | The rule can no longer be switched off or removed by one admin, whichever way the setting is changed. | packs/trading/approvals.yaml; backend/helmos/modules/setup/commands.py | test_privacy.py test_the_guard_itself_cannot_be_removed | 1 |

### 4.4 Inventory

4 Done, 5 Partial, 8 Missing.

| Requirement | Status | What is there, what is missing | Proof | Test | Phase |
| --- | --- | --- | --- | --- | ---: |
| Warehouses | Partial | Table, create and update commands, list route, pickers. No screen creates, renames or closes one; only free text in Setup can add some. | backend/helmos/modules/inv/commands.py:56,68; web/app/(app)/setup/organisation/page.tsx:134; backend/helmos/modules/setup/commands.py:94 | test_inv.py test_transfer_moves_stock_at_cost_without_touching_the_books (command only) | 2 |
| Bins | *Missing* | StockBin is only the balance of one item in one warehouse. No rack, shelf or location anywhere. | backend/helmos/modules/inv/models.py:129; searched "bin location", "storage bin" in backend, packs, web | none | 4 |
| Units with conversion | *Missing* | No factor such as 1 box = 12 pieces on items, purchase lines or sales lines. | searched uom_conv, conversion_factor, unit_conversion in backend, packs, web | none | 4 |
| Item variants | *Missing* | No size, colour or parent item. Every variation must be a separate product. | backend/helmos/modules/o2c/models.py:38-58; searched "variant", "variant_of" | none | 4 |
| Batch | Partial | Engine, stock-entry form and batch list work. No screen switches batch tracking on, and the goods-receipt form has no batch box. | backend/helmos/modules/inv/service.py:225; web/components/quality-actions.tsx:400-407; web/components/buy-actions.tsx:554-562 | test_inv.py test_batches_need_numbers_and_ship_earliest_expiry_first | 4 |
| Serial number | *Missing* | Stock has no serials. The only serial field is on fixed assets. | backend/helmos/modules/gl/models.py:69; searched "serial" in backend/helmos/modules/inv, mfg, o2c, p2p | none | 4 |
| Expiry | Partial | Earliest expiry leaves first, expired stock cannot ship, alerts and list exist. Works only for batch items, which no screen can set up. | backend/helmos/modules/inv/service.py:124,283,363; web/app/(app)/stock/batches/page.tsx:33 | test_inv.py test_shelf_life_sets_expiry_and_expired_stock_does_not_ship | 4 |
| Barcode scan | *Missing* | No barcode field, scanner input or camera screen. | searched barcode, "qr code", ean in backend, packs, web | none | 4 |
| Barcode labels | *Missing* | No label layout or print. | searched barcode, label print, window.print (only web/components/books.tsx:258) | none | 4 |
| Reservation | *Missing* | Sales orders and work orders hold no stock. "Free" only means not in inspection and not blocked. | backend/helmos/modules/inv/queries.py:141; backend/helmos/modules/o2c/commands.py:579-585; searched "reserv" | none | 4 |
| Transfer with in-transit stock | Partial | Transfers work and move cost correctly. Goods arrive the instant they leave: no dispatch, receive or in-transit balance. | backend/helmos/modules/inv/commands.py:350-381; backend/helmos/modules/inv/models.py:62; backend/helmos/api/routes.py:536; web/components/new-stock-entry.tsx:140 | test_inv.py test_transfer_moves_stock_at_cost_without_touching_the_books | 4 |
| Stock counts | Partial | Open, enter, post, cancel, screens and differences work. A count fails to post if a differing item moved on a later date. No blind count. | backend/helmos/modules/inv/quality.py:236,308,364,387; web/app/(app)/stock/counts/[id]/page.tsx:116 | test_inv_quality.py test_physical_count_posts_differences_against_the_frozen_book (same-day movement only) | 4 |
| Reorder levels | **Done** | Set level, quantity and lead time on the item page; Low badge; agent drafts a transfer or purchase order. One level per item, not per warehouse. | web/components/quality-actions.tsx:436; backend/helmos/modules/inv/queries.py:80; backend/helmos/agents/stock_agents.py:75 | test_inv.py test_reorder_and_expiry_agents_draft_but_do_not_submit | 4 |
| Quality inspection | **Done** | Incoming purchases only: hold, accept, reject, scrap, return. No finished-goods inspection, no saved check templates. | backend/helmos/modules/inv/quality.py:63,149; backend/helmos/api/routes.py:555; web/app/(app)/stock/inspections/[id]/page.tsx:51 | test_inv_quality.py test_inspected_receipt_waits_in_quality_then_splits_on_the_decision | 4 |
| Valuation | **Done** | Moving average or FIFO, one method for the whole company, shown on Stock and checked against the books. Method changes only through Setup text. | backend/helmos/modules/inv/service.py:386-401; backend/helmos/api/routes.py:627; web/app/(app)/stock/page.tsx:81,86 | test_inv.py test_moving_average_cost_of_goods_sold; test_fifo_takes_the_oldest_lot_first | 4 |
| Stock ageing | **Done** | Buckets by receipt date, value per bucket, warehouse filter, CSV and print. | backend/helmos/modules/inv/queries.py:856; backend/helmos/api/routes.py:604; web/app/(app)/stock/reports/page.tsx:174 | test_inv_quality.py test_stock_statement_and_ageing_agree_with_the_stock_value | 4 |
| Slow-moving stock | *Missing* | No slow or non-moving report. Nearest are ageing and "days of cover", which shows a dash when nothing sold. | backend/helmos/modules/inv/queries.py:165; searched slow, "non moving", "dead stock" | none | 4 |

### 4.5 Manufacturing

2 Done, 6 Partial, 3 Missing.

| Requirement | Status | What is there, what is missing | Proof | Test | Phase |
| --- | --- | --- | --- | --- | ---: |
| Multi-level BOM | Partial | Cost rolls up through components' own BOMs and shows as a tree. Planning does not raise work orders for sub-assemblies. | backend/helmos/modules/mfg/service.py:218-253; backend/helmos/modules/mfg/queries.py:715-737; web/app/(app)/make/boms/[code]/page.tsx:103 | cycle only: test_mfg.py test_bom_refuses_a_cycle_and_itself; no multi-level cost test | 6 |
| BOM versions | Partial | Several BOMs per item, one default, retire or reactivate. No version number, valid-from date, copy, compare or component edit. | backend/helmos/modules/mfg/models.py:31-45; backend/helmos/modules/mfg/commands.py:155; web/app/(app)/make/boms/[code]/page.tsx:65-79 | none for set_bom_status | 6 |
| Routing | Partial | Steps, work centres and hours work. Adding a routing zeroes the labour cost of older open orders, and scrapped units do not use up their material. | backend/helmos/modules/mfg/routing.py:138, :145, :214; backend/helmos/modules/mfg/commands.py:482 | test_routing.py test_confirmations_charge_hours_to_wip_and_flow_through_operations | 6 |
| Work centres | **Done** | Add, edit, switch off, hourly rates, weekly load against capacity, and a queue. No holiday calendar or shifts. | backend/helmos/modules/mfg/routing.py:54,78; backend/helmos/api/routes.py:690-704; web/app/(app)/make/work-centres/page.tsx:22 | test_routing.py test_work_centre_master_and_routing_changes; test_capacity_and_queue | 6 |
| Material planning | Partial | One-level "To make" and "Short for production" lists. Ignores part-delivered orders and purchase orders on the way; cannot raise a purchase order. | backend/helmos/modules/mfg/queries.py:623-741; web/app/(app)/make/page.tsx:199-310 | test_mfg.py test_plan_suggests_making_for_open_orders | 6 |
| Work orders | **Done** | Draft, release, issue, return, finish, close, cancel, all on screen. The form cannot set start date, warehouses or sales order; no edit after saving. | backend/helmos/modules/mfg/commands.py:181,256,352,434,538; web/app/(app)/make/work-orders/[id]/page.tsx:57-66; web/components/make-actions.tsx:157-165 | test_mfg.py test_work_order_full_cycle_keeps_books_and_wip_square | 6 |
| Subcontracting (job work) | *Missing* | No material sent to a job worker, no job-work challan, no stock at a vendor, no ITC-04. | searched subcontract, "job work", jobwork, ITC-04; only a setup keyword at backend/helmos/modules/setup/describe.py:43 | none | 6 |
| Scrap | Partial | Scrap percent on BOM lines; scrapped quantity and reason on routed steps. Unrouted orders cannot record it; scrap never becomes saleable stock. | backend/helmos/modules/mfg/models.py:57,132; backend/helmos/modules/mfg/routing.py:220-222,287; web/components/routing.tsx:521 | test_routing.py test_confirmations_charge_hours_to_wip_and_flow_through_operations | 6 |
| By-products | *Missing* | A BOM and a work order have exactly one output. | backend/helmos/modules/mfg/models.py:36-37,109; searched by-product, co-product | none | 6 |
| Rework | *Missing* | No rework order, step or status. Rejected units can only be reported as scrap. | backend/helmos/modules/mfg/schemas.py:119-138; searched rework | none | 6 |
| Actual versus standard cost | Partial | Each work order compares actual with the cost planned when raised, by quantity, price and efficiency. No fixed standard cost per item, no report across orders. | backend/helmos/modules/mfg/queries.py:373-458; web/app/(app)/make/work-orders/[id]/page.tsx:159 | test_routing.py test_cost_comparison_splits_quantity_price_and_efficiency | 6 |

### 4.6 Finance

9 Done, 6 Partial, 8 Missing.

| Requirement | Status | What is there, what is missing | Proof | Test | Phase |
| --- | --- | --- | --- | --- | ---: |
| Chart of accounts | Partial | Pack chart, new accounts and balances work. The command to rename or switch off an account has no screen. | backend/helmos/modules/gl/commands.py:115; grep "gl.update_account" in W: no hits | test_gl.py test_create_and_switch_off_accounts | 2 |
| Journals | **Done** | Balanced entry, approval over Rs 1 lakh or GST accounts, reversal, accrual auto-reverse date. | backend/helmos/modules/gl/commands.py:163, 208; web/components/new-journal.tsx | test_gl.py test_manual_journal_guards | 5 |
| Recurring entries | **Done** | Monthly, quarterly, yearly, pause, end, auto-reverse, catch-up. | backend/helmos/modules/gl/recurring.py:75, 208; web/app/(app)/books/_components/recurring.tsx | test_assets.py test_recurring_journal_catches_up_and_ends | 5 |
| Cost centres | **Done** | Tree, on income and expense lines only, P&L by centre. | backend/helmos/modules/gl/controlling.py:171; web/app/(app)/books/_components/centres.tsx | test_controlling.py test_create_switch_off_and_hierarchy | 5 |
| Budgets | **Done** | Versions, maker-checker approval, budget against actual. Warns only, does not block spending. | backend/helmos/modules/gl/controlling.py:254, 351; web/app/(app)/books/_components/budgets.tsx | test_controlling.py test_budget_versions_and_maker_checker | 5 |
| Fixed assets | **Done** | Register, capitalise, SLM and WDV monthly runs, disposal. No income-tax block depreciation. | backend/helmos/modules/gl/assets.py:227, 287, 364; web/app/(app)/books/assets/[id]/page.tsx | test_assets.py test_disposal_books_depreciation_to_the_day_and_the_gain_or_loss | 5 |
| Period lock | **Done** | Every ledger write goes through one function that checks it. Application only, no database trigger. | backend/helmos/modules/ledger/service.py:58, 127; web/app/(app)/books/_components/close.tsx | test_gl.py test_locked_period_refuses_postings_and_reopen_needs_admin | 5 |
| Year-end close | *Missing* | No closing entry to retained earnings, no year close step. Balance sheet shows all years' profit as one "surplus" line. | searched year_end, close_year, retained in the backend; backend/helmos/modules/gl/queries.py:230 | none | 5 |
| Bank reconciliation | Partial | CSV import, auto and manual match, reconciliation statement. Older uncleared items are left out, so it will not tie month after month. | backend/helmos/modules/conn/service.py:218-225; web/components/banking.tsx | test_conn.py test_import_match_and_reconcile | 5 |
| Cheques | *Missing* | "cheque" is only a payment mode with a reference. No register, post-dated, clearing, bounce or printing. | searched cheque, bounce, pdc in the backend and web; backend/helmos/modules/o2c/schemas.py:299 | none | 5 |
| Petty cash | *Missing* | One "Cash in hand" account and a cash mode. No float, voucher, top-up or count. | searched petty, imprest in the backend, web, packs; packs/trading/coa.yaml:5 | none | 5 |
| Loans | *Missing* | No loan account in packs, schedule, interest or EMI. Only staff advances. | searched loan, borrow in the backend, packs | none | 5 |
| Inter-branch entries | *Missing* | No branch model. One GSTIN and one state per company. | searched branch in the backend; backend/helmos/kernel/config.py:59-63 | none | 5 |
| Foreign currency | *Missing* | Only a `currency: INR` label. No rate, foreign amount or currency on a document. | searched exchange_rate, forex, currency in the backend; backend/helmos/kernel/config.py:63 | none | 5 |
| Exchange gain or loss | *Missing* | No account, no revaluation. | searched, nothing found; packs/trading/coa.yaml | none | 5 |
| Profit and loss | **Done** | Any period against the period before, CSV. Plain account list, no gross profit line. | backend/helmos/modules/gl/queries.py:204; web/app/(app)/books/_components/statements.tsx | test_gl.py test_profit_and_loss_and_balance_sheet_agree | 5 |
| Balance sheet | **Done** | As of any date, balanced check, CSV. Not in Schedule III format. | backend/helmos/modules/gl/queries.py:230; web/app/(app)/books/_components/statements.tsx | test_gl.py test_profit_and_loss_and_balance_sheet_agree | 5 |
| Trial balance | **Done** | As of a date, closing balances only. No opening, movement, closing columns. | backend/helmos/modules/ledger/service.py:191; backend/helmos/api/routes.py:279 | test_kernel.py test_ledger_rejects_unbalanced | 5 |
| Cash flow | *Missing* | Only month-end cash and "months of cover" on Today. | searched cash_flow, cash flow in the backend, web; backend/helmos/modules/gl/queries.py:449 | none | 5 |
| Ledgers | Partial | Opening, lines, running and closing balance. Above 1,000 lines the closing balance is wrong. No customer or supplier ledger. | backend/helmos/modules/gl/queries.py:55; web/app/(app)/books/accounts/[code]/page.tsx | test_gl.py test_account_ledger_has_running_balance | 5 |
| Day book | Partial | Journal list with dates can serve as one. No day totals, no line detail, cut at 1,000 entries without a message. | web/app/(app)/books/_components/journals.tsx:12; backend/helmos/modules/gl/queries.py:116 | none | 5 |
| Ageing | Partial | Receivables by customer works. Payables show only totals by age, with no list per supplier. | backend/helmos/modules/p2p/queries.py:458; web/app/(app)/buy/page.tsx:135 | none found for buckets | 5 |
| Every figure drills down to its source document | Partial | Report to ledger to journal works. The journal links onward only for invoices, GST payments, assets, recurring. Bills, receipts, payments, notes, stock, payroll do not. | web/components/books.tsx:59-67; web/app/(app)/books/journals/[id]/page.tsx:30 | none | 5 |

### 4.7 GST and TDS

2 Done, 15 Partial, 11 Missing.

| Requirement | Status | What is there, what is missing | Proof | Test | Phase |
| --- | --- | --- | --- | --- | ---: |
| Place of supply | Partial | Always the customer's own state. No bill-to and ship-to, no per-sale state for walk-ins, no overseas customer. | backend/helmos/modules/o2c/commands.py:379, 536, 777 | test_o2c_flow.py test_inter_state_uses_igst | 5 |
| CGST, SGST, IGST split | **Done** | Intra or inter by place of supply, per line, half and half. | backend/helmos/modules/o2c/gst.py:94; web/components/new-sales-order.tsx:63 | test_kernel.py test_gst_totals_reconcile | 5 |
| Cess | Partial | Can be typed in the purchase register and read from 2B. None on sales or supplier bills; returns export 0. | backend/helmos/modules/gst/queries.py:282, 393, 443; web/components/gst-actions.tsx:277 | none | 5 |
| Exempt | *Missing* | No exempt flag. A 0% line is shown as "Exempt or nil". | web/components/master-actions.tsx:278 | none | 5 |
| Nil-rated | Partial | 0% rate allowed and goes to GSTR-3B 3.1(c). GSTR-1 has no nil/exempt table. | backend/helmos/modules/gst/queries.py:701, 428-450 | none | 5 |
| Reverse charge | Partial | On purchases: liability, credit, cash payment, 3B. No self-invoice or payment voucher, none on sales. | backend/helmos/modules/p2p/commands.py:843-850, 953; web/components/buy-actions.tsx | test_india_compliance.py test_reverse_charge_tax_is_paid_in_cash_not_from_credit | 5 |
| Exports | *Missing* | No LUT, with or without payment, shipping bill, or GSTR-1 table 6A. 3B zero-rated is hard-coded to 0. | searched export, lut, zero_rated in the backend; backend/helmos/modules/gst/queries.py:830 | none | 5 |
| SEZ | *Missing* | No SEZ flag. An SEZ buyer in the same state would wrongly get CGST and SGST. | searched sez in the backend, web, packs: no hits | none | 5 |
| Composition | *Missing* | No composition mode for the company (bill of supply, CMP-08) or for suppliers. | searched composition, cmp in the backend, web, packs: no hits | none | 5 |
| E-invoice | Partial | **Sandbox only.** Schema JSON, checks, cancel within 24 hours, credit and debit notes. No live connection and no turnover test. | backend/helmos/modules/gst/commands.py:109; backend/helmos/modules/gst/einvoice.py:146 | test_gst.py test_einvoice_prepare_and_generate | 7 |
| E-way bill | Partial | **Sandbox only.** Part A and B, vehicle change, extend, cancel. Sales invoices only. Switching the setting to live still makes fake numbers and hides the Sandbox label. | backend/helmos/modules/gst/eway.py:186, 88-146 | test_india_compliance.py test_eway_bill_with_vehicle_runs_and_blocks_invoice_cancel | 7 |
| GSTR-1 | Partial | B2B, B2CL, B2CS, CDNR, CDNUR, HSN, documents, JSON, ledger check. Missing exports, SEZ, nil/exempt, advances, amendments, quarterly (QRMP). No filing. | backend/helmos/modules/gst/queries.py:186; web/app/(app)/gst/gstr1/page.tsx | test_gst.py test_gstr1 | 5 |
| GSTR-3B | Partial | Main tables, set-off and JSON. After a GST payment is reversed it still shows paid. IGST credit is not used in the cheapest order, so a company can pay cash it does not owe (I ran the set-off code to confirm). | backend/helmos/modules/gst/queries.py:669, 760; web/app/(app)/gst/gstr3b/page.tsx | test_india_compliance.py test_gstr3b_nets_credit_notes_and_lists_unregistered_inter_state | 5 |
| GSTR-2B matching | Partial | JSON import, match, probable, mismatch, resolve, credit at risk. Reads only B2B, not credit notes (CDNR), amendments, imports. | backend/helmos/modules/gst/commands.py:346, 427; backend/helmos/modules/gst/recon.py:81 | test_gst.py test_gstr2b_reconciliation | 5 |
| GSTR-9 data | *Missing* | No annual return or yearly table. | searched gstr9, gstr-9, annual return in the backend, web | none | 5 |
| ITC register | Partial | Purchase register with eligibility and 2B status; bills post to it. No claimed, reversed, reclaimed or 180-day tracking; 2B gaps do not limit the claim. | backend/helmos/modules/gst/queries.py:538; backend/helmos/modules/p2p/commands.py:981 | test_gst.py test_register_validation | 5 |
| TDS on supplier bills | Partial | Section, thresholds, catch-up, no-PAN rate, deposit with challan. None on advances, no certificates. | backend/helmos/modules/p2p/service.py:148; backend/helmos/modules/p2p/commands.py:1294 | test_p2p.py test_tds_catches_up_when_the_year_crosses_the_limit | 5 |
| TDS deducted by customers | **Done** | Recorded on receipts, by quarter, customer and ledger. No 26AS match. | backend/helmos/modules/o2c/commands.py:909; web/app/(app)/gst/tds/page.tsx | test_gst.py test_tds_on_receipt | 5 |
| TCS | *Missing* | Only an acronym in a formatter. | searched tcs, 206c in the backend, web, packs; web/lib/format.ts:84 | none | 5 |
| 24Q data | *Missing* | Payroll TDS is computed and paid, but no quarterly statement or file. | searched 24q, form 138 in the backend, web: no hits | none | 5 |
| 26Q data | *Missing* | Month totals by section only. No deductee rows with PAN, challan, BSR code, or a company TAN field. | searched 26q, form 140, tan in the backend, web; backend/helmos/modules/p2p/queries.py:526 | none | 5 |
| Live providers behind an adapter | *Missing* | Sandbox logic is written straight into the commands. No interface or provider class. | backend/helmos/modules/gst/commands.py:129-143; backend/helmos/modules/gst/eway.py:74 | none | 7 |
| Sandbox and live modes | Partial | A `mode` setting exists. Live IRN is refused. Live e-way is not refused and makes fake numbers. | backend/helmos/kernel/config.py:76, 85; backend/helmos/modules/gst/commands.py:113 | none for live | 7 |
| Live needs approval and credentials | *Missing* | No credential store, no approval rule for changing the mode. | searched client_id, gsp, credential in backend/helmos/modules/gst; packs/trading/approvals.yaml | none | 7 |
| Rates as dated configuration | Partial | GST, TDS and payroll rates sit in pack files, not code, but with no effective dates. A change applies to old months too. The web forms still list the old 12% and 28% and lack 40%. | packs/trading/gst.yaml:5; packs/trading/purchasing.yaml:12-20; packs/trading/hr.yaml:9-57; web/components/master-actions.tsx:17 | none for dates | 5 |
| Thresholds as dated configuration | Partial | E-way and TDS limits are undated settings. The e-invoice turnover limit is not checked at all. | backend/helmos/kernel/config.py:75, :87; packs/trading/gst.yaml:11 | none for dates | 5 |
| Due dates as dated configuration | Partial | GSTR-1 11th, GSTR-3B 20th, TDS 7th in config, undated. 30 April and 30 November are in code. | backend/helmos/kernel/config.py:103; backend/helmos/modules/p2p/service.py:121; backend/helmos/modules/o2c/notes.py:59 | test_gst.py test_returns | 5 |
| Official source link and date recorded | *Missing* | Comments say "public rules for 2025-26". No link or date field anywhere. | searched cbic, gst.gov, incometax, source_url in the backend, packs: no hits | none | 5 |

### 4.8 People and payroll

2 Done, 6 Partial, 13 Missing.

| Requirement | Status | What is there, what is missing | Proof | Test | Phase |
| --- | --- | --- | --- | --- | ---: |
| Employee records | Partial | Add, list, view, exit. After adding, only the cost centre can be edited on screen. No bank account, phone, birth date or address. | backend/helmos/modules/hr/models.py:27; web/components/hr-actions.tsx:50; web/components/people-actions.tsx:92 | test_org.py test_names_for_screens_and_audit_wording | 6 |
| Employee documents | *Missing* | No file storage for people. | Searched document, attachment, upload in modules/hr and web people screens | none | 6 |
| Attendance | *Missing* | Payable days come from joining, leaving and unpaid leave only. | Searched attendance: one placeholder text (web/components/people-actions.tsx:850) | none | 6 |
| Shifts | *Missing* | None. | Searched shift in backend, web, packs | none | 6 |
| Holidays | *Missing* | No holiday calendar. Leave counts every calendar day. | Searched holiday: search keywords only (web/components/palette.tsx:85); backend/helmos/modules/hr/service.py:179 | none | 6 |
| Leave | Partial | Request, approve, reject, withdraw, yearly balances, unpaid leave cuts pay. No carry-forward, weekend or holiday skipping, or employee login to apply. | backend/helmos/modules/hr/commands.py:284, :346; web/app/(app)/people/leave/page.tsx:48 | test_hr.py test_leave_rules | 6 |
| Overtime | *Missing* | None; no one-off earnings of any kind (bonus, arrears, incentive). | Searched overtime, bonus, arrear; backend/helmos/modules/hr/models.py:127 | none | 6 |
| Loans | **Done** | One open advance or loan per person, recovered by monthly instalment. No interest. | backend/helmos/modules/hr/commands.py:673; web/components/hr-actions.tsx:88; web/app/(app)/people/advances/page.tsx | test_hr_depth.py test_advance_is_recovered_by_instalments_and_cancel_puts_it_back | 6 |
| Reimbursements | *Missing* | No employee claims. Project expenses can name an employee but post straight from bank or cash. | Searched reimburs, claim; backend/helmos/modules/proj/commands.py:468 | none | 6 |
| Payroll: PF | **Done** | Calculated, posted, shown and tested. No ECR file for the PF portal; see rules a CA must check. | backend/helmos/modules/hr/service.py:382; web/app/(app)/people/payroll/[id]/page.tsx:188 | test_hr.py test_payroll_arithmetic_and_postings | 6 |
| Payroll: ESI | Partial | Calculated and posted. Stops the month pay passes 21,000 instead of running to the end of the contribution period. No ESIC file. | backend/helmos/modules/hr/service.py:382; packs/trading/hr.yaml:18 | test_hr.py test_payroll_arithmetic_and_postings | 6 |
| Payroll: professional tax | Partial | Maharashtra, Karnataka, Gujarat and Telangana only. Other states deduct nothing, with a note only when the employee is added. | packs/trading/hr.yaml:23; backend/helmos/modules/hr/service.py:244 | test_hr.py test_professional_tax_slabs | 6 |
| Payroll: TDS | Partial | Right for a steady full year. Wrong for joiners mid-year and leavers: Rs 1.5 lakh a month from October deducts zero. No earlier pay, old regime, surcharge or no-PAN rate. | backend/helmos/modules/hr/service.py:257, :298 | test_hr.py test_tax_projection_rebate_and_marginal_relief | 6 |
| Payslip PDF | *Missing* | Employee page lists monthly totals. No payslip view, print or PDF, and no employee can open it. | web/app/(app)/people/employees/[code]/page.tsx:290; searched pdf, reportlab, weasyprint | none | 2 |
| Salary bank file | *Missing* | "Record paid" only books the payment. Employees have no bank account field to pay to. | backend/helmos/modules/hr/commands.py:553; backend/helmos/modules/hr/models.py:27 | none | 6 |
| Full and final settlement | Partial | Leave encashment, gratuity, notice pay and advance recovery, posted and paid. No tax is worked out on the settlement. | backend/helmos/modules/hr/service.py:526; backend/helmos/modules/hr/commands.py:798; web/components/hr-actions.tsx:285 | test_hr_depth.py test_full_and_final_settlement | 6 |
| Form 16 data | *Missing* | No yearly tax statement, 24Q data or export. | Searched form 16, 24Q, 130 | none | 6 |
| Self-service: own profile | *Missing* | No employee role. A login is linked to an employee only by matching email, and only for timesheets. | backend/helmos/modules/proj/service.py:75; packs/trading/roles.yaml:2 | none | 6 |
| Self-service: own payslips | *Missing* | Payslips need the right to see everyone's pay. | backend/helmos/api/routes.py:226, :741 | none | 6 |
| Self-service: own leave | *Missing* | Applying needs `hr.request_leave`, held only by admin, finance head and HR manager, and works for any employee. | backend/helmos/modules/hr/commands.py:284; packs/trading/roles.yaml:131 | none | 6 |
| Self-service: claims | *Missing* | No claims at all. | Searched claim, reimburs | none | 6 |

### 4.9 Projects and services

1 Done, 4 Partial, 2 Missing.

| Requirement | Status | What is there, what is missing | Proof | Test | Phase |
| --- | --- | --- | --- | --- | ---: |
| Tasks | *Missing* | "Task" is free text on a time entry. No task list, owner, due date or status. | backend/helmos/modules/proj/models.py:98; searched "class Task", task tables | none | 6 |
| Timesheets | Partial | Log, approve and cost hours. You can approve your own time if your login email is not on your employee record. No edit, delete or weekly grid. | backend/helmos/modules/proj/commands.py:334, :400, :413; web/app/(app)/projects/time/page.tsx:46 | test_proj.py test_time_rules_cost_rates_and_billing | 6 |
| Milestones | Partial | Entered while opening a project, completed and billed on screen. The command to add one later has no screen; no edit or delete. | backend/helmos/modules/proj/commands.py:288,311; web/components/projects-actions.tsx:539; web/lib/api.ts:1153-1171 (no add_milestone) | test_proj.py test_fixed_price_milestones | 6 |
| Budgets | Partial | Hours and cost budget at opening, usage bars, overrun alerts. The command to change a budget has no screen. | backend/helmos/modules/proj/commands.py:231; web/components/projects-actions.tsx:251-256; web/lib/api.ts:1153-1171 (no set_budget) | test_proj.py test_expenses_budgets_write_offs_and_status | 6 |
| Billing | **Done** | Drafts a GST invoice from approved hours, finished milestones and expenses. No retainer or recurring billing; writing time off has no screen. | backend/helmos/modules/proj/commands.py:533; backend/helmos/api/routes.py:843; web/app/(app)/projects/[code]/page.tsx:85 | test_proj.py test_time_rules_cost_rates_and_billing | 6 |
| Profitability | Partial | Margin from labour and project expenses, shown only to people who see pay. Supplier bills, stock used and overheads cannot be tagged to a project. | backend/helmos/modules/proj/service.py:208-238; web/app/(app)/projects/[code]/page.tsx:105; searched "project" in modules/p2p and modules/inv | test_proj.py test_costs_are_pay_data_over_the_api | 6 |
| Service contracts with renewal reminders | *Missing* | No contract or AMC record, term, visits or periodic billing. | searched service contract, AMC, renew in backend, packs, web; "contract_value" is only the fixed-price amount | none | 6 |

### 4.10 Reports and notifications

0 Done, 6 Partial, 5 Missing.

| Requirement | Status | What is there, what is missing | Proof | Test | Phase |
| --- | --- | --- | --- | --- | ---: |
| Role-based home page | Partial | Home is the Inbox with a "Mine" filter, but it opens on everyone's items. Today is one finance page; other roles get errors in it. | web/app/(app)/page.tsx:57; web/app/(app)/today/page.tsx:24; backend/helmos/api/routes.py:1104 | test_api.py test_inbox_round_trip | 3 |
| Saved views | *Missing* | None; filters reset on each visit. | Searched saved view, saved filter | none | 3 |
| Scheduled reports | *Missing* | The daily job runs agents only. | backend/helmos/agents/scheduled.py:26; backend/helmos/cli/main.py:181 | none | 3 |
| CSV export | Partial | Five reports: profit and loss, balance sheet, trial balance, stock statement, stock ageing. No lists, ledgers, registers, payroll or audit. | web/lib/csv.ts:13; web/app/(app)/books/_components/statements.tsx:140; web/app/(app)/stock/reports/page.tsx:91 | none | 3 |
| Excel export | *Missing* | None. | Searched xlsx, openpyxl, exceljs | none | 3 |
| PDF export | Partial | Only a browser Print button on books reports. No PDF file, and none for invoices or payslips. | web/components/books.tsx:258; web/app/globals.css:332 | none | 3 |
| In-app notifications | Partial | Inbox plus a count badge for approvals and agent flags. No per-person notices, read state or live refresh; the count includes items you cannot act on. | web/components/shell.tsx:132; backend/helmos/api/routes.py:1104 | test_api.py test_inbox_round_trip | 3 |
| Email notifications | *Missing* | Only password reset mail is sent. Nothing emails approvers, and customer reminders are queued but never sent. | backend/helmos/mailer.py:19; backend/helmos/kernel/models.py:223 | test_auth_public.py test_forgot_and_reset_password (reset only) | 3 |
| Personal notification preferences | *Missing* | None. | Searched preference, notification, unsubscribe | none | 3 |
| Global search: documents | Partial | Finds quotes, orders and invoices only. No bills, purchase orders, credit notes, payments, journals or projects. Loaded once and can go stale. | web/components/palette.tsx:100; search is in the browser, no search route | none | 3 |
| Global search: masters | Partial | Finds customers only. No suppliers, items, employees or accounts. | web/components/palette.tsx:102 | none | 3 |

### 5 AI agents

9 Done, 14 Partial, 3 Missing.

| Requirement | Status | What is there, what is missing | Proof | Test | Phase |
| --- | --- | --- | --- | --- | ---: |
| ERP works fully with AI switched off | Partial | Most work has manual screens. Quotes, payment reminders and credit holds have no manual screen, so with agents off they cannot be done in the UI. | No runCommand in web/ for o2c.create_quote, o2c.send_quote, o2c.send_reminder, o2c.set_credit_hold; web/app/(app)/sales/page.tsx:187 | test_agents.py test_paused_agent_does_nothing | 2 |
| Agents only propose typed commands | **Done** | Agents return proposals. Planning runs in a savepoint that is rolled back, then each command is schema checked, permission checked and audited. | backend/helmos/agents/runtime.py:163; backend/helmos/kernel/commands.py:185; web/app/(app)/page.tsx:628 | test_agents.py test_order_email_creates_draft_and_queues_submit | 7 |
| Autonomy levels kept and enforced | **Done** | Set per agent and per action, enforced on each proposal, and changeable on the agent page. Raising needs eval and track record. | backend/helmos/agents/runtime.py:230; backend/helmos/agents/promotion.py:103; web/app/(app)/agents/[name]/page.tsx:235 | test_agents.py test_promotion_needs_evals_and_real_cases | 7 |
| Limits | Partial | Above the limit a proposal waits, and limits are editable. Bill drafting's 5,00,000 limit is never applied, because that command reports no amount. | backend/helmos/agents/runtime.py:223; backend/helmos/modules/p2p/commands.py:700; packs/trading/agents.yaml (bill_intake) | test_agents.py test_amount_limit_sends_create_to_inbox; test_setup.py test_agent_limits | 7 |
| Daily caps | Partial | Enforced in code and editable. No test that the next run is stopped. Counts only actions the agent ran alone; the day turns at 05:30 IST. | backend/helmos/agents/runtime.py:206 and :225 | test_setup.py test_agent_limits changes the cap only | 7 |
| Kill switch | Partial | Checked at the start of every run. It is a server setting for all companies at once and needs a restart. No test, and no screen to turn one agent off. | backend/helmos/agents/runtime.py:118; backend/helmos/config.py:86; web/app/(app)/trust/page.tsx:60 | none | 2 |
| A person approves anything that posts, sends, pays, deletes or changes bank details or permissions | Partial | True at every default level in all four packs; I read each one. If an admin raises an action to L3 or L4, posting and sending can run alone, which breaks your rule. | backend/helmos/agents/runtime.py:230-241; packs/*/agents.yaml | test_agents.py test_promotion_needs_evals_and_real_cases asserts an L3 submit runs alone | 7 |
| One configurable model gateway | **Done** | One client class makes every model call. Configuration only, so no screen applies. | backend/helmos/agents/llm.py:26; backend/helmos/agents/order_intake.py:36 | test_llm.py test_model_extraction_drives_order_intake | 7 |
| No direct provider calls | **Done** | No OpenAI or Anthropic package or address. Other outside calls are Google sign-in and Resend only. | grep of backend/ and web/package.json; backend/helmos/mailer.py:25; backend/helmos/api/auth.py:297 | none (checked by search) | 7 |
| No keys in the repo | **Done** | Pattern search over all tracked files and the full git history found none. | git grep for sk-, gsk_, re_, AKIA, AIza: none; .env.example | none (checked by search) | 7 |
| No duplicate tracing | **Done** | One trace, in the app's own run, step and action tables. No Langfuse, LangSmith or OpenTelemetry. | backend/helmos/agents/runtime.py:92; grep: none | test_agents.py test_order_email_creates_draft_and_queues_submit | 7 |
| Mask PII before a model call | Partial | ID numbers, phone, email, bank account and UPI are masked. Free-standing names, company names and street addresses still reach the model. | backend/helmos/agents/runtime.py:126 | test_llm.py test_model_extraction_drives_order_intake (phone only) | 7 |
| Email, files and web treated as untrusted data | Partial | Email text is screened, and a flagged message sends every step to a person. The patterns are English only, so Hindi or Hinglish tricks pass. No file or web input exists yet. | backend/helmos/agents/runtime.py:144; backend/helmos/agents/guard.py:69; web/app/(app)/page.tsx:482 | test_agents.py test_injection_email_runs_nothing | 7 |
| Bill reading from PDF or image | *Missing* | Agent reads text only. No upload, OCR or vision call. | searched for pdf, image, ocr, multipart, type="file" | none | 7 |
| Order reading from PDF or image | *Missing* | None. | searched pdf, image, ocr, multipart | none | 7 |
| Bank matching | **Done** | CSV import, match, and proposed receipts. | web/components/banking-actions.tsx:175; backend/helmos/agents/bank_reco.py:87 | test_conn.py test_bank_reco_matches_proposes_receipts_and_flags | 7 |
| Collection drafts | Partial | Drafts a reminder for approval, but nothing sends it. It also proposes the same reminder again each day while the first is still open. | backend/helmos/agents/collections.py:38; backend/helmos/modules/o2c/commands.py:1035; backend/helmos/kernel/models.py:223 | test_agents.py test_collections_drafts_reminder_and_respects_cooldown | 2 |
| Anomaly flags | Partial | Fixed rules: round sums, Sunday and backdated entries, double bills, payroll swings, balance breaks. No learned pattern detection. | backend/helmos/agents/books_watch.py; backend/helmos/agents/payables.py:271; backend/helmos/agents/payroll_prep.py:140 | evals/books_watch.yaml; evals/payables_watch.yaml | 7 |
| Answers with links to source records | Partial | Covers sales, overdue and one customer. Customer and overdue answers link to invoices; sales answers link only to Today. Stock, bills, GST and payroll get no answer. | backend/helmos/agents/ask.py:52 to 88; web/components/palette.tsx:342 | test_agents.py test_ask_answers_from_reports | 7 |
| Eval suite for each agent | Partial | 14 of 16 agents have a suite, 110 cases. collections and credit_guard have none. | evals/*.yaml; packs/trading/agents.yaml | test_agents.py test_eval_suites_pass | 7 |
| Prompt-injection cases for each agent | Partial | Present for order_intake (3), bill_intake (1), bank_reco (1), setup (1). Missing for quote_drafter, ask and the other 10. | evals/guard.yaml; evals/bill_intake.yaml:75; evals/bank_reco.yaml:108; evals/setup.yaml:97 | same files | 7 |
| Wrong-company cases | *Missing* | No eval uses a second company. Database isolation is tested outside the evals. | searched evals/ for tenant, second company, other company | test_hosting.py test_neon_like_database_end_to_end | 7 |
| Evals run in CI | **Done** | Fails below 80 percent per suite. In bill_intake (7), bank_reco (9) and setup (14), one failed injection case still passes the gate. | .github/workflows/ci.yml:61 | CI run 51329868973: 15 suites, all 100% | 7 |
| Show confidence | **Done** | Inbox list and detail show "% sure". Run page shows it per action. | web/app/(app)/page.tsx:331 and :662 | e2e covers the page, not the figure | 7 |
| Show evidence | Partial | Email, matched customer, line matches, reasons. Evidence invoices, bills and bank lines are plain text, not links. | web/components/evidence.tsx:49 and :147 | e2e order-to-payment.spec.ts checks the bank line text | 7 |
| Show cost | Partial | Estimated rupees per agent on Trust, from one fixed price per million tokens. Run page shows tokens only; Inbox shows none. | backend/helmos/agents/trust.py:27; web/app/(app)/trust/page.tsx:65; web/app/(app)/agents/runs/[id]/page.tsx:124 | test_setup.py test_trust_page (not the cost) | 7 |

### 6 User experience

0 Done, 12 Partial, 5 Missing.

| Requirement | Status | What is there, what is missing | Proof | Test | Phase |
| --- | --- | --- | --- | --- | ---: |
| Plain words | Partial | Sales and Inbox read plainly. Agent, Trust, GST and Setup pages show command names, "eval", "override rate", "IRP", "Shadow run", code permissions. | web/app/(app)/agents/[name]/page.tsx:70 and :126; web/components/gst-actions.tsx:79 | none | 3 |
| One main action per screen | Partial | Orders have one "Next" button. Sales header has two; agent page has many; Stock, Reports, Audit have none. | web/components/order-journey.tsx:44; web/app/(app)/sales/page.tsx:85 | none | 3 |
| Next step always visible | Partial | Shown for sales orders and invoices. Quotes have no action at all. Purchases, stock, production and payroll have buttons, no "next" strip. | web/components/order-journey.tsx:164; web/app/(app)/sales/[kind]/[id]/page.tsx:132 | e2e order-to-payment.spec.ts | 3 |
| Repeat-customer invoice in under one minute | *Missing* | About 9 button presses, 3 entries, 4 panels after sign-in. No direct invoice, no repeat of the last one, no saved templates. Not timed. | no create-invoice button without an order, web/components/sales-actions.tsx:237 | none | 3 |
| Fast keyboard entry | Partial | Ctrl K, "g" then letter, N for new, J K A E R in Inbox. Order lines need plain drop-downs; no Enter-to-add-line, no save shortcut, no type-ahead search. | web/components/shell.tsx:142 and :156; web/lib/hooks.ts:60; web/components/new-sales-order.tsx:254 | none | 3 |
| Full use at 375px width | Partial | Menu, panels and tables adapt. CI checks one order flow on a phone. The other screens are untested at that width, and wide entry tables scroll sideways. | web/app/globals.css:237; web/playwright.config.ts:15 | order-to-payment.spec.ts at 412px | 3 |
| Translation files (English) | *Missing* | All words are written in the components. | searched web/ for i18n, next-intl, useTranslation; web/app/layout.tsx:31 fixed en-IN | none | 3 |
| Hindi | *Missing* | No Hindi text, language switch or Devanagari font file. | searched, nothing found | none | 3 |
| Autosave drafts | *Missing* | Form text lives in memory only. | searched web/ for localStorage, sessionStorage, autosave: theme and tour only | none | 3 |
| Warn before losing changes | *Missing* | Clicking outside a panel, or Escape, closes it and clears it with no question. | web/components/ui.tsx:456 and :476; web/components/new-sales-order.tsx:53 | none | 3 |
| Confirm risky actions with their effect | Partial | Cancel, reverse, pay and dispose panels state effects. Submit bill, submit order, post credit note draft and cancel draft run on one press. Approve is one key (A). | web/app/(app)/buy/bills/[id]/page.tsx:113; web/app/(app)/sales/[kind]/[id]/page.tsx:98; web/app/(app)/page.tsx:405 | none | 3 |
| Errors explain the fix | Partial | Forms and many server messages say what to do. Fallback errors show raw field names, and "Is the backend running?". | web/lib/api.ts:277 to 288 | none | 3 |
| WCAG: contrast | Partial | Main text passes. Small grey labels, input borders and the focus ring are below the limit in light, and some red text in dark. Ratios worked out from the colour tokens. | web/app/globals.css:21 and :197 | none | 3 |
| WCAG: labels | Partial | 444 of 471 controls sit in a label or have a spoken name. 27 do not, mostly search boxes and order lines, by a rough script. | web/app/(app)/sales/page.tsx:158; web/components/new-sales-order.tsx:254; web/app/(app)/page.tsx:563 | none | 3 |
| WCAG: focus | Partial | A focus ring exists everywhere but its contrast is 1.61 light and 2.28 dark, below 3.0. Inputs also turn their border blue, which passes. | web/app/globals.css:126 and :177 | none | 3 |
| WCAG: keyboard | Partial | 27 of 36 clickable tables, all Sales lists among them, open a row by mouse only: no link or tab stop. Ctrl K is the way round for some. | web/app/(app)/sales/page.tsx:233; script over row-link rows | none | 3 |
| WCAG: screen reader | Partial | Dialog roles, live toasts and icon names exist. Panels have no name and no focus trap; tabs lack arrow keys and panels; no skip link; form errors are not announced. | web/components/ui.tsx:475 and :370; searched "skip to": none | none | 3 |

### 7 Engineering

22 Done, 8 Partial, 11 Missing.

| Requirement | Status | What is there, what is missing | Proof | Test | Phase |
| --- | --- | --- | --- | --- | ---: |
| Security: 2FA | *Missing* | Nothing. | searched totp, 2fa, webauthn | none | 8 |
| Security: session list and revoke | **Done** | "Your account" lists where a person is signed in. They, or an admin, can end a sign-in. A new password or removal from the company ends them all. | backend/helmos/kernel/sessions.py; web/app/(app)/account/page.tsx | test_sessions.py | 1 |
| Security: login throttling | **Done** | Kept in the database, per address and per account. Only the named proxy is believed about the address. | backend/helmos/api/limits.py | test_sessions.py test_a_limit_outlives_the_process_and_names_nobody | 1 |
| Security: secure headers | **Done** | Content policy with a new nonce per page, no framing, HSTS on HTTPS. Inline styles are still allowed, because the charts need them. | web/middleware.ts; backend/helmos/api/app.py | test_ops.py; the browser test runs under the policy | 1 |
| Security: encrypted secrets and bank details | **Done** | AES-256-GCM per value, and keys can be changed. Other personal details, such as addresses and pay, are not encrypted one by one. | backend/helmos/kernel/crypto.py; backend/helmos/kernel/reseal.py | test_privacy.py test_plain_numbers_from_before_are_encrypted_once | 1 |
| Security: file type and size checks | Partial | Bank, Tally and 2B imports are text with a size cap. No general upload exists yet. | backend/helmos/modules/conn/schemas.py:24, :54 | test_conn.py | 2 |
| Security: malware scanning | *Missing* | No upload to scan yet; needed with attachments. | searched clamav, scan | none | 2 |
| Security: dependency and secret scanning | **Done** | Python and web packages and every commit, on each push and every night. It found one web package with known holes, which is updated. | .github/workflows/security.yml | CI: Security | 1 |
| Security: HttpOnly cookies with CSRF protection | **Done** | The browser keeps no token that a script can read. Everybody signs in again once after this update. | backend/helmos/api/deps.py; web/lib/api.ts | test_sessions.py; browser test | 1 |
| Jobs: durable queue | **Done** | A table in Postgres. A job is saved together with the change that asked for it, and survives a restart. On Vercel there is no worker: jobs run right after the request, or once a day. | backend/helmos/kernel/jobs.py; backend/helmos/tasks.py | test_jobs.py test_a_crashed_worker_loses_nothing | 1 |
| Jobs: retries and backoff | **Done** | Longer pauses each time, then it counts as failed. | backend/helmos/kernel/jobs.py | test_jobs.py test_a_failure_is_undone_tried_again_and_then_reported | 1 |
| Jobs: failed-job screen | **Done** | Settings, Background jobs, with Try again and Set aside. | web/app/(app)/setup/jobs/page.tsx | test_jobs.py test_the_screen_and_its_buttons | 1 |
| Jobs: no duplicate effects | **Done** | A job's changes and its end are saved together, so it counts once or not at all. Emails carry a key that the provider uses to drop a second copy. | backend/helmos/kernel/jobs.py | test_jobs.py test_a_slow_worker_that_lost_its_job_changes_nothing | 1 |
| API: versioned | **Done** | `/api/v1` is the same API with a promise. The web app uses `/api`. | backend/helmos/api/app.py; docs/api.md | test_ops.py test_the_versioned_address_is_the_same_api | 1 |
| API: documented | Partial | FastAPI generates a schema, and docs/api.md covers the main routes. | docs/api.md; backend/helmos/api/app.py:32 | none | 7 |
| API: paginated | *Missing* | Row limits only. The audit list alone can page back. | backend/helmos/api/routes.py:349, :1461 | none | 3 |
| API: consistent errors | Partial | One error shape for business errors. Unknown routes and database lock clashes fall outside it and show a general message. | backend/helmos/api/app.py:62-76 | test_api.py | 3 |
| API: scoped API keys | *Missing* | Assistants and scripts must use a full sign-in token or a person's password. | backend/helmos/mcp/server.py:12 | none | 7 |
| API: signed webhooks | *Missing* | None. | searched webhook | none | 7 |
| Concurrency: no silent overwrite | *Missing* | No version check. The last save wins. | searched row_version, version_id_col, If-Match | none | 2 |
| Concurrency: locks for stock | Partial | Row locks plus a database rule that stock cannot go below zero. Two people clashing get "something went wrong". No test with two sessions. | backend/helmos/modules/inv/service.py:134; backend/helmos/modules/inv/models.py:133 | none | 4 |
| Concurrency: locks for numbering | **Done** | Tested with many sessions at once. | backend/helmos/kernel/numbering.py | test_rules.py | 1 |
| Concurrency: locks for payment allocation | Partial | Invoices are locked while a receipt is applied. GST payment, journal reversal and due journals check first without a lock, so two people can post twice. | backend/helmos/modules/o2c/commands.py:918; backend/helmos/modules/ledger/service.py:158; backend/helmos/modules/gl/recurring.py:208 | none | 5 |
| Performance: lists under 500 ms, reports under 3 s | *Missing* | Never measured. No load test or large data set. Several lists load every row. | searched locust, k6, benchmark; web/app/(app)/stock/page.tsx | none | 8 |
| Performance: 50 active users, results published | *Missing* | Never tested. | same | none | 8 |
| Observability: structured logs without PII | **Done** | JSON lines. Names, numbers and addresses that slip in are masked, and what people typed is left out. | backend/helmos/logs.py | test_ops.py test_log_messages_are_masked | 1 |
| Observability: request IDs | **Done** | On every answer and log line, and in the error record. | backend/helmos/api/app.py | test_ops.py | 1 |
| Observability: metrics | *Missing* | None. | searched prometheus, metrics | none | 8 |
| Observability: error tracking | **Done** | Errors are grouped and counted in Helmos's own database, seen with `helmos status` and sent as alerts. No outside service. | backend/helmos/ops.py | test_ops.py test_a_crash_is_reported_without_what_was_typed | 1 |
| Observability: health and readiness checks | **Done** | `/api/ready` checks the database, the migrations and the worker. | backend/helmos/ops.py | test_ops.py test_ready_says_whether_the_migrations_are_in | 1 |
| Observability: alerts for failed jobs and backups | Partial | Built, with the same trouble told at most every six hours. Not yet sent through a real Slack or email account, and off until an address is set. A server that is fully down needs an outside monitor. | backend/helmos/ops.py; deploy/lightsail/backup.sh | test_jobs.py test_the_same_trouble_alerts_once | 1 |
| Data: forward migrations tested on a populated database | **Done** | CI sets up the first release with its demo company and updates it to this version. | deploy/lightsail/test/run.sh | CI: hosting | 1 |
| Data: encrypted off-server backups | Partial | Every night and before each update, encrypted, to the server and to an S3 bucket. Tried against S3-compatible storage; no AWS bucket exists yet. | deploy/lightsail/backup.sh; backend/helmos/backup.py | test_backup.py; CI: hosting | 1 |
| Data: tested restore | **Done** | CI loses a server and rebuilds it from the bucket and the recovery key, then compares the books. Every server also tests its own newest backup each week. | deploy/lightsail/restore.sh | test_backup.py test_a_restored_copy_has_the_same_books; CI: hosting | 1 |
| Data: full company data export | *Missing* | None. | searched export | none | 3 |
| Data: retention and deletion policy | *Missing* | None written. Only the demo company is ever deleted. | backend/helmos/provisioning.py:34 | none | 8 |
| Deployment: separate dev, staging and production | Partial | Written down, and a preview build can no longer open the live database. No staging server exists yet, and `main` still goes live at once. | DEPLOY.md; backend/helmos/config.py | test_hosting.py | 1 |
| Deployment: HTTPS required for real companies | **Done** | Setup, the API and the command that makes a company all refuse without it. Only the demo may use plain HTTP. | deploy/lightsail/setup.sh; backend/helmos/config.py | test_sessions.py test_only_the_demo_may_run_without_https; CI: hosting | 1 |
| Deployment: pinned dependencies | **Done** | Python packages with hashes, and Docker Compose with a checksum. The base images are pinned to a release line, not to one build. | backend/requirements.lock; deploy/lightsail/setup.sh | test_pins.py | 1 |
| Deployment: documented rollback | **Done** | By itself when an update fails, by hand with one command, and written down. | deploy/lightsail/update.sh; DEPLOY.md | CI: hosting | 1 |
| Deployment: demo data never mixed with real data | **Done** | A server is a demo or a company, chosen at setup with no default, and the other kind is refused. | deploy/lightsail/setup.sh; backend/helmos/cli/main.py | CI: hosting | 1 |

### 8 Testing

5 Done, 1 Partial, 6 Missing.

| Requirement | Status | What is there, what is missing | Proof | Test | Phase |
| --- | --- | --- | --- | --- | ---: |
| Unit tests: tax, rounding, valuation, payroll, dates | Partial | A good base: 275 backend tests pass. The bugs in this audit show missing cases: return rounding, GST set-off order, joiners' TDS, UTC dates. | backend/tests; CI run 51329868973 | n.a. | 5 |
| Property tests for the rules in section 2 | **Done** | Balanced postings, stock value against the ledger, and numbering, with random input. | backend/tests/test_rules.py | n.a. | 1 |
| Integration tests: permissions, isolation, approvals | **Done** | The leaks have tests now, and isolation is tried on every table. | backend/tests/test_privacy.py; test_rules.py | n.a. | 1 |
| Integration tests: retries and simultaneous users | **Done** | The same request twice, two people paying one invoice, many workers on one queue. | backend/tests/test_rules.py; test_jobs.py | n.a. | 1 |
| Browser test: order to cash | **Done** | Two tests, desktop and phone, with and without the guided tour. | web/e2e/order-to-payment.spec.ts | CI job e2e, green | 2 |
| Browser test: purchase to pay | *Missing* | None. | web/e2e has one file | n.a. | 4 |
| Browser test: make to stock | *Missing* | None. | web/e2e has one file | n.a. | 6 |
| Browser test: hire to payroll | *Missing* | None. | web/e2e has one file | n.a. | 6 |
| Browser test: month-end close | *Missing* | None. | web/e2e has one file | n.a. | 5 |
| Browser test: new company to first invoice | *Missing* | None. | web/e2e has one file | n.a. | 2 |
| Simulated full year for each industry pack | *Missing* | The demo covers about four months of one pack. | backend/helmos/seed.py | n.a. | 5 |
| Tests never skipped or weakened | **Done** | The hosted-database test runs in CI, and CI fails when any test is skipped. | .github/workflows/ci.yml | n.a. | 1 |

## Section 10: production ready

None can be ticked today.

| Condition | State | What it needs |
| --- | --- | --- |
| Every requirement Done, or out of scope with approval | Open | The tables above, and decision 2 in DECISIONS.md |
| All flows in section 8 pass in CI | Open | 1 of 6 flows has a browser test |
| No critical or high security issue; independent review done | Open, **yours** | Fix Phase 1 first, then someone outside the project reviews it |
| Performance targets met and published | Open | Never measured |
| Backup restored on a clean server | In CI, on every push | Do it once with a real bucket and a second server |
| Chartered accountant signs off GST, TDS, payroll and statements | Open, **yours** | The list below |
| One real company runs a full month beside its old system | Open, **yours** | Phases 1 to 5 for the parts it uses |
| User guide, admin guide, runbook, incident steps | Open | Only DEPLOY.md and developer docs exist |

## For a chartered accountant

Everything below is a rule or number in the app that an accountant has to check. I compared some with public sources on 23 December 2026, but that is not a sign-off.

**Already looks out of date or incomplete**

| Topic | In Helmos now | What to check | Source seen |
| --- | --- | --- | --- |
| TDS section names | 194C, 194J, 194H, 194I, 194Q | From 1 April 2026 the Income-tax Act 2025 puts these under section 393 | [Income Tax Department](https://www.incometaxindia.gov.in/documents/d/guest/tds-tcs-recent-reforms-provisions-pdf) |
| Quarterly TDS return | No 26Q data | 26Q is now Form 140 | [Income Tax Department FAQ](https://www.incometaxindia.gov.in/documents/d/guest/form-140-faqs) |
| No PAN on purchase of goods | 20% | 5% for this section | [Income Tax Department](https://www.incometaxindia.gov.in/w/tds-on-purchase-of-goods) |
| GST set-off order | IGST credit goes to CGST first | IGST credit may be used on CGST and SGST in any order | [CBIC Circular 98/17/2019](https://gstcouncil.gov.in/sites/default/files/2024-06/circular-98-17-2019-gst.pdf) |
| E-invoice 30-day limit | Applied to every company | Said to apply from Rs 10 crore turnover. Secondary source only | [TaxGuru](https://taxguru.in/goods-and-service-tax/e-invoice-reporting-deadline-reduced-aato-rs-10-crores.html) |
| E-way bill limit | Rs 50,000 everywhere | Some states have their own limit inside the state. Secondary source only | [ClearTax](https://cleartax.in/s/state-wise-threshold-limits-e-way-bills) |

**To verify, by file**

- `packs/*/gst.yaml`: slabs (0, 0.25, 3, 5, 18, 40), default 18%, B2CL limit, return dates 11th and 20th, 2B tolerance. The main slabs match the [GST Council FAQ of September 2025](https://gstcouncil.gov.in/sites/default/files/2025-09/faq.pdf).
- `packs/*/purchasing.yaml`: TDS rates and limits, deposit by the 7th, MSME 45 days for every supplier (15 days without a written agreement is not handled).
- `packs/*/hr.yaml` and `backend/helmos/modules/hr/service.py`: PF, pension cap, ESI and its half-year rule, professional tax in four states only, salary slabs, rebate, no surcharge, gratuity, leave encashment, due dates. The new labour codes' definition of wages is not reflected.
- `packs/*/assets.yaml`: asset lives, residual 5%, depreciation methods.
- Accounting treatment: purchase price differences go to profit and loss even when goods are in stock; blocked GST is expensed; production variance is written off at close; no year-end closing entry; input credit is not reversed on written-off stock; GST on advances for services is not charged; freight takes the goods' GST rate by value; credit notes close on 30 November.

## How this was checked

- The code was split into five areas and read area by area. Smaller list screens were checked mostly by search. I then rechecked every Done against its command, its screen and its test name, and re-read the serious findings myself. Where I disagreed, I took the lower status.
- **Run for this audit**: uvicorn's proxy handling with two visitor addresses; Helmos's GST set-off function; the return, salary tax and placeholder key checks as small calculations; a key search over the whole git history; a count of every company table against the row-level security statements.
- **Taken from CI**: test, eval, lint, build and browser results at `1c36f94`.
- **Not checked**: the app was not started, so screens were judged from code. Nothing was tried on the live sites, the Vercel settings, the AWS server or its backups. Speed was not measured. Tax sources were checked only where a link is given.
- Later commits on `claude/project-thread-rk58ga` are not covered. The first of them, `360ca8f`, improves the sales lists at 375px.
