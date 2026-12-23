"use client";

import clsx from "clsx";
import { Bot, Mail, Plus, Search } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState, type ReactNode } from "react";
import { EmailOrderSheet } from "@/components/email-order";
import { CustomerSheet, ProductSheet, unitLabel } from "@/components/master-actions";
import { NewSalesOrderSheet } from "@/components/new-sales-order";
import { RecordPaymentSheet } from "@/components/record-payment";
import { Badge, Button, EmptyState, ErrorState, LoadingRows, PageHeader, StatusBadge, Tabs, UsageBar, statusLabel } from "@/components/ui";
import { listCustomers, listDocs, listItems, listPayments } from "@/lib/api";
import { date, money, toNumber } from "@/lib/format";
import { useApi, useHotkeys } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { CreditNote, Customer, DocKind, Invoice, Item, Payment, Quote, SalesOrder } from "@/lib/types";

type Tab = "quotes" | "sales_orders" | "invoices" | "credit_notes" | "payments" | "customers" | "products";
const TABS: { value: Tab; label: string; group?: string }[] = [
  { value: "sales_orders", label: "Sales orders", group: "Orders" },
  { value: "quotes", label: "Quotes", group: "Orders" },
  { value: "invoices", label: "Invoices", group: "Invoices" },
  { value: "credit_notes", label: "Credit notes", group: "Invoices" },
  { value: "payments", label: "Payments" },
  { value: "customers", label: "Customers" },
  { value: "products", label: "Products" },
];

export default function SalesPage() {
  return (
    <Suspense fallback={<LoadingRows rows={10} />}>
      <Sales />
    </Suspense>
  );
}

function Sales() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const { can } = useSession();
  const tab = (TABS.some((t) => t.value === params.get("tab")) ? params.get("tab") : "sales_orders") as Tab;
  const [newOrder, setNewOrder] = useState(params.get("new") === "1");
  const [fromEmail, setFromEmail] = useState(false);
  const [newPayment, setNewPayment] = useState(false);
  const [newCustomer, setNewCustomer] = useState(false);
  const [product, setProduct] = useState<Item | null | "new">(null);
  const [version, setVersion] = useState(0);
  const canCreateSO = can("o2c.create_sales_order");
  const canPay = can("o2c.record_payment");

  useEffect(() => {
    if (params.get("new") === "1") setNewOrder(true);
  }, [params]);

  const setTab = (t: Tab) => router.replace(`${pathname}?tab=${t}`, { scroll: false });

  useHotkeys({
    n: (e) => {
      if (!canCreateSO) return;
      e.preventDefault();
      setNewOrder(true);
    },
  });

  return (
    <div>
      <PageHeader
        title="Sales"
        actions={
          <>
            {tab === "payments" || tab === "invoices" ? (
              <Button onClick={() => setNewPayment(true)} disabled={!canPay} title={canPay ? undefined : "Your role can't record payments"}>
                Record payment
              </Button>
            ) : null}
            {tab === "customers" ? (
              <Button variant="primary" onClick={() => setNewCustomer(true)} disabled={!can("o2c.create_customer")}>
                <Plus className="size-3.5" /> New customer
              </Button>
            ) : tab === "products" ? (
              <Button variant="primary" onClick={() => setProduct("new")} disabled={!can("o2c.create_item")}>
                <Plus className="size-3.5" /> New product
              </Button>
            ) : (
              <>
                {canCreateSO && can("agents.run") ? (
                  <Button onClick={() => setFromEmail(true)}>
                    <Mail className="size-3.5" /> From an email
                  </Button>
                ) : null}
                <Button variant="primary" onClick={() => setNewOrder(true)} disabled={!canCreateSO} kbd="N" title={canCreateSO ? undefined : "Your role can't create sales orders"}>
                  <Plus className="size-3.5" /> New sales order
                </Button>
              </>
            )}
          </>
        }
      >
        <Tabs variant="line" className="mt-5" value={tab} onChange={setTab} tabs={TABS} />
      </PageHeader>

      <div key={`${tab}-${version}`}>
        {tab === "payments" ? <PaymentsList /> : tab === "customers" ? <CustomersList /> : tab === "products" ? <ProductsList onOpen={(it) => setProduct(can("o2c.update_item") ? it : null)} /> : <DocsList kind={tab} />}
      </div>

      <CustomerSheet open={newCustomer} onClose={() => setNewCustomer(false)} onDone={() => setVersion((v) => v + 1)} />
      <ProductSheet open={product !== null} item={product === "new" ? null : product} onClose={() => setProduct(null)} onDone={() => setVersion((v) => v + 1)} />
      <NewSalesOrderSheet
        open={newOrder}
        onClose={() => {
          setNewOrder(false);
          if (params.get("new")) router.replace(`${pathname}?tab=${tab}`, { scroll: false });
        }}
        onCreated={() => setVersion((v) => v + 1)}
      />
      <EmailOrderSheet open={fromEmail} onClose={() => setFromEmail(false)} onDone={() => setVersion((v) => v + 1)} />
      <RecordPaymentSheet open={newPayment} onClose={() => setNewPayment(false)} onRecorded={() => setVersion((v) => v + 1)} />
    </div>
  );
}

