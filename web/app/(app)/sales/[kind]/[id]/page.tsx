"use client";

import clsx from "clsx";
import { Bot, Plus } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { ActivityTimeline } from "@/components/activity";
import { NewSalesOrderSheet } from "@/components/new-sales-order";
import { RecordPaymentSheet } from "@/components/record-payment";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, EmptyState, ErrorState, KV, LoadingRows, PageHeader, Section, Stat, StatusBadge, UsageBar } from "@/components/ui";
import { ApiError, getCustomer, getDoc, listDocs, submitSalesOrder } from "@/lib/api";
import { date, humanize, money, qty, rate, stateName, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { DocDetail, DocKind } from "@/lib/types";

const KIND_LABEL: Record<DocKind, string> = { quotes: "Quote", sales_orders: "Sales order", invoices: "Invoice" };

export default function SalesDetailPage() {
  const params = useParams<{ kind: string; id: string }>();
  if (params.kind === "customers") return <CustomerView id={params.id} />;
  if (params.kind === "quotes" || params.kind === "sales_orders" || params.kind === "invoices") return <DocView kind={params.kind} id={params.id} />;
  return <EmptyState title="Unknown page" hint="That kind of record doesn't exist." action={<Link href="/sales">Back to sales</Link>} />;
}

/* ------------------------------------------------------------------ documents */

function DocView({ kind, id }: { kind: DocKind; id: string }) {
  const doc = useApi(() => getDoc(kind, id), [kind, id]);
  const { can } = useSession();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const [paying, setPaying] = useState(false);
  const d = doc.data;

  if (doc.loading && !d) return <LoadingRows rows={12} />;
  if (doc.error || !d) return <ErrorState error={doc.error} onRetry={doc.reload} />;

  const confirmOrder = async () => {
    setBusy(true);
    try {
      const out = await submitSalesOrder(d.id);
      if (out.status === "pending_approval") {
        toast.show({ tone: "info", title: "Waiting for approval", body: out.rules.join(" ") || undefined, href: out.inbox_item_id ? `/?item=${out.inbox_item_id}` : undefined, hrefLabel: "Open the inbox item" });
      } else toast.ok(`Sales order ${String(out.result.number ?? d.number)} confirmed`);
      doc.reload();
    } catch (e) {
      toast.error("Couldn't confirm the order", e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setBusy(false);
    }
  };

  const overdue = kind === "invoices" && toNumber(d.outstanding) > 0 && !!d.due_date && new Date(`${d.due_date}T00:00:00`) < new Date(new Date().toDateString());
  const agent = d.created_by.startsWith("agent:") ? d.created_by.slice(6) : null;

  return (
    <div>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            {d.number}
            <StatusBadge status={d.status} overdue={overdue} />
          </span>
        }
        subtitle={
          <>
            {KIND_LABEL[kind]} for{" "}
            <Link href={`/sales/customers/${d.customer_id}`} className="text-fg hover:underline">
              {d.customer_name}
            </Link>
          </>
        }
        actions={
          <>
            {kind === "sales_orders" && d.status === "draft" && can("o2c.submit_sales_order") ? (
              <Button variant="primary" loading={busy} onClick={confirmOrder}>
                Confirm order
              </Button>
            ) : null}
            {kind === "invoices" && toNumber(d.outstanding) > 0 && can("o2c.record_payment") ? <Button onClick={() => setPaying(true)}>Record payment</Button> : null}
          </>
        }
        back={{ href: `/sales?tab=${kind}`, label: `All ${KIND_LABEL[kind].toLowerCase()}s` }}
      />

      <div className="grid gap-6 px-5 py-6 md:px-8 xl:grid-cols-[1fr_320px]">
        <div className="min-w-0 space-y-6">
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
                        ["Source", d.source ? humanize(d.source) : "—"],
                      ] as [string, string][])
                    : []),
                  ...(kind === "invoices"
                    ? ([
                        ["Due", <span key="due" className={clsx(overdue && "text-danger")}>{date(d.due_date)}</span>],
                        ["Outstanding", <span key="out" className="tabular-nums">{money(d.outstanding)}</span>],
                        ["Last reminder", d.last_reminder_on ? date(d.last_reminder_on) : "None sent"],
                      ] as [string, React.ReactNode][])
                    : []),
                  ["Place of supply", stateName(d.place_of_supply)],
                  [
                    "Created by",
                    agent ? (
                      <Link key="agent" href={`/agents/${agent}`} className="inline-flex items-center gap-1 hover:underline">
                        <Bot className="size-3.5 text-accent" /> {humanize(agent)} agent
                      </Link>
                    ) : (
                      "A person"
                    ),
                  ],
                  ...(d.notes ? ([["Notes", d.notes]] as [string, string][]) : []),
                ]}
              />
            </div>
          </Card>

          <Lines doc={d} kind={kind} />
          <Totals doc={d} kind={kind} />
          <Related doc={d} kind={kind} />
        </div>

        <aside className="min-w-0">
          <Section title="Activity" className="mt-0">
            <ActivityTimeline events={[...(d.activity ?? [])].sort((a, b) => b.seq - a.seq)} />
          </Section>
        </aside>
      </div>
      <RecordPaymentSheet open={paying} onClose={() => setPaying(false)} onRecorded={doc.reload} customerId={d.customer_id} />
    </div>
  );
}

