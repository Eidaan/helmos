"use client";

import { Search, ShieldCheck } from "lucide-react";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { InspectionStatusBadge, inventoryOff, InventoryOff, ItemLink, Qty, StockError, StockTabs } from "@/components/stock";
import { Card, EmptyState, LoadingRows, PageHeader, Skeleton, Stat, Tabs } from "@/components/ui";
import { listInspections } from "@/lib/api";
import { date, moneyShort, qty, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";

type Filter = "open" | "rejected" | "decided" | "all";

export default function InspectionsPage() {
  const router = useRouter();
  const [filter, setFilter] = useState<Filter>("open");
  const [query, setQuery] = useState("");
  const list = useApi(() => listInspections(filter === "all" ? undefined : filter), [filter]);
  const d = list.data;
  const off = inventoryOff(list.error);

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (d?.lots ?? []).filter((r) => !q || `${r.number} ${r.sku} ${r.name} ${r.supplier} ${r.reference}`.toLowerCase().includes(q));
  }, [d, query]);

  return (
    <div>
      <PageHeader title="Stock" subtitle="Goods held in quality inspection, and what was rejected.">
        {off ? null : <StockTabs className="mt-4 -mb-1" />}
      </PageHeader>
      {off ? (
        <InventoryOff />
      ) : (
        <div className="space-y-6 px-5 py-6 md:px-8">
          {!d ? (
            list.error ? null : (
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                {Array.from({ length: 3 }).map((_, i) => (
                  <Skeleton key={i} className="h-[108px] rounded-xl" />
                ))}
              </div>
            )
          ) : (
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Stat label="Waiting for a decision" value={d.summary.open} tone={d.summary.open ? "warn" : undefined} hint={d.summary.open ? `${moneyShort(d.summary.open_value)} of stock not yet usable` : "Nothing waiting"} />
              <Stat label="Rejected stock held" value={d.summary.with_rejected_stock} tone={d.summary.with_rejected_stock ? "danger" : undefined} hint="Lots with blocked stock to return or scrap" />
              <Stat label="Decided" value={d.summary.decided} hint="All time" />
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2">
            <Tabs
              value={filter}
              onChange={setFilter}
              tabs={[
                { value: "open", label: "Waiting", count: d && filter === "open" ? d.lots.length : undefined },
                { value: "rejected", label: "Rejected stock" },
                { value: "decided", label: "Decided" },
                { value: "all", label: "All" },
              ]}
            />
            <div className="relative ml-auto w-full sm:w-64">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-subtle" />
              <input className="input pl-8" placeholder="Filter by lot, item or supplier" value={query} onChange={(e) => setQuery(e.target.value)} />
            </div>
          </div>

          <Card>
            {list.loading && !d ? (
              <LoadingRows rows={8} />
            ) : list.error ? (
              <StockError error={list.error} onRetry={list.reload} />
            ) : !rows.length ? (
              <EmptyState
                icon={<ShieldCheck className="size-4" />}
                title={filter === "open" ? "Nothing waiting for inspection" : "No inspection lots here"}
                hint="Turn on Inspect on receipt in an item's stock settings. Its goods receipts then wait here before they can be sold or used."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Lot</th>
                      <th>Item</th>
                      <th>Supplier</th>
                      <th className="num">Quantity</th>
                      <th className="num">Accepted</th>
                      <th className="num">Rejected</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => (
                      <tr key={r.id} className="row-link" onClick={() => router.push(`/stock/inspections/${r.id}`)}>
                        <td className="whitespace-nowrap">
                          <div className="font-mono text-[12px] font-medium">{r.number}</div>
                          <div className="text-[12px] text-fg-subtle">
                            {date(r.date)}
                            {r.age_days ? ` · ${r.age_days} day${r.age_days === 1 ? "" : "s"} waiting` : ""}
                          </div>
                        </td>
                        <td className="max-w-[280px]">
                          <ItemLink sku={r.sku} name={r.name} />
                          <div className="text-[12px] text-fg-subtle">
                            <span className="font-mono">{r.warehouse}</span>
                            {r.batch ? ` · batch ${r.batch}` : ""}
                          </div>
                        </td>
                        <td className="max-w-[200px] truncate text-fg-muted">{r.supplier || "—"}</td>
                        <td className="num">
                          <Qty value={r.qty} uom={r.uom} />
                        </td>
                        <td className="num text-fg-muted">{r.status === "decided" ? qty(r.accepted_qty) : "—"}</td>
                        <td className="num">
                          {r.status === "decided" && toNumber(r.rejected_qty) ? (
                            <span className="text-danger" title={r.defect || undefined}>
                              {qty(r.rejected_qty)}
                            </span>
                          ) : (
                            <span className="text-fg-subtle">—</span>
                          )}
                        </td>
                        <td>
                          <InspectionStatusBadge status={r.status} rejectedLeft={r.rejected_left} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      )}
    </div>
  );
}
