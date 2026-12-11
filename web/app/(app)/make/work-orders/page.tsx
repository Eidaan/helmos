"use client";

import { ClipboardList, Plus, Search } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { LateBadge, MakeError, MakeTabs, MfgOff, mfgOff, Progress, workOrderHref, WorkOrderStatusBadge } from "@/components/make";
import { NewWorkOrderSheet } from "@/components/make-actions";
import { ItemLink } from "@/components/stock";
import { Button, Card, EmptyState, LoadingRows, PageHeader, Tabs } from "@/components/ui";
import { listWorkOrders } from "@/lib/api";
import { date, money, toNumber } from "@/lib/format";
import { useApi, useHotkeys } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { WorkOrderFilter } from "@/lib/types";

const FILTERS: { value: WorkOrderFilter; label: string }[] = [
  { value: "open", label: "Open" },
  { value: "draft", label: "Draft" },
  { value: "released", label: "Released" },
  { value: "in_progress", label: "In progress" },
  { value: "completed", label: "Completed" },
  { value: "closed", label: "Closed" },
  { value: "cancelled", label: "Cancelled" },
];

const EMPTY: Record<WorkOrderFilter, string> = {
  open: "No open work orders",
  draft: "No draft work orders",
  released: "No released work orders",
  in_progress: "Nothing in progress",
  completed: "No completed work orders waiting to close",
  closed: "No closed work orders",
  cancelled: "No cancelled work orders",
};

const LIMIT = 500;

export default function WorkOrdersPage() {
  return (
    <Suspense fallback={<LoadingRows rows={10} />}>
      <WorkOrders />
    </Suspense>
  );
}

function WorkOrders() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const { can } = useSession();
  const status = (FILTERS.some((f) => f.value === params.get("status")) ? params.get("status") : "open") as WorkOrderFilter;
  const [query, setQuery] = useState("");
  const [creating, setCreating] = useState(params.get("new") === "1");
  const canCreate = can("mfg.create_work_order");

  useEffect(() => {
    if (params.get("new") === "1") setCreating(true);
  }, [params]);

  const setStatus = (s: WorkOrderFilter) => router.replace(s === "open" ? pathname : `${pathname}?status=${s}`, { scroll: false });

  const orders = useApi(() => listWorkOrders({ status, limit: LIMIT }), [status]);
  const off = mfgOff(orders.error);

  useHotkeys({
    n: (e) => {
      if (!canCreate || off) return;
      e.preventDefault();
      setCreating(true);
    },
  });

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (orders.data ?? []).filter((w) => !q || `${w.number} ${w.item.sku} ${w.item.name} ${w.sales_order ?? ""}`.toLowerCase().includes(q));
  }, [orders.data, query]);

  const closeSheet = () => {
    setCreating(false);
    if (params.get("new")) router.replace(status === "open" ? pathname : `${pathname}?status=${status}`, { scroll: false });
  };

  return (
    <div>
      <PageHeader
        title="Make"
        subtitle="Work orders plan what to make. Drafts move nothing until they are released and materials are issued."
        actions={
          off ? null : (
            <Button variant="primary" onClick={() => setCreating(true)} disabled={!canCreate} kbd="N" title={canCreate ? undefined : "Your role can't create work orders"}>
              <Plus className="size-3.5" /> New work order
            </Button>
          )
        }
      >
        {off ? null : <MakeTabs className="mt-4 -mb-1" />}
      </PageHeader>

      {off ? (
        <MfgOff />
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2 px-5 py-3 md:px-8">
            <Tabs value={status} onChange={setStatus} tabs={FILTERS} />
            <div className="relative ml-auto w-full sm:w-64">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-subtle" />
              <input className="input pl-8" placeholder="Filter by number, item or order" value={query} onChange={(e) => setQuery(e.target.value)} />
            </div>
          </div>

          {orders.loading && !orders.data ? (
            <LoadingRows rows={10} />
          ) : orders.error ? (
            <Card className="mx-5 md:mx-8">
              <MakeError error={orders.error} onRetry={orders.reload} />
            </Card>
          ) : !orders.data?.length ? (
            <EmptyState
              icon={<ClipboardList className="size-4" />}
              title={EMPTY[status]}
              hint={status === "open" ? "Draft a work order from the plan on the overview, or start one for any item with a bill of materials." : "Try another status."}
              action={
                status === "open" && canCreate ? (
                  <Button variant="primary" onClick={() => setCreating(true)}>
                    <Plus className="size-3.5" /> New work order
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
                    <th>Item</th>
                    <th className="num">Made</th>
                    <th>Started</th>
                    <th>Due</th>
                    <th>For</th>
                    <th>Status</th>
                    <th className="num pr-5 md:pr-8">{status === "closed" || status === "completed" ? "Finished value" : "In progress"}</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((w) => {
                    const valueCol = status === "closed" || status === "completed" ? w.finished_value : w.wip;
                    return (
                      <tr key={w.id} className="row-link" onClick={() => router.push(workOrderHref(w.id))}>
                        <td className="pl-5 font-medium whitespace-nowrap md:pl-8">{w.number}</td>
                        <td className="max-w-[320px]">
                          <ItemLink sku={w.item.sku} name={w.item.name} />
                        </td>
                        <td className="num">
                          <Progress done={w.qty_done} total={w.qty} uom={w.item.uom} />
                        </td>
                        <td className="whitespace-nowrap text-fg-muted">{date(w.date)}</td>
                        <td className="whitespace-nowrap">
                          <span className="inline-flex items-center gap-1.5">
                            <span className={w.late ? "text-danger" : "text-fg-muted"}>{date(w.due_date)}</span>
                            {w.late ? <LateBadge /> : null}
                          </span>
                        </td>
                        <td className="whitespace-nowrap text-fg-muted">{w.sales_order ?? "Stock"}</td>
                        <td>
                          <WorkOrderStatusBadge status={w.status} />
                        </td>
                        <td className="num pr-5 md:pr-8">{toNumber(valueCol) ? money(valueCol) : <span className="text-fg-subtle">—</span>}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              {rows.length === 0 ? <div className="px-8 py-10 text-center text-[13px] text-fg-muted">Nothing matches this filter.</div> : null}
              {orders.data.length === LIMIT ? (
                <div className="border-t border-line px-5 py-3 text-[12px] text-fg-subtle md:px-8">Showing the latest {LIMIT.toLocaleString("en-IN")} work orders.</div>
              ) : null}
            </div>
          )}
        </>
      )}

      <NewWorkOrderSheet open={creating} onClose={closeSheet} />
    </div>
  );
}