function Lines({ doc, kind }: { doc: DocDetail; kind: DocKind }) {
  const igst = toNumber(doc.igst) > 0;
  return (
    <Card title={`Lines (${doc.lines.length})`}>
      <div className="overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th className="w-8">#</th>
              <th>Item</th>
              <th>HSN</th>
              <th className="num">Qty</th>
              {kind === "sales_orders" ? <th className="num">Delivered</th> : null}
              <th className="num">Rate</th>
              <th className="num">Disc</th>
              <th className="num">Taxable</th>
              <th className="num">GST</th>
              <th className="num">{igst ? "IGST" : "CGST + SGST"}</th>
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
    for (const l of doc.lines) {
      const k = String(toNumber(l.gst_rate));
      const r = m.get(k) ?? { taxable: 0, cgst: 0, sgst: 0, igst: 0 };
      r.taxable += toNumber(l.taxable);
      r.cgst += toNumber(l.cgst);
      r.sgst += toNumber(l.sgst);
      r.igst += toNumber(l.igst);
      m.set(k, r);
    }
    return Array.from(m.entries()).sort((a, b) => Number(a[0]) - Number(b[0]));
  }, [doc.lines]);

  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_300px]">
      <Card title={`GST breakup · ${igst ? "inter-state (IGST)" : "intra-state (CGST + SGST)"}`}>
        <div className="overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th>Rate</th>
                <th className="num">Taxable value</th>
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
                    {r}%{!igst ? <span className="text-fg-subtle"> ({Number(r) / 2}% + {Number(r) / 2}%)</span> : null}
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
          <TotalRow label="Taxable value" value={money(doc.subtotal)} />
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
            <TotalRow label="Grand total" value={money(doc.grand_total)} strong />
          </div>
          {kind === "invoices" ? (
            <>
              <TotalRow label="Paid" value={money(toNumber(doc.grand_total) - toNumber(doc.outstanding))} muted />
              <TotalRow label="Outstanding" value={money(doc.outstanding)} strong={toNumber(doc.outstanding) > 0} />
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
      <span className={clsx("tabular-nums", strong && "text-[15px] font-semibold", muted && "text-fg-muted")}>{value}</span>
    </div>
  );
}

function Related({ doc, kind }: { doc: DocDetail; kind: DocKind }) {
  const rows: { href?: string; label: string; status: string; amount?: string; date?: string }[] = [];
  if (kind === "sales_orders") {
    if (doc.quote_id) rows.push({ href: `/sales/quotes/${doc.quote_id}`, label: "From quote", status: "" });
    for (const x of doc.deliveries ?? []) rows.push({ label: `Delivery ${x.number}`, status: x.status, date: x.date });
    for (const x of doc.invoices ?? []) rows.push({ href: `/sales/invoices/${x.id}`, label: `Invoice ${x.number}`, status: x.status, amount: x.grand_total });
  }
  if (kind === "invoices" && doc.sales_order_id) rows.push({ href: `/sales/sales_orders/${doc.sales_order_id}`, label: "Sales order", status: "" });
  if (!rows.length) return null;
  return (
    <Card title="Related">
      <ul className="divide-y divide-line">
        {rows.map((r, i) => {
          const inner = (
            <>
              <span className="font-medium">{r.label}</span>
              {r.date ? <span className="text-fg-subtle">{date(r.date)}</span> : null}
              {r.status ? <StatusBadge status={r.status} /> : null}
              {r.amount ? <span className="ml-auto tabular-nums">{money(r.amount)}</span> : null}
            </>
          );
          return (
            <li key={i}>
              {r.href ? (
                <Link href={r.href} className="flex items-center gap-3 px-4 py-2.5 text-[13px] hover:bg-bg-hover">
                  {inner}
                </Link>
              ) : (
                <div className="flex items-center gap-3 px-4 py-2.5 text-[13px]">{inner}</div>
              )}
            </li>
          );
        })}
      </ul>
    </Card>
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
          <Stat label="Exposure" value={money(x.exposure)} hint={`${x.open_invoices.length} open invoice${x.open_invoices.length === 1 ? "" : "s"}`} />
          <Stat label="Overdue" value={money(overdueAmt)} tone={overdueAmt > 0 ? "danger" : undefined} hint={`${overdue.length} past due`} />
          <Stat label="Credit limit" value={limit > 0 ? money(limit) : "No limit"} hint={limit > 0 ? <UsageBar ratio={exposure / limit} wide /> : undefined} />
          <Stat label="Available credit" value={limit > 0 ? money(Math.max(0, limit - exposure)) : "—"} hint={`${x.payment_terms_days} day terms`} />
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
                  ["GSTIN", <span key="g" className="font-mono text-[12.5px]">{x.gstin || "—"}</span>],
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

        <div className="grid gap-6 lg:grid-cols-2">
          <MiniDocs title="Sales orders" kind="sales_orders" state={orders} />
          <MiniDocs title="Quotes" kind="quotes" state={quotes} />
        </div>
      </div>
      <NewSalesOrderSheet open={newOrder} onClose={() => setNewOrder(false)} customerId={x.id} onCreated={() => orders.reload()} />
      <RecordPaymentSheet open={paying} onClose={() => setPaying(false)} customerId={x.id} onRecorded={c.reload} />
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