/* ------------------------------------------------------------------ shared toolbar */

function Toolbar({
  statuses,
  status,
  setStatus,
  query,
  setQuery,
  total,
  placeholder = "Search",
}: {
  statuses: [string, number][];
  status: string;
  setStatus: (s: string) => void;
  query: string;
  setQuery: (q: string) => void;
  total: number;
  placeholder?: string;
}) {
  return (
    <div className="flex flex-wrap items-center gap-2 px-5 py-3 md:px-8">
      <Tabs
        value={status}
        onChange={setStatus}
        tabs={[
          { value: "all", label: "All", count: total },
          ...statuses.map(([s, n]) => ({
            value: s,
            label: statusLabel(s),
            count: n,
          })),
        ]}
      />
      <div className="relative ml-auto w-full sm:w-64">
        <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-subtle" />
        <input className="input pl-8" placeholder={placeholder} value={query} onChange={(e) => setQuery(e.target.value)} />
      </div>
    </div>
  );
}

function useFiltered<T extends { status?: string }>(rows: T[] | undefined, text: (r: T) => string) {
  const [status, setStatus] = useState("all");
  const [query, setQuery] = useState("");
  const statuses = useMemo(() => {
    const m = new Map<string, number>();
    for (const r of rows ?? []) if (r.status) m.set(r.status, (m.get(r.status) ?? 0) + 1);
    return Array.from(m.entries());
  }, [rows]);
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (rows ?? []).filter((r) => (status === "all" || r.status === status) && (!q || text(r).toLowerCase().includes(q)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rows, status, query]);
  return { status, setStatus, query, setQuery, statuses, filtered };
}

function TableWrap({ children }: { children: ReactNode }) {
  return <div className="overflow-x-auto border-t border-line">{children}</div>;
}

/* ------------------------------------------------------------------ documents */

const KIND_EMPTY: Record<DocKind, string> = {
  quotes: "No quotes yet. The quote drafter turns enquiries into drafts for you to send.",
  sales_orders: "No sales orders yet. Add one, or paste a customer's email and Helmos prepares it.",
  invoices: "No invoices yet. Invoices are raised from delivered sales orders.",
  credit_notes: "No credit notes yet. Raise one from a posted invoice when goods come back or a price is reduced.",
};

