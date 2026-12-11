"use client";

import { CalendarClock } from "lucide-react";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { BatchStateBadge, inventoryOff, InventoryOff, itemHref, Qty, StockError, StockTabs } from "@/components/stock";
import { Card, EmptyState, LoadingRows, PageHeader, Tabs } from "@/components/ui";
import { listBatches } from "@/lib/api";
import { date } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { BatchRow, BatchState } from "@/lib/types";

type Window = "all" | "30" | "90";
const WINDOWS: { value: Window; label: string }[] = [
  { value: "all", label: "All batches" },
  { value: "30", label: "Expiring in 30 days" },
  { value: "90", label: "Expiring in 90 days" },
];

const GROUPS: { state: BatchState; title: string; hint: string }[] = [
  { state: "expired", title: "Expired", hint: "Past the expiry date. Write these off with an adjustment." },
  { state: "expiring", title: "Expiring soon", hint: "Within 45 days of expiry. Sell or move these first." },
  { state: "ok", title: "Good", hint: "More than 45 days left, or no expiry date." },
];

function daysLeft(n: number | null): string {
  if (n === null) return "—";
  if (n < 0) return `${Math.abs(n).toLocaleString("en-IN")} day${n === -1 ? "" : "s"} ago`;
  if (n === 0) return "Today";
  return `${n.toLocaleString("en-IN")} day${n === 1 ? "" : "s"}`;
}

export default function BatchesPage() {
  const router = useRouter();
  const [win, setWin] = useState<Window>("all");
  const batches = useApi(() => listBatches(win === "all" ? undefined : Number(win)), [win]);
  const d = batches.data;
  const off = inventoryOff(batches.error);

  const groups = useMemo(() => {
    const by = new Map<BatchState, BatchRow[]>();
    for (const b of d?.batches ?? []) by.set(b.state, [...(by.get(b.state) ?? []), b]);
    return GROUPS.map((g) => ({ ...g, rows: by.get(g.state) ?? [] })).filter((g) => g.rows.length);
  }, [d]);

  return (
    <div>
      <PageHeader title="Stock" subtitle={d ? `Batches on hand and their expiry, as of ${date(d.as_of)}.` : "Batches on hand and their expiry."}>
        {off ? null : <StockTabs className="mt-4 -mb-1" />}
      </PageHeader>

      {off ? (
        <InventoryOff />
      ) : (
        <div className="space-y-6 px-5 py-6 md:px-8">
          <Tabs value={win} onChange={setWin} tabs={WINDOWS.map((w) => ({ ...w, count: w.value === win ? d?.batches.length : undefined }))} />

          {batches.loading && !d ? (
            <Card>
              <LoadingRows rows={8} />
            </Card>
          ) : batches.error ? (
            <Card>
              <StockError error={batches.error} onRetry={batches.reload} />
            </Card>
          ) : !groups.length ? (
            <Card>
              <EmptyState
                icon={<CalendarClock className="size-4" />}
                title={win === "all" ? "No batches on hand" : "Nothing expires in this window"}
                hint={win === "all" ? "Items tracked by batch show here once a receipt brings them in." : "Try a longer window."}
              />
            </Card>
          ) : (
            groups.map((g) => (
              <Card key={g.state} title={g.title} actions={<span className="hidden truncate text-[12px] text-fg-subtle sm:inline">{g.hint}</span>}>
                <div className="overflow-x-auto">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>Batch</th>
                        <th>Item</th>
                        <th>Warehouse</th>
                        <th className="num">Qty</th>
                        <th>Made</th>
                        <th>Expires</th>
                        <th className="num">Days left</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {g.rows.map((b) => (
                        <tr key={`${b.batch_id}-${b.warehouse}`} className="row-link" onClick={() => router.push(itemHref(b.sku))}>
                          <td className="font-mono text-[12px] font-medium">{b.batch}</td>
                          <td className="max-w-[320px]">
                            <div className="flex min-w-0 items-baseline gap-2">
                              <span className="font-mono text-[12px] text-fg-subtle">{b.sku}</span>
                              <span className="truncate">{b.name}</span>
                            </div>
                          </td>
                          <td className="font-mono text-[12px] text-fg-muted">{b.warehouse ?? "—"}</td>
                          <td className="num">
                            <Qty value={b.qty} uom={b.uom} />
                          </td>
                          <td className="whitespace-nowrap text-fg-muted">{date(b.mfg_date)}</td>
                          <td className="whitespace-nowrap">{date(b.expiry_date)}</td>
                          <td className={b.state === "expired" ? "num text-danger" : b.state === "expiring" ? "num text-warn" : "num text-fg-muted"}>{daysLeft(b.days_left)}</td>
                          <td>
                            <BatchStateBadge state={b.state} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Card>
            ))
          )}
        </div>
      )}
    </div>
  );
}
