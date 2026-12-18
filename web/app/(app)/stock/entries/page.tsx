"use client";

import { ArrowRight, Bot, Plus, Search, Truck } from "lucide-react";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { NewStockEntrySheet } from "@/components/new-stock-entry";
import { EntryKindBadge, EntryStatusBadge, inventoryOff, InventoryOff, StockError, StockTabs } from "@/components/stock";
import { Button, Card, EmptyState, LoadingRows, PageHeader, Tabs } from "@/components/ui";
import { listStockEntries } from "@/lib/api";
import { date, humanize, money } from "@/lib/format";
import { useApi, useHotkeys } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { StockEntryKind, StockEntryStatus, StockEntrySummary } from "@/lib/types";

type KindFilter = "all" | StockEntryKind;
type StatusFilter = "all" | StockEntryStatus;

const KINDS: { value: KindFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "receipt", label: "Receipts" },
  { value: "transfer", label: "Transfers" },
  { value: "adjustment", label: "Adjustments" },
];

const LIMIT = 500;

/** MAIN, MAIN to DEPOT. */
function Warehouses({ e }: { e: StockEntrySummary }) {
  if (e.kind === "transfer") {
    return (
      <span className="inline-flex items-center gap-1 font-mono text-[12px]">
        {e.from_warehouse ?? "—"}
        <ArrowRight className="size-3 text-fg-subtle" />
        {e.to_warehouse ?? "—"}
      </span>
    );
  }
  return <span className="font-mono text-[12px]">{e.to_warehouse ?? e.from_warehouse ?? "—"}</span>;
}

function detail(e: StockEntrySummary): string {
  if (e.kind === "adjustment") return [e.reason_label, e.reason].filter(Boolean).join(" · ");
  if (e.kind === "receipt") return [e.supplier, e.reference].filter(Boolean).join(" · ");
  return e.reference;
}

export default function StockEntriesPage() {
  const router = useRouter();
  const { can } = useSession();
  const [kind, setKind] = useState<KindFilter>("all");
  const [status, setStatus] = useState<StatusFilter>("all");
  const [query, setQuery] = useState("");
  const [creating, setCreating] = useState(false);
  const canCreate = can("inv.create_stock_entry");

  const entries = useApi(
    () => listStockEntries({ kind: kind === "all" ? undefined : kind, status: status === "all" ? undefined : status, limit: LIMIT }),
    [kind, status],
  );
  const off = inventoryOff(entries.error);

  useHotkeys({
    n: (e) => {
      if (!canCreate || off) return;
      e.preventDefault();
      setCreating(true);
    },
  });

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (entries.data ?? []).filter((e) => !q || `${e.number} ${e.supplier} ${e.reference} ${e.reason}`.toLowerCase().includes(q));
  }, [entries.data, query]);

  const filtersOn = kind !== "all" || status !== "all";

  return (
    <div>
      <PageHeader
        title="Stock"
        subtitle="Receipts, transfers and adjustments. Drafts move nothing until they are submitted."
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
        <>
          <div className="flex flex-wrap items-center gap-2 px-5 py-3 md:px-8">
            <Tabs value={kind} onChange={setKind} tabs={KINDS} />
            <div className="ml-auto flex flex-wrap items-center gap-2">
              <div className="w-[150px]">
                <select className="input" aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value as StatusFilter)}>
                  <option value="all">Any status</option>
                  <option value="draft">Draft</option>
                  <option value="submitted">Submitted</option>
                  <option value="cancelled">Cancelled</option>
                </select>
              </div>
              <div className="relative w-full sm:w-56">
                <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-subtle" />
                <input className="input pl-8" placeholder="Filter by number, supplier or reason" value={query} onChange={(e) => setQuery(e.target.value)} />
              </div>
            </div>
          </div>

          {entries.loading && !entries.data ? (
            <LoadingRows rows={10} />
          ) : entries.error ? (
            <Card className="mx-5 md:mx-8">
              <StockError error={entries.error} onRetry={entries.reload} />
            </Card>
          ) : !entries.data?.length ? (
            <EmptyState
              icon={<Truck className="size-4" />}
              title={filtersOn ? "No stock entries match" : "No stock entries yet"}
              hint={filtersOn ? "Try another kind or status." : "Record goods coming in with a receipt, move them with a transfer, and correct counts with an adjustment."}
              action={
                !filtersOn && canCreate ? (
                  <Button variant="primary" onClick={() => setCreating(true)}>
                    <Plus className="size-3.5" /> New stock entry
                  </Button>
                ) : undefined
              }
            />
          ) : (
            <div className="overflow-x-auto border-t border-line">
              <table className="table">
                <thead>
                  <tr>
                    <th className="pl-5 md:pl-8">Number</th>
                    <th>Date</th>
                    <th>Kind</th>
                    <th>Warehouse</th>
                    <th>Details</th>
                    <th className="num">Lines</th>
                    <th>Status</th>
                    <th className="num pr-5 md:pr-8">Value</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((e) => (
                    <tr key={e.id} className="row-link" onClick={() => router.push(`/stock/entries/${e.id}`)}>
                      <td className="pl-5 font-medium whitespace-nowrap md:pl-8">
                        <span className="inline-flex items-center gap-1.5">
                          {e.number}
                          {e.created_by.startsWith("agent:") ? (
                            <span title={`Drafted by the ${humanize(e.created_by.slice(6)).toLowerCase()} agent`}>
                              <Bot className="size-3.5 text-fg-subtle" />
                            </span>
                          ) : null}
                        </span>
                      </td>
                      <td className="whitespace-nowrap text-fg-muted">{date(e.date)}</td>
                      <td>
                        <EntryKindBadge kind={e.kind} purpose={e.purpose} />
                      </td>
                      <td className="whitespace-nowrap">
                        <Warehouses e={e} />
                      </td>
                      <td className="max-w-[320px] truncate text-fg-muted">{detail(e) || "—"}</td>
                      <td className="num text-fg-muted">{e.lines}</td>
                      <td>
                        <EntryStatusBadge status={e.status} />
                      </td>
                      <td className="num pr-5 md:pr-8">{e.status === "draft" ? <span className="text-fg-subtle">—</span> : money(e.value)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {rows.length === 0 ? <div className="px-8 py-10 text-center text-[13px] text-fg-muted">Nothing matches this filter.</div> : null}
              {entries.data.length === LIMIT ? (
                <div className="border-t border-line px-5 py-3 text-[12px] text-fg-subtle md:px-8">Showing the latest {LIMIT.toLocaleString("en-IN")} entries.</div>
              ) : null}
            </div>
          )}
        </>
      )}

      <NewStockEntrySheet open={creating} onClose={() => setCreating(false)} />
    </div>
  );
}
