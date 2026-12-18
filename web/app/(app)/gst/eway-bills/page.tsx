"use client";

import { Search, Truck } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { Note } from "@/components/books-actions";
import { GenerateEWaySheet, type EWayInvoice } from "@/components/eway-actions";
import { EWAY_LABEL, EWayBadge, ewayNumber, GstTabs } from "@/components/gst";
import { Badge, Button, Card, EmptyState, ErrorState, LoadingRows, PageHeader, Section, Tabs } from "@/components/ui";
import { listEWayBills } from "@/lib/api";
import { date, dateTime, money, stateName } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import { EWAY_STATUSES, type EWayRow, type EWayStatus } from "@/lib/types";

type Filter = "all" | EWayStatus;
const WINDOWS = [30, 60, 90, 180];

/** Hours left as a short phrase, warning when under a day. */
function leftLabel(r: EWayRow): { text: string; className: string } {
  if (r.status === "part_a") return { text: "Waiting for vehicle", className: "text-warn" };
  if (r.status === "cancelled") return { text: "—", className: "text-fg-subtle" };
  if (r.status === "expired") return { text: "Expired", className: "text-danger" };
  const h = r.hours_left ?? 0;
  if (h < 24) return { text: `${Math.max(Math.floor(h), 0)} h left`, className: "text-warn" };
  return { text: `${Math.floor(h / 24)} d ${Math.floor(h % 24)} h left`, className: "text-fg-muted" };
}

