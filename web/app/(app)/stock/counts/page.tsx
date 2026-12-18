"use client";

import { ClipboardList, Plus } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { actorName } from "@/components/books";
import { NewStockCountSheet } from "@/components/quality-actions";
import { CountStatusBadge, inventoryOff, InventoryOff, StockError, StockTabs } from "@/components/stock";
import { Button, Card, EmptyState, LoadingRows, PageHeader, Tabs } from "@/components/ui";
import { listStockCounts, listWarehouses } from "@/lib/api";
import { date, money, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { StockCountStatus } from "@/lib/types";

type Filter = "all" | StockCountStatus;

export default function StockCountsPage() {
  const router = useRouter();
  const { can } = useSession();
  const [filter, setFilter] = useState<Filter>("all");
  const [creating, setCreating] = useState(false);
  const counts = useApi(() => listStockCounts(filter === "all" ? undefined : filter), [filter]);
  const warehouses = useApi(listWarehouses, []);
  const off = inventoryOff(counts.error);
  const canCreate = can("inv.create_stock_count");

  return (
    <div>
      <PageHeader
        title="Stock"
        subtitle="Physical counts: what the shelves hold against the books."
        actions={
          off ? null : (
            <Button variant="primary" onClick={() => setCreating(true)} disabled={!canCreate} title={canCreate ? undefined : "Your role can't start a count"}>
              <Plus className="size-3.5" /> New count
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
          <Tabs
            value={filter}
            onChange={setFilter}
            tabs={[
              { value: "all", label: "All" },
              { value: "open", label: "Counting" },
              { value: "counted", label: "Ready to post" },
              { value: "posted", label: "Posted" },
            ]}
          />
          <Card>
            {counts.loading && !counts.data ? (
              <LoadingRows rows={6} />
            ) : counts.error ? (
              <StockError error={counts.error} onRetry={counts.reload} />
            ) : !counts.data?.length ? (
              <EmptyState
                icon={<ClipboardList className="size-4" />}
                title="No physical counts yet"
                hint="Count a warehouse at least once a year, and the fast movers more often. Differences post as one adjustment with a full trail."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Count</th>
                      <th>Warehouse</th>
                      <th className="num">Lines</th>
                      <th className="num">Counted</th>
                      <th className="num">Differences</th>
                      <th className="num">Gain</th>
                      <th className="num">Loss</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {counts.data.map((c) => (
                      <tr key={c.id} className="row-link" onClick={() => router.push(`/stock/counts/${c.id}`)}>
                        <td className="whitespace-nowrap">
                          <div className="font-mono text-[12px] font-medium">{c.number}</div>
                          <div className="max-w-[280px] truncate text-[12px] text-fg-subtle">
                            {date(c.date)} · {c.notes || actorName(c.created_by)}
                          </div>
                        </td>
                        <td className="font-mono text-[12px]">{c.warehouse}</td>
                        <td className="num">{c.lines}</td>
                        <td className="num text-fg-muted">
                          {c.counted} of {c.lines}
                        </td>
                        <td className="num">{c.differences || <span className="text-fg-subtle">—</span>}</td>
                        <td className="num text-ok">{toNumber(c.gain_value) ? money(c.gain_value) : <span className="text-fg-subtle">—</span>}</td>
                        <td className="num text-danger">{toNumber(c.loss_value) ? money(c.loss_value) : <span className="text-fg-subtle">—</span>}</td>
                        <td>
                          <CountStatusBadge status={c.status} />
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
      <NewStockCountSheet
        open={creating}
        onClose={() => setCreating(false)}
        warehouses={warehouses.data ?? []}
        onDone={(id) => {
          counts.reload();
          router.push(`/stock/counts/${id}`);
        }}
      />
    </div>
  );
}
