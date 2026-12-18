"use client";

import { Boxes, Plus, Search } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { NewStockEntrySheet } from "@/components/new-stock-entry";
import { cover, HeldNote, inventoryOff, InventoryOff, itemHref, Qty, StockError, StockStatusBadge, StockTabs, VALUATION_LABEL, ValuationLine, WarehouseSelect } from "@/components/stock";
import { Button, Card, EmptyState, LoadingRows, PageHeader, Skeleton, Stat, Tabs } from "@/components/ui";
import { getStock, getValuationCheck, listWarehouses } from "@/lib/api";
import { date, isoDay, money, moneyShort, qty } from "@/lib/format";
import { useApi, useHotkeys } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { StockStatus } from "@/lib/types";

type StatusFilter = "all" | StockStatus;

export default function StockPage() {
  const router = useRouter();
  const { can } = useSession();
  const [asOf, setAsOf] = useState("");
  const [warehouse, setWarehouse] = useState("");
  const [status, setStatus] = useState<StatusFilter>("all");
  const [query, setQuery] = useState("");
  const [creating, setCreating] = useState(false);
  const canCreate = can("inv.create_stock_entry");

  const stock = useApi(() => getStock({ as_of: asOf || undefined, warehouse: warehouse || undefined }), [asOf, warehouse]);
  const warehouses = useApi(listWarehouses, []);
  const valuation = useApi(getValuationCheck, []);
  const d = stock.data;
  const off = inventoryOff(stock.error) || inventoryOff(warehouses.error);

  useHotkeys({
    n: (e) => {
      if (!canCreate || off) return;
      e.preventDefault();
      setCreating(true);
    },
  });

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (d?.items ?? []).filter((r) => (status === "all" || r.status === status) && (!q || `${r.sku} ${r.name}`.toLowerCase().includes(q)));
  }, [d, status, query]);

  const manyWarehouses = (warehouses.data?.length ?? 0) > 1 && !warehouse;

  return (
    <div>
      <PageHeader
        title="Stock"
        subtitle="What is on hand, where it is and what it is worth."
        actions={
          off ? null : (
            <Button variant="primary" onClick={() => setCreating(true)} disabled={!canCreate} kbd="N" title={canCreate ? undefined : "Your role can't create stock entries"}>
              <Plus className="size-3.5" /> New stock entry
            </Button>
          )
        }
      >
        {off ? null : <StockTabs className="mt-4 -mb-1" />}
      </PageHeader>

      {off ? (
        <InventoryOff />
      ) : (
        <div className="space-y-6 px-5 py-6 md:px-8">
          {stock.error && !d ? (
            <Card>
              <StockError error={stock.error} onRetry={stock.reload} />
            </Card>
          ) : !d ? (
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              {Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-[108px] rounded-xl" />
              ))}
            </div>
          ) : (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                <Stat label="Stock value" value={moneyShort(d.total_value)} hint={`${VALUATION_LABEL[d.valuation] ?? d.valuation} · ${asOf ? `as of ${date(d.as_of)}` : "today"}`} />
                <Stat label="Out of stock" value={d.counts.out} tone={d.counts.out ? "danger" : undefined} hint={d.counts.out ? "Items with nothing on hand" : "Every item has stock"} />
                <Stat label="Low" value={d.counts.low} hint="At or below the reorder level" />
                <Stat label="In stock" value={d.counts.ok} hint={`${d.items.length.toLocaleString("en-IN")} stocked item${d.items.length === 1 ? "" : "s"}`} />
              </div>
              <ValuationLine check={valuation.data} />
              {d.held && d.held.items ? (
                <div className="text-[13px] text-fg-muted">
                  {d.held.items} item{d.held.items === 1 ? " has" : "s have"} stock held back: {qty(d.held.quality)} in quality inspection and {qty(d.held.blocked)} blocked.{" "}
                  <Link href="/stock/inspections" className="text-fg underline decoration-line-strong underline-offset-2 hover:decoration-accent">
                    Open quality
                  </Link>
                  . Status and days of cover count free stock only.
                </div>
              ) : null}
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2">
            <Tabs
              value={status}
              onChange={setStatus}
              tabs={[
                { value: "all", label: "All", count: d?.items.length },
                { value: "out", label: "Out of stock", count: d?.counts.out },
                { value: "low", label: "Low", count: d?.counts.low },
                { value: "ok", label: "In stock", count: d?.counts.ok },
              ]}
            />
            <div className="ml-auto flex flex-wrap items-center gap-2">
              <div className="w-[180px]">
                <WarehouseSelect warehouses={warehouses.data ?? []} value={warehouse} onChange={setWarehouse} placeholder="All warehouses" label="Warehouse" />
              </div>
              <div className="flex items-center gap-2 text-[13px] text-fg-muted">
                <span>As of</span>
                <div className="w-[152px]">
                  <input className="input" type="date" aria-label="As of" max={isoDay()} value={asOf} onChange={(e) => setAsOf(e.target.value)} />
                </div>
                {asOf ? (
                  <button className="hover:text-fg hover:underline" onClick={() => setAsOf("")}>
                    Today
                  </button>
                ) : null}
              </div>
              <div className="relative w-full sm:w-56">
                <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-subtle" />
                <input className="input pl-8" placeholder="Filter by SKU or name" value={query} onChange={(e) => setQuery(e.target.value)} />
              </div>
            </div>
          </div>

          <Card>
            {stock.loading && !d ? (
              <LoadingRows rows={10} />
            ) : stock.error ? (
              <StockError error={stock.error} onRetry={stock.reload} />
            ) : !d?.items.length ? (
              <EmptyState
                icon={<Boxes className="size-4" />}
                title="No stocked items yet"
                hint="Items marked as stocked appear here. Record opening stock with a receipt to start the stock ledger."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Item</th>
                      <th className="num">On hand</th>
                      <th className="num">Value</th>
                      <th className="num">Avg cost</th>
                      <th className="num">Reorder level</th>
                      <th className="num">Days of cover</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => (
                      <tr key={r.item_id} className="row-link" onClick={() => router.push(itemHref(r.sku))}>
                        <td className="max-w-[340px]">
                          <div className="flex min-w-0 items-baseline gap-2">
                            <span className="font-mono text-[12px] text-fg-subtle">{r.sku}</span>
                            <span className="truncate">{r.name}</span>
                          </div>
                        </td>
                        <td className="num align-top">
                          <Qty value={r.qty} uom={r.uom} signed />
                          <HeldNote quality={r.quality_qty} blocked={r.blocked_qty} uom={r.uom} />
                          {manyWarehouses && r.warehouses.length ? (
                            <div className="mt-0.5 text-[12px] text-fg-subtle">
                              {r.warehouses.map((w) => `${w.code} ${qty(w.qty)}`).join(" · ")}
                            </div>
                          ) : null}
                        </td>
                        <td className="num">{money(r.value)}</td>
                        <td className="num text-fg-muted">{r.avg_cost !== null ? money(r.avg_cost) : "—"}</td>
                        <td className="num text-fg-muted">{r.reorder_level !== null ? qty(r.reorder_level) : "—"}</td>
                        <td className="num text-fg-muted" title={r.days_of_cover !== null ? `Selling about ${qty(r.daily_usage)} ${r.uom} a day over the last 30 days` : "No sales in the last 30 days"}>
                          {cover(r.days_of_cover)}
                        </td>
                        <td>
                          <StockStatusBadge status={r.status} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {rows.length === 0 ? <div className="px-8 py-10 text-center text-[13px] text-fg-muted">Nothing matches these filters.</div> : null}
              </div>
            )}
          </Card>
        </div>
      )}

      <NewStockEntrySheet open={creating} onClose={() => setCreating(false)} />
    </div>
  );
}
