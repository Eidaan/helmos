"use client";

import clsx from "clsx";
import { Bot, Plus } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { ActivityTimeline } from "@/components/activity";
import { actorName } from "@/components/books";
import { CustomerSheet } from "@/components/master-actions";
import { DocFlowCard, DocJournalsCard } from "@/components/doc-flow";
import { GenerateEWaySheet } from "@/components/eway-actions";
import { EWayBadge, ewayNumber } from "@/components/gst";
import { RefundSheet, RefundsCard, type RefundSource } from "@/components/refund-actions";
import { announce, ApplyCreditSheet, CreateInvoiceSheet, CreditNoteSheet, DebitNoteSheet } from "@/components/sales-actions";
import { MoreMenu } from "@/components/more-menu";
import { NewSalesOrderSheet } from "@/components/new-sales-order";
import { OrderJourneyCard } from "@/components/order-journey";
import { RecordPaymentSheet } from "@/components/record-payment";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, EmptyState, ErrorState, KV, LoadingRows, PageHeader, Section, Stat, StatusBadge, UsageBar } from "@/components/ui";
import { ApiError, cancelCreditNote, getCustomer, getDoc, listDocs, submitCreditNote, submitInvoice } from "@/lib/api";
import { date, dateTime, humanize, money, qty, rate, stateName, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { DocDetail, DocKind } from "@/lib/types";

const KIND_LABEL: Record<DocKind, string> = { quotes: "Quote", sales_orders: "Sales order", invoices: "Invoice", credit_notes: "Credit note" };

export default function SalesDetailPage() {
  const params = useParams<{ kind: string; id: string }>();
  if (params.kind === "customers") return <CustomerView id={params.id} />;
  if (params.kind === "quotes" || params.kind === "sales_orders" || params.kind === "invoices" || params.kind === "credit_notes") return <DocView kind={params.kind} id={params.id} />;
  return <EmptyState title="Unknown page" hint="That kind of record doesn't exist." action={<Link href="/sales">Back to sales</Link>} />;
}

/* ------------------------------------------------------------------ documents */

function DocView({ kind, id }: { kind: DocKind; id: string }) {
  const doc = useApi(() => getDoc(kind, id), [kind, id]);
  const { can } = useSession();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [paying, setPaying] = useState(false);
  const [sheet, setSheet] = useState<null | "invoice" | "credit" | "debit" | "eway">(null);
  const d = doc.data;

  if (doc.loading && !d) return <LoadingRows rows={12} />;
  if (doc.error || !d) return <ErrorState error={doc.error} onRetry={doc.reload} />;

  const act = async (what: string, fn: () => Promise<Parameters<typeof announce>[1]>, done: (n: string) => string) => {
    setBusy(true);
    try {
      const out = await fn();
      announce(toast, out, done(String(out.result.number ?? d.number)));
      doc.reload();
    } catch (e) {
      toast.error(`Couldn't ${what}`, e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setBusy(false);
    }
  };
  const isDebit = kind === "invoices" && d.doc_kind === "debit_note";
  const label = isDebit ? "Debit note" : KIND_LABEL[kind];
  const posted = kind === "invoices" && ["unpaid", "partly_paid", "paid"].includes(d.status);
  const toDeliver = kind === "sales_orders" && ["open", "partly_delivered"].includes(d.status) && d.lines.some((l) => toNumber(l.delivered_qty) < toNumber(l.qty));
  const toBill = kind === "sales_orders" && !["draft", "cancelled", "completed"].includes(d.status) && d.lines.some((l) => toNumber(l.invoiced_qty) < toNumber(l.qty));
  const needsEway = posted && !isDebit && !!d.eway_required && !d.eway_bill;
  const deadlinePassed = !!d.note_deadline && new Date(`${d.note_deadline}T00:00:00`) < new Date(new Date().toDateString());

  const overdue = kind === "invoices" && toNumber(d.outstanding) > 0 && !!d.due_date && new Date(`${d.due_date}T00:00:00`) < new Date(new Date().toDateString());
  const agent = d.created_by.startsWith("agent:") ? d.created_by.slice(6) : null;

  return (
    <div>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            {d.number}
            <StatusBadge status={d.stage ?? d.status} overdue={overdue} />
          </span>
        }
        subtitle={
          <>
            {label} for{" "}
            <Link href={`/sales/customers/${d.customer_id}`} className="text-fg hover:underline">
              {d.customer_name}
            </Link>
          </>
        }
        actions={
          <>
            {kind === "credit_notes" && d.status === "draft" && can("o2c.submit_credit_note") ? (
              <>
                <Button
                  variant="danger"
                  loading={busy}
                  onClick={() =>
                    act(
                      "cancel the draft",
                      () => cancelCreditNote(d.id, "Draft not needed"),
                      () => "Draft credit note cancelled",
                    )
                  }
                >
                  Cancel draft
                </Button>
                <Button
                  variant="primary"
                  loading={busy}
                  onClick={() =>
                    act(
                      "post the credit note",
                      () => submitCreditNote(d.id),
                      (n) => `Credit note ${n} posted`,
                    )
                  }
                >
                  Post to books
                </Button>
              </>
            ) : null}
            {isDebit && d.status === "draft" && can("o2c.submit_invoice") ? (
              <Button
                variant="primary"
                loading={busy}
                onClick={() =>
                  act(
                    "finish the debit note",
                    () => submitInvoice(d.id),
                    (n) => `Debit note ${n} finished`,
                  )
                }
              >
                Finish the debit note
              </Button>
            ) : null}
            <MoreMenu
              items={[
                toBill && toDeliver && can("o2c.create_invoice") ? { label: "Bill before sending", hint: "When the customer pays first", onClick: () => setSheet("invoice") } : null,
                kind === "invoices" && toNumber(d.outstanding) > 0 && can("o2c.record_payment") ? { label: "Record a payment", hint: "Money that has already come", onClick: () => setPaying(true) } : null,
                needsEway && can("gst.generate_eway_bill") ? { label: "Make the e-way bill", hint: "Needed before the goods move", onClick: () => setSheet("eway") } : null,
                posted && !isDebit && !deadlinePassed && can("o2c.create_credit_note") ? { label: "Reduce this invoice", hint: "Goods came back or the price was too high (credit note)", onClick: () => setSheet("credit") } : null,
                posted && !isDebit && !deadlinePassed && can("o2c.create_debit_note") ? { label: "Add to this invoice", hint: "You billed too little (debit note)", onClick: () => setSheet("debit") } : null,
              ]}
            />
          </>
        }
        back={{ href: `/sales?tab=${kind}`, label: `All ${KIND_LABEL[kind].toLowerCase()}s` }}
      />

      <div className="grid gap-6 px-5 py-6 md:px-8 xl:grid-cols-[1fr_320px]">
        <div className="min-w-0 space-y-6">
          {kind === "sales_orders" || (kind === "invoices" && !isDebit) ? <OrderJourneyCard kind={kind} id={d.id} doc={d} onDone={doc.reload} /> : null}
          <Card>
            <div className="p-4">
              <KV
                rows={[
                  ["Date", date(d.date)],
                  ...(kind === "quotes" ? ([["Valid until", date(d.valid_until)]] as [string, string][]) : []),
                  ...(kind === "sales_orders"
                    ? ([
                        ["Deliver by", date(d.delivery_date)],
                        ["Their reference", d.customer_ref || "—"],
                        ["Came in by", d.source === "email" ? "Email" : d.source === "manual" ? "Typed in" : d.source ? humanize(d.source) : "—"],
                      ] as [string, string][])
                    : []),
                  ...(isDebit && d.against_invoice
                    ? ([
                        [
                          "Against invoice",
                          <Link key="ag" href={`/sales/invoices/${d.against_invoice.id}`} className="hover:underline">
                            {d.against_invoice.number}
                          </Link>,
                        ],
                        ["Reason", humanize(d.reason ?? "")],
                      ] as [string, React.ReactNode][])
                    : []),
                  ...(kind === "credit_notes"
                    ? ([
                        [
                          "Against invoice",
                          d.invoice ? (
                            <Link key="ci" href={`/sales/invoices/${d.invoice.id}`} className="hover:underline">
                              {d.invoice.number}
                            </Link>
                          ) : (
                            "—"
                          ),
                        ],
                        ["Reason", humanize(d.reason ?? "")],
                        ["Goods back in stock", d.restock ? "Yes, at their original cost" : "No"],
                        [
                          "Not yet applied",
                          <span key="un" className="tabular-nums">
                            {money(d.unapplied)}
                          </span>,
                        ],
                      ] as [string, React.ReactNode][])
                    : []),
                  ...(kind === "invoices"
                    ? ([
                        [
                          "Due",
                          <span key="due" className={clsx(overdue && "text-danger")}>
                            {date(d.due_date)}
                          </span>,
                        ],
                        [
                          "Still owed",
                          <span key="out" className="tabular-nums">
                            {money(d.outstanding)}
                          </span>,
                        ],
                        ["Last reminder", d.last_reminder_on ? date(d.last_reminder_on) : "None sent"],
                        ...(posted && !isDebit && d.note_deadline ? ([["Credit and debit notes until", date(d.note_deadline)]] as [string, string][]) : []),
                        ...(d.eway_bill
                          ? ([
                              [
                                "E-way bill",
                                <span key="ewb" className="inline-flex items-center gap-2">
                                  <Link href={`/gst/eway-bills/${d.eway_bill.id}`} className="font-mono text-[12px] hover:underline">
                                    {ewayNumber(d.eway_bill.number)}
                                  </Link>
                                  <EWayBadge status={d.eway_bill.status} />
                                  {d.eway_bill.valid_until ? <span className="text-[12px] text-fg-subtle">until {dateTime(d.eway_bill.valid_until)}</span> : null}
                                </span>,
                              ],
                            ] as [string, React.ReactNode][])
                          : needsEway
                            ? ([
                                [
                                  "E-way bill",
                                  <span key="ewb" className="text-warn">
                                    Needed before the goods move
                                  </span>,
                                ],
                              ] as [string, React.ReactNode][])
                            : []),
                      ] as [string, React.ReactNode][])
                    : []),
                  ["Goods go to", stateName(d.place_of_supply)],
                  [
                    "Created by",
                    agent ? (
                      <Link key="agent" href={`/agents/${agent}`} className="inline-flex items-center gap-1 hover:underline">
                        <Bot className="size-3.5 text-accent" /> {humanize(agent)} agent
                      </Link>
                    ) : (
                      actorName(d.created_by)
                    ),
                  ],
                  ...(d.notes ? ([["Notes", d.notes]] as [string, string][]) : []),
                ]}
              />
            </div>
          </Card>

          <Lines doc={d} kind={kind} />
          {d.charges?.length ? <Charges doc={d} /> : null}
          <Totals doc={d} kind={kind} />
          {kind === "credit_notes" && d.allocations?.length ? <Allocations doc={d} /> : null}
          <DocFlowCard kind={kind} id={d.id} />
          {kind === "invoices" || kind === "credit_notes" ? <DocJournalsCard kind={kind} id={d.id} /> : null}
        </div>

        <aside className="min-w-0">
          <Section title="Activity" className="mt-0">
            <ActivityTimeline events={[...(d.activity ?? [])].sort((a, b) => b.seq - a.seq)} />
          </Section>
        </aside>
      </div>
      <RecordPaymentSheet open={paying} onClose={() => setPaying(false)} onRecorded={doc.reload} customerId={d.customer_id} invoiceId={kind === "invoices" ? d.id : undefined} amountDue={d.outstanding} />
      {kind === "sales_orders" ? <CreateInvoiceSheet open={sheet === "invoice"} onClose={() => setSheet(null)} order={d} /> : null}
      {kind === "invoices" ? (
        <>
          <CreditNoteSheet open={sheet === "credit"} onClose={() => setSheet(null)} invoice={d} onDone={doc.reload} />
          <DebitNoteSheet open={sheet === "debit"} onClose={() => setSheet(null)} invoice={d} onDone={doc.reload} />
          <GenerateEWaySheet
            open={sheet === "eway"}
            onClose={() => setSheet(null)}
            invoice={{ invoice_id: d.id, number: d.number, customer: d.customer_name, grand_total: d.grand_total, date: d.date, place_of_supply: d.place_of_supply }}
            onDone={doc.reload}
          />
        </>
      ) : null}
    </div>
  );
}

const CHARGE_LABEL: Record<string, string> = { freight: "Freight", packing: "Packing", insurance: "Insurance", other: "Other charge" };

function Charges({ doc }: { doc: DocDetail }) {
  const igst = toNumber(doc.igst) > 0;
  return (
    <Card title="Charges">
      <div className="overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th>Charge</th>
              <th className="num">Taxable</th>
              <th className="num">GST</th>
              <th className="num">{igst ? "IGST" : "CGST + SGST"}</th>
            </tr>
          </thead>
          <tbody>
            {(doc.charges ?? []).map((c, i) => (
              <tr key={i}>
                <td>
                  <span className="font-medium">{CHARGE_LABEL[c.kind] ?? c.kind}</span>
                  {c.description ? <span className="text-fg-muted"> · {c.description}</span> : null}
                </td>
                <td className="num">{money(c.taxable)}</td>
                <td className="num text-fg-muted">{rate(c.gst_rate)}</td>
                <td className="num">{money(toNumber(c.cgst) + toNumber(c.sgst) + toNumber(c.igst))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function Allocations({ doc }: { doc: DocDetail }) {
  return (
    <Card title="Set against">
      <ul className="divide-y divide-line">
        {(doc.allocations ?? []).map((a, i) => (
          <li key={i}>
            <Link href={`/sales/invoices/${a.invoice_id}`} className="flex items-center gap-3 px-4 py-2.5 text-[13px] hover:bg-bg-hover">
              <span className="font-medium">Invoice {a.invoice_number}</span>
              {a.date ? <span className="text-fg-subtle">{date(a.date)}</span> : null}
              <span className="ml-auto tabular-nums">{money(a.amount)}</span>
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function Lines({ doc, kind }: { doc: DocDetail; kind: DocKind }) {
  const igst = toNumber(doc.igst) > 0;
  return (
    <Card title="Products">
      <div className="overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th className="w-8">#</th>
              <th>Item</th>
              <th>HSN</th>
              <th className="num">Qty</th>
              {kind === "sales_orders" ? <th className="num">Sent</th> : null}
              {kind === "invoices" && doc.lines.some((l) => toNumber(l.returned_qty) > 0) ? <th className="num">Credited</th> : null}
              <th className="num">Rate</th>
              <th className="num">Disc</th>
              <th className="num">Before GST</th>
              <th className="num">GST rate</th>
              <th className="num">GST</th>
            </tr>
          </thead>
          <tbody>
            {doc.lines.map((l) => (
              <tr key={l.id}>
                <td className="text-fg-subtle tabular-nums">{l.line_no}</td>
                <td>
                  <div className="font-medium">{l.description}</div>
                  {l.sku ? <div className="text-[12px] text-fg-subtle">{l.sku}</div> : null}
                </td>
                <td className="font-mono text-[12px] text-fg-muted">{l.hsn}</td>
                <td className="num">{qty(l.qty)}</td>
                {kind === "sales_orders" ? <td className={clsx("num", toNumber(l.delivered_qty) < toNumber(l.qty) && "text-fg-muted")}>{qty(l.delivered_qty)}</td> : null}
                {kind === "invoices" && doc.lines.some((x) => toNumber(x.returned_qty) > 0) ? <td className="num text-fg-muted">{toNumber(l.returned_qty) ? qty(l.returned_qty) : "—"}</td> : null}
                <td className="num">{money(l.rate)}</td>
                <td className="num text-fg-muted">{toNumber(l.discount_pct) ? rate(l.discount_pct) : "—"}</td>
                <td className="num">{money(l.taxable)}</td>
                <td className="num text-fg-muted">{rate(l.gst_rate)}</td>
                <td className="num">{money(toNumber(l.cgst) + toNumber(l.sgst) + toNumber(l.igst))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function Totals({ doc, kind }: { doc: DocDetail; kind: DocKind }) {
  const igst = toNumber(doc.igst) > 0;
  const byRate = useMemo(() => {
    const m = new Map<string, { taxable: number; cgst: number; sgst: number; igst: number }>();
    for (const l of [...doc.lines, ...(doc.charges ?? [])]) {
      const k = String(toNumber(l.gst_rate));
      const r = m.get(k) ?? { taxable: 0, cgst: 0, sgst: 0, igst: 0 };
      r.taxable += toNumber(l.taxable);
      r.cgst += toNumber(l.cgst);
      r.sgst += toNumber(l.sgst);
      r.igst += toNumber(l.igst);
      m.set(k, r);
    }
    return Array.from(m.entries()).sort((a, b) => Number(a[0]) - Number(b[0]));
  }, [doc.lines, doc.charges]);

  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_300px]">
      <Card title={igst ? "GST: another state, so IGST" : "GST: same state, so half CGST and half SGST"}>
        <div className="overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th>Rate</th>
                <th className="num">Before GST</th>
                {igst ? (
                  <th className="num">IGST</th>
                ) : (
                  <>
                    <th className="num">CGST</th>
                    <th className="num">SGST</th>
                  </>
                )}
                <th className="num">Total tax</th>
              </tr>
            </thead>
            <tbody>
              {byRate.map(([r, v]) => (
                <tr key={r}>
                  <td>
                    {r}%
                    {!igst ? (
                      <span className="text-fg-subtle">
                        {" "}
                        ({Number(r) / 2}% + {Number(r) / 2}%)
                      </span>
                    ) : null}
                  </td>
                  <td className="num">{money(v.taxable)}</td>
                  {igst ? (
                    <td className="num">{money(v.igst)}</td>
                  ) : (
                    <>
                      <td className="num">{money(v.cgst)}</td>
                      <td className="num">{money(v.sgst)}</td>
                    </>
                  )}
                  <td className="num">{money(v.cgst + v.sgst + v.igst)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      <Card>
        <div className="space-y-1.5 p-4 text-[13px]">
          <TotalRow label="Price before GST" value={money(doc.subtotal)} />
          {igst ? (
            <TotalRow label="IGST" value={money(doc.igst)} />
          ) : (
            <>
              <TotalRow label="CGST" value={money(doc.cgst)} />
              <TotalRow label="SGST" value={money(doc.sgst)} />
            </>
          )}
          <TotalRow label="Round off" value={money(doc.round_off)} muted />
          <div className="border-t border-line pt-2">
            <TotalRow label="Total" value={money(doc.grand_total)} strong />
          </div>
          {kind === "invoices" ? (
            <>
              <TotalRow label="Paid or credited" value={money(toNumber(doc.grand_total) - toNumber(doc.outstanding))} muted />
              <TotalRow label="Still owed" value={money(doc.outstanding)} strong={toNumber(doc.outstanding) > 0} />
            </>
          ) : null}
        </div>
      </Card>
    </div>
  );
}

function TotalRow({ label, value, strong, muted }: { label: string; value: string; strong?: boolean; muted?: boolean }) {
  return (
    <div className="flex items-center justify-between gap-4">
      <span className={clsx(strong ? "font-medium" : "text-fg-muted")}>{label}</span>
      <span className={clsx("tabular-nums", strong && "text-[15px] font-medium", muted && "text-fg-muted")}>{value}</span>
    </div>
  );
}

/* ------------------------------------------------------------------ customer */

function CustomerView({ id }: { id: string }) {
  const router = useRouter();
  const { can } = useSession();
  const c = useApi(() => getCustomer(id), [id]);
  const orders = useApi(() => listDocs("sales_orders", { customer_id: id }), [id]);
  const quotes = useApi(() => listDocs("quotes", { customer_id: id }), [id]);
  const [newOrder, setNewOrder] = useState(false);
  const [paying, setPaying] = useState(false);
  const [clearing, setClearing] = useState(false);
  const [editing, setEditing] = useState(false);
  const [refunding, setRefunding] = useState<RefundSource | null>(null);
  const notes = useApi(() => listDocs("credit_notes", { customer_id: id }), [id]);

  if (c.loading && !c.data) return <LoadingRows rows={10} />;
  if (c.error || !c.data) return <ErrorState error={c.error} onRetry={c.reload} />;
  const x = c.data;
  const limit = toNumber(x.credit_limit);
  const exposure = toNumber(x.exposure);
  const overdue = x.open_invoices.filter((i) => new Date(`${i.due_date}T00:00:00`) < new Date(new Date().toDateString()));
  const overdueAmt = overdue.reduce((s, i) => s + toNumber(i.outstanding), 0);

  return (
    <div>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            {x.name} {x.credit_hold ? <Badge tone="danger">on credit hold</Badge> : null}
          </span>
        }
        subtitle={`${x.code}${x.extra?.segment ? ` · ${String(x.extra.segment)}` : ""}`}
        actions={
          <>
            {can("o2c.update_customer") ? (
              <Button variant="ghost" onClick={() => setEditing(true)}>
                Edit details
              </Button>
            ) : null}
            {toNumber(x.unapplied_credit) > 0 && x.open_invoices.length && can("o2c.apply_credit") ? <Button onClick={() => setClearing(true)}>Apply credit</Button> : null}
            {can("o2c.record_payment") ? <Button onClick={() => setPaying(true)}>Record payment</Button> : null}
            {can("o2c.create_sales_order") ? (
              <Button variant="primary" onClick={() => setNewOrder(true)}>
                <Plus className="size-3.5" /> New sales order
              </Button>
            ) : null}
          </>
        }
        back={{ href: "/sales?tab=customers", label: "All customers" }}
      />

      <div className="space-y-6 px-5 py-6 md:px-8">
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label="Owes you" value={money(x.exposure)} hint={`${x.open_invoices.length} open invoice${x.open_invoices.length === 1 ? "" : "s"}`} />
          <Stat label="Overdue" value={money(overdueAmt)} tone={overdueAmt > 0 ? "danger" : undefined} hint={`${overdue.length} past due`} />
          <Stat label="Credit used" value={limit > 0 ? `${Math.round((exposure / limit) * 100)}%` : "No limit"} hint={limit > 0 ? <UsageBar ratio={exposure / limit} wide /> : undefined} />
          <Stat
            label="Unapplied credit"
            value={money(x.unapplied_credit)}
            tone={toNumber(x.unapplied_credit) > 0 ? "warn" : undefined}
            hint={toNumber(x.unapplied_credit) > 0 ? `${x.open_credits.length} advance or credit note${x.open_credits.length === 1 ? "" : "s"} to set off` : "Nothing waiting"}
          />
        </div>
        <div className="-mt-3 text-[12px] text-fg-muted">
          Credit limit {limit > 0 ? `${money(limit)}, ${money(Math.max(0, limit - exposure))} still available` : "not set"} · {x.payment_terms_days} day terms
        </div>

        <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
          <Card title="Open invoices">
            {x.open_invoices.length === 0 ? (
              <div className="px-4 py-8 text-center text-[13px] text-fg-muted">Nothing outstanding.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Invoice</th>
                      <th>Date</th>
                      <th>Due</th>
                      <th>Status</th>
                      <th className="num">Total</th>
                      <th className="num">Outstanding</th>
                    </tr>
                  </thead>
                  <tbody>
                    {x.open_invoices.map((i) => {
                      const late = overdue.includes(i);
                      return (
                        <tr key={i.id} className="row-link" onClick={() => router.push(`/sales/invoices/${i.id}`)}>
                          <td className="font-medium">{i.number}</td>
                          <td className="text-fg-muted">{date(i.date)}</td>
                          <td className={clsx(late ? "text-danger" : "text-fg-muted")}>{date(i.due_date)}</td>
                          <td>
                            <StatusBadge status={i.status} overdue={late} />
                          </td>
                          <td className="num">{money(i.grand_total)}</td>
                          <td className="num font-medium">{money(i.outstanding)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
          <Card title="Details">
            <div className="p-4">
              <KV
                rows={[
                  [
                    "GSTIN",
                    <span key="g" className="font-mono text-[13px]">
                      {x.gstin || "—"}
                    </span>,
                  ],
                  ["State", stateName(x.state_code)],
                  ["Email", x.email || "—"],
                  ["Phone", x.phone || "—"],
                  ["Terms", `${x.payment_terms_days} days`],
                  ["Also known as", x.aliases.length ? x.aliases.join(", ") : "—"],
                  ["Address", x.billing_address || "—"],
                ]}
              />
            </div>
          </Card>
        </div>

        {x.open_credits.length ? (
          <Card title="Advances and credit notes not yet applied">
            <ul className="divide-y divide-line">
              {x.open_credits.map((oc) => {
                const inner = (
                  <>
                    <span className="text-fg-subtle">{oc.kind === "payment" ? "Receipt" : "Credit note"}</span>
                    <span className="font-medium">{oc.number}</span>
                    <span className="text-fg-subtle">{date(oc.date)}</span>
                    <span className="ml-auto tabular-nums">{money(oc.amount)}</span>
                  </>
                );
                const refundable = toNumber(oc.refundable ?? oc.amount);
                return (
                  <li key={oc.id} className="flex items-center">
                    {oc.kind === "credit_note" ? (
                      <Link href={`/sales/credit_notes/${oc.id}`} className="flex min-w-0 flex-1 items-center gap-3 px-4 py-2.5 text-[13px] hover:bg-bg-hover">
                        {inner}
                      </Link>
                    ) : (
                      <div className="flex min-w-0 flex-1 items-center gap-3 px-4 py-2.5 text-[13px]">{inner}</div>
                    )}
                    {can("o2c.refund_customer") ? (
                      <div className="w-[96px] shrink-0 pr-4 text-right">
                        {refundable > 0 ? (
                          <Button size="sm" variant="ghost" onClick={() => setRefunding(oc)}>
                            Refund
                          </Button>
                        ) : null}
                      </div>
                    ) : null}
                  </li>
                );
              })}
            </ul>
          </Card>
        ) : null}

        <RefundsCard rows={x.refunds} party="customer" />

        <div className="grid gap-6 lg:grid-cols-3">
          <MiniDocs title="Sales orders" kind="sales_orders" state={orders} />
          <MiniDocs title="Quotes" kind="quotes" state={quotes} />
          <MiniDocs title="Credit notes" kind="credit_notes" state={notes} />
        </div>
      </div>
      <NewSalesOrderSheet open={newOrder} onClose={() => setNewOrder(false)} customerId={x.id} onCreated={() => orders.reload()} />
      <RecordPaymentSheet open={paying} onClose={() => setPaying(false)} customerId={x.id} onRecorded={c.reload} />
      <CustomerSheet open={editing} customer={x} onClose={() => setEditing(false)} onDone={c.reload} />
      <ApplyCreditSheet open={clearing} onClose={() => setClearing(false)} customer={x} onDone={c.reload} />
      <RefundSheet open={!!refunding} onClose={() => setRefunding(null)} party="customer" partyId={x.id} partyName={x.name} source={refunding} onDone={c.reload} />
    </div>
  );
}

function MiniDocs({
  title,
  kind,
  state,
}: {
  title: string;
  kind: DocKind;
  state: { data?: { id: string; number: string; date: string; status: string; grand_total: string }[]; loading: boolean; error: ApiError | null; reload: () => void };
}) {
  const rows = (state.data ?? []).slice(0, 8);
  return (
    <Card title={title}>
      {state.loading && !state.data ? (
        <LoadingRows rows={3} />
      ) : state.error ? (
        <ErrorState error={state.error} onRetry={state.reload} compact />
      ) : rows.length === 0 ? (
        <div className="px-4 py-8 text-center text-[13px] text-fg-muted">None yet.</div>
      ) : (
        <ul className="divide-y divide-line">
          {rows.map((d) => (
            <li key={d.id}>
              <Link href={`/sales/${kind}/${d.id}`} className="flex items-center gap-3 px-4 py-2.5 text-[13px] hover:bg-bg-hover">
                <span className="font-medium">{d.number}</span>
                <span className="text-fg-subtle">{date(d.date)}</span>
                <StatusBadge status={d.status} />
                <span className="ml-auto tabular-nums">{money(d.grand_total)}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