export default function EWayBillsPage() {
  const router = useRouter();
  const { can } = useSession();
  const [days, setDays] = useState(60);
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");
  const [generating, setGenerating] = useState<EWayInvoice | null>(null);
  const list = useApi(() => listEWayBills({ days }), [days]);
  const d = list.data;
  const canGenerate = can("gst.generate_eway_bill") && !!d?.enabled;

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (d?.bills ?? []).filter((r) => (filter === "all" || r.status === filter) && (!q || `${r.number} ${r.invoice} ${r.customer} ${r.vehicle_no ?? ""}`.toLowerCase().includes(q)));
  }, [d, filter, query]);
  const total = d ? Object.values(d.counts).reduce((s, n) => s + n, 0) : undefined;

  return (
    <div>
      <PageHeader
        title="GST"
        subtitle={d ? `E-way bills for goods that move with an invoice above ${money(d.threshold)}. Each is valid one day for every ${d.km_per_day} km.` : "E-way bills for goods that move with an invoice."}
        actions={d?.enabled && d.mode === "sandbox" ? <Badge tone="info">Sandbox</Badge> : null}
      >
        <GstTabs className="mt-4 -mb-1" />
      </PageHeader>

      {d && !d.enabled ? (
        <div className="px-5 pt-4 md:px-8">
          <Note tone="neutral">E-way bills are turned off for this company. Turn them on in the company settings.</Note>
        </div>
      ) : null}

      {list.loading && !d ? (
        <LoadingRows rows={10} />
      ) : list.error ? (
        <Card className="mx-5 mt-4 md:mx-8">
          <ErrorState error={list.error} onRetry={list.reload} />
        </Card>
      ) : d ? (
        <>
          {d.pending.length ? (
            <div className="px-5 pt-5 md:px-8">
              <Section title={`Invoices that need an e-way bill (${d.pending.length})`} className="mt-0">
                <Card>
                  <div className="overflow-x-auto">
                    <table className="table">
                      <thead>
                        <tr>
                          <th>Invoice</th>
                          <th>Date</th>
                          <th>Customer</th>
                          <th>Ship to</th>
                          <th className="num">Value</th>
                          <th />
                        </tr>
                      </thead>
                      <tbody>
                        {d.pending.map((p) => (
                          <tr key={p.invoice_id}>
                            <td className="font-medium whitespace-nowrap">
                              <Link href={`/sales/invoices/${p.invoice_id}`} className="hover:underline">
                                {p.number}
                              </Link>
                            </td>
                            <td className="whitespace-nowrap text-fg-muted">{date(p.date)}</td>
                            <td className="max-w-[280px] truncate">{p.customer}</td>
                            <td className="whitespace-nowrap text-fg-muted">{stateName(p.place_of_supply)}</td>
                            <td className="num">{money(p.grand_total)}</td>
                            <td className="text-right">
                              {canGenerate ? (
                                <Button size="sm" variant="primary" onClick={() => setGenerating({ invoice_id: p.invoice_id, number: p.number, customer: p.customer, grand_total: p.grand_total, date: p.date, place_of_supply: p.place_of_supply })}>
                                  Generate
                                </Button>
                              ) : null}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </Card>
              </Section>
            </div>
          ) : null}

          <div className="flex flex-wrap items-center gap-2 px-5 py-3 md:px-8">
            <Tabs
              value={filter}
              onChange={setFilter}
              tabs={[{ value: "all" as Filter, label: "All", count: total }, ...EWAY_STATUSES.map((s) => ({ value: s as Filter, label: EWAY_LABEL[s].label, count: d.counts[s] ?? 0 }))]}
            />
            <div className="ml-auto flex flex-wrap items-center gap-2">
              <div className="w-[150px]">
                <select className="input" aria-label="Bills from" value={days} onChange={(e) => setDays(Number(e.target.value))}>
                  {WINDOWS.map((n) => (
                    <option key={n} value={n}>
                      Last {n} days
                    </option>
                  ))}
                </select>
              </div>
              <div className="relative w-full sm:w-56">
                <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-subtle" />
                <input className="input pl-8" placeholder="Number, invoice or vehicle" value={query} onChange={(e) => setQuery(e.target.value)} />
              </div>
            </div>
          </div>

          {!d.bills.length ? (
            <EmptyState icon={<Truck className="size-4" />} title="No e-way bills yet" hint={`E-way bills generated in the last ${days} days appear here.`} />
          ) : (
            <div className="overflow-x-auto border-t border-line">
              <table className="table">
                <thead>
                  <tr>
                    <th className="pl-5 md:pl-8">E-way bill</th>
                    <th>Invoice</th>
                    <th>Customer</th>
                    <th>Vehicle</th>
                    <th className="num">Distance</th>
                    <th className="num">Value</th>
                    <th>Status</th>
                    <th className="pr-5 md:pr-8">Valid until</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => {
                    const left = leftLabel(r);
                    return (
                      <tr key={r.id} className="row-link" onClick={() => router.push(`/gst/eway-bills/${r.id}`)}>
                        <td className="pl-5 font-mono text-[12px] whitespace-nowrap md:pl-8">{ewayNumber(r.number)}</td>
                        <td className="whitespace-nowrap">{r.invoice}</td>
                        <td className="max-w-[240px] truncate">
                          {r.customer}
                          {r.to_place ? <div className="truncate text-[12px] text-fg-subtle">to {r.to_place}</div> : null}
                        </td>
                        <td className="font-mono text-[12px] whitespace-nowrap">{r.vehicle_no ?? <span className="text-fg-subtle">—</span>}</td>
                        <td className="num">{r.distance_km} km</td>
                        <td className="num">{money(r.value)}</td>
                        <td>
                          <EWayBadge status={r.status} />
                        </td>
                        <td className="pr-5 whitespace-nowrap md:pr-8">
                          <div className="tabular-nums">{r.valid_until ? dateTime(r.valid_until) : "—"}</div>
                          <div className={`text-[12px] ${left.className}`}>{left.text}</div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              {rows.length === 0 ? <div className="px-8 py-10 text-center text-[13px] text-fg-muted">Nothing matches this filter.</div> : null}
            </div>
          )}
        </>
      ) : null}

      <GenerateEWaySheet open={!!generating} onClose={() => setGenerating(null)} invoice={generating} kmPerDay={d?.km_per_day} onDone={list.reload} />
    </div>
  );
}