function DocsList({ kind }: { kind: DocKind }) {
  const router = useRouter();
  const docs = useApi(() => listDocs(kind), [kind]);
  // Orders are listed by what they wait for: "completed" would hide that the money is still due.
  const rows = useMemo(() => {
    const all = docs.data as (Quote | SalesOrder | Invoice | CreditNote)[] | undefined;
    return kind === "sales_orders" ? all?.map((d) => ({ ...d, status: (d as SalesOrder).stage ?? d.status })) : all;
  }, [docs.data, kind]);
  const f = useFiltered(rows, (d) => `${d.number} ${d.customer_name} ${"customer_ref" in d ? d.customer_ref : ""}`);

  if (docs.loading && !docs.data) return <LoadingRows rows={10} />;
  if (docs.error) return <ErrorState error={docs.error} onRetry={docs.reload} />;
  if (!docs.data?.length) return <EmptyState title="Nothing here yet" hint={KIND_EMPTY[kind]} />;

  return (
    <>
      <Toolbar total={docs.data.length} placeholder="Search number or customer" {...f} />
      <TableWrap>
        <table className="table">
          <thead>
            <tr>
              <th className="pl-5 md:pl-8">Number</th>
              <th className="max-md:hidden">Date</th>
              <th className="max-md:hidden">Customer</th>
              {kind === "quotes" ? <th className="max-md:hidden">Valid until</th> : null}
              {kind === "sales_orders" ? <th className="max-md:hidden">Their ref</th> : null}
              {kind === "sales_orders" ? <th className="max-md:hidden">Deliver by</th> : null}
              {kind === "invoices" ? <th className="max-md:hidden">Due</th> : null}
              {kind === "credit_notes" ? <th className="max-md:hidden">Reason</th> : null}
              <th className="max-md:hidden">{kind === "sales_orders" ? "Waiting for" : "Status"}</th>
              {kind === "invoices" ? <th className="num max-md:hidden">Outstanding</th> : null}
              {kind === "credit_notes" ? <th className="num max-md:hidden">Not applied</th> : null}
              <th className="num pr-5 md:pr-8">Total</th>
            </tr>
          </thead>
          <tbody>
            {f.filtered.map((d) => {
              const inv = d as Invoice;
              const overdue = kind === "invoices" && (inv.overdue_days ?? 0) > 0 && toNumber(inv.outstanding) > 0;
              return (
                <tr key={d.id} className="row-link" onClick={() => router.push(`/sales/${kind}/${d.id}`)}>
                  <td className="pl-5 font-medium whitespace-nowrap md:pl-8">
                    <span className="inline-flex items-center gap-1.5">
                      {d.number}
                      {kind === "invoices" && inv.doc_kind === "debit_note" ? <Badge tone="info">debit note</Badge> : null}
                      {d.created_by.startsWith("agent:") ? (
                        <span title={`Created by the ${d.created_by.slice(6)} agent`}>
                          <Bot className="size-3.5 text-fg-subtle" />
                        </span>
                      ) : null}
                    </span>
                    {/* A phone has room for two columns, so the rest goes under them. */}
                    <span className="mt-0.5 block max-w-[52vw] truncate font-normal text-fg-muted md:hidden">{d.customer_name}</span>
                  </td>
                  <td className="whitespace-nowrap text-fg-muted max-md:hidden">{date(d.date)}</td>
                  <td className="max-w-[260px] truncate max-md:hidden">{d.customer_name}</td>
                  {kind === "quotes" ? <td className="whitespace-nowrap text-fg-muted max-md:hidden">{date((d as Quote).valid_until)}</td> : null}
                  {kind === "sales_orders" ? <td className="text-fg-muted max-md:hidden">{(d as SalesOrder).customer_ref || "—"}</td> : null}
                  {kind === "sales_orders" ? <td className="whitespace-nowrap text-fg-muted max-md:hidden">{date((d as SalesOrder).delivery_date)}</td> : null}
                  {kind === "invoices" ? (
                    <td className={clsx("whitespace-nowrap max-md:hidden", overdue ? "text-danger" : "text-fg-muted")}>
                      {date(inv.due_date)}
                      {overdue ? <span className="ml-1 text-[12px]">· {inv.overdue_days}d late</span> : null}
                    </td>
                  ) : null}
                  {kind === "credit_notes" ? <td className="text-fg-muted max-md:hidden">{(d as CreditNote).reason.replace(/_/g, " ")}</td> : null}
                  <td className="max-md:hidden">
                    <StatusBadge status={d.status} overdue={overdue} />
                  </td>
                  {kind === "invoices" ? <td className="num max-md:hidden">{toNumber(inv.outstanding) > 0 ? money(inv.outstanding) : "—"}</td> : null}
                  {kind === "credit_notes" ? <td className="num max-md:hidden">{toNumber((d as CreditNote).unapplied) > 0 ? <span className="text-warn">{money((d as CreditNote).unapplied)}</span> : "—"}</td> : null}
                  <td className="num pr-5 md:pr-8">
                    {money(d.grand_total)}
                    <span className="mt-0.5 flex justify-end md:hidden">
                      <StatusBadge status={d.status} overdue={overdue} />
                    </span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {f.filtered.length === 0 ? <div className="px-8 py-10 text-center text-[13px] text-fg-muted">Nothing matches these filters.</div> : null}
      </TableWrap>
    </>
  );
}

/* ------------------------------------------------------------------ payments */

function PaymentsList() {
  const router = useRouter();
  const pays = useApi(listPayments, []);
  const f = useFiltered(pays.data as (Payment & { status?: string })[] | undefined, (p) => `${p.number} ${p.customer_name} ${p.reference}`);
  if (pays.loading && !pays.data) return <LoadingRows rows={10} />;
  if (pays.error) return <ErrorState error={pays.error} onRetry={pays.reload} />;
  if (!pays.data?.length) return <EmptyState title="No payments recorded" hint="Record money received and Helmos allocates it to the oldest invoices." />;
  return (
    <>
      <Toolbar total={pays.data.length} placeholder="Search customer or reference" {...f} />
      <TableWrap>
        <table className="table">
          <thead>
            <tr>
              <th className="pl-5 md:pl-8">Receipt</th>
              <th>Date</th>
              <th>Customer</th>
              <th>Mode</th>
              <th>Reference</th>
              <th className="num">Unallocated</th>
              <th className="num pr-5 md:pr-8">Amount</th>
            </tr>
          </thead>
          <tbody>
            {f.filtered.map((p) => (
              <tr key={p.id} className="row-link" onClick={() => router.push(`/sales/customers/${p.customer_id}`)}>
                <td className="pl-5 font-medium md:pl-8">{p.number}</td>
                <td className="whitespace-nowrap text-fg-muted">{date(p.date)}</td>
                <td className="max-w-[260px] truncate">{p.customer_name}</td>
                <td className="text-fg-muted">{/^(upi|neft|rtgs|imps)$/i.test(p.mode) ? p.mode.toUpperCase() : p.mode.charAt(0).toUpperCase() + p.mode.slice(1)}</td>
                <td className="font-mono text-[12px] text-fg-muted">{p.reference || "—"}</td>
                <td className="num">{toNumber(p.unallocated) > 0 ? <span className="text-warn">{money(p.unallocated)}</span> : "—"}</td>
                <td className="num pr-5 md:pr-8">{money(p.amount)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableWrap>
    </>
  );
}

/* ------------------------------------------------------------------ customers */

function CustomersList() {
  const router = useRouter();
  const cs = useApi(() => listCustomers(), []);
  const rows = useMemo(
    () =>
      (cs.data ?? []).map((c) => ({
        ...c,
        status: c.credit_hold ? "on_hold" : "active",
      })),
    [cs.data],
  );
  const f = useFiltered<Customer & { status: string }>(rows, (c) => `${c.code} ${c.name} ${c.gstin ?? ""} ${c.aliases.join(" ")}`);
  if (cs.loading && !cs.data) return <LoadingRows rows={8} />;
  if (cs.error) return <ErrorState error={cs.error} onRetry={cs.reload} />;
  if (!cs.data?.length) return <EmptyState title="No customers yet" />;
  return (
    <>
      <Toolbar total={rows.length} placeholder="Search name or GSTIN" {...f} />
      <TableWrap>
        <table className="table">
          <thead>
            <tr>
              <th className="pl-5 md:pl-8">Customer</th>
              <th>GSTIN</th>
              <th className="num">Terms</th>
              <th>Credit used</th>
              <th className="num">Owes you</th>
              <th className="num pr-5 md:pr-8">Credit limit</th>
            </tr>
          </thead>
          <tbody>
            {f.filtered.map((c) => {
              const used = toNumber(c.credit_limit) > 0 ? toNumber(c.exposure) / toNumber(c.credit_limit) : 0;
              return (
                <tr key={c.id} className="row-link" onClick={() => router.push(`/sales/customers/${c.id}`)}>
                  <td className="pl-5 md:pl-8">
                    <div className="flex items-center gap-2">
                      <span className="font-medium">{c.name}</span>
                      {c.credit_hold ? <Badge tone="danger">on hold</Badge> : null}
                    </div>
                    <div className="text-[12px] text-fg-subtle">{c.code}</div>
                  </td>
                  <td className="font-mono text-[12px] text-fg-muted">{c.gstin || "—"}</td>
                  <td className="num text-fg-muted">{c.payment_terms_days}d</td>
                  <td>
                    <UsageBar ratio={used} />
                  </td>
                  <td className="num">{money(c.exposure)}</td>
                  <td className="num pr-5 md:pr-8">{toNumber(c.credit_limit) > 0 ? money(c.credit_limit) : "No limit"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </TableWrap>
    </>
  );
}

function ProductsList({ onOpen }: { onOpen: (it: Item) => void }) {
  const items = useApi(() => listItems(), []);
  const rows = useMemo(
    () =>
      (items.data ?? []).map((it) => ({
        ...it,
        status: it.is_active ? "active" : "inactive",
      })),
    [items.data],
  );
  const f = useFiltered<Item & { status: string }>(rows, (it) => `${it.sku} ${it.name} ${it.hsn}`);
  if (items.loading && !items.data) return <LoadingRows rows={8} />;
  if (items.error) return <ErrorState error={items.error} onRetry={items.reload} />;
  if (!items.data?.length) return <EmptyState title="No products yet" hint="Add what you sell, with its price and GST rate." />;
  return (
    <>
      <Toolbar total={rows.length} placeholder="Search name, code or HSN" {...f} />
      <TableWrap>
        <table className="table">
          <thead>
            <tr>
              <th className="pl-5 md:pl-8">Product</th>
              <th>HSN</th>
              <th>Unit</th>
              <th className="num">GST</th>
              <th className="num pr-5 md:pr-8">Price</th>
            </tr>
          </thead>
          <tbody>
            {f.filtered.map((it) => (
              <tr key={it.id} className="row-link" onClick={() => onOpen(it)}>
                <td className="pl-5 md:pl-8">
                  <div className="font-medium">{it.name}</div>
                  <div className="text-[12px] text-fg-subtle">{it.sku}</div>
                </td>
                <td className="text-fg-muted tabular-nums">{it.hsn}</td>
                <td className="text-fg-muted">{unitLabel(it.uom)}</td>
                <td className="num text-fg-muted">{toNumber(it.gst_rate)}%</td>
                <td className="num pr-5 md:pr-8">{money(it.rate)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableWrap>
    </>
  );
}
