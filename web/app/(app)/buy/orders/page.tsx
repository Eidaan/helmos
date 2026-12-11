"use client";

import { ClipboardList, Plus, Search } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { BuyError, BuyOff, buyOff, BuyTabs, CAN_CREATE_PO, orderHref, ORDERS_READ, PoStatusBadge, ReceivedBar, SupplierLink } from "@/components/buy";
import { NewPurchaseOrderSheet } from "@/components/buy-actions";
import { Badge, Button, Card, EmptyState, LoadingRows, PageHeader, Tabs } from "@/components/ui";
import { listPurchaseOrders } from "@/lib/api";
import { date, money } from "@/lib/format";
import { useApi, useHotkeys } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { PurchaseOrderFilter } from "@/lib/types";

const FILTERS: { value: PurchaseOrderFilter; label: string }[] = [
  { value: "open", label: "Open" },
  { value: "draft", label: "Draft" },
  { value: "partly_received", label: "Partly received" },
  { value: "received", label: "Received" },
  { value: "closed", label: "Closed" },
  { value: "cancelled", label: "Cancelled" },
];

const EMPTY: Record<PurchaseOrderFilter, string> = {
  open: "No open purchase orders",
  draft: "No draft orders",
  partly_received: "Nothing partly received",
  received: "No orders waiting on a bill",
  closed: "No closed orders",
  cancelled: "No cancelled orders",
};

const LIMIT = 500;

export default function OrdersPage() {
  return (
    <Suspense fallback={<LoadingRows rows={10} />}>
      <Orders />
    </Suspense>
  );
}

function Orders() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const { can } = useSession();
  const allowed = can(ORDERS_READ);
  const status = (FILTERS.some((f) => f.value === params.get("status")) ? params.get("status") : "open") as PurchaseOrderFilter;
  const [query, setQuery] = useState("");
  const [creating, setCreating] = useState(params.get("new") === "1");
  const canCreate = can(CAN_CREATE_PO);

  useEffect(() => {
    if (params.get("new") === "1") setCreating(true);
  }, [params]);

  const setStatus = (s: PurchaseOrderFilter) => router.replace(s === "open" ? pathname : `${pathname}?status=${s}`, { scroll: false });

  const orders = useApi(allowed ? () => listPurchaseOrders({ status }) : null, [allowed, status]);
  const off = buyOff(orders.error);

  useHotkeys({
    n: (e) => {
      if (!canCreate || off) return;
      e.preventDefault();
      setCreating(true);
    },
  });

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (orders.data ?? []).filter((o) => !q || `${o.number} ${o.supplier?.name ?? ""} ${o.supplier?.code ?? ""}`.toLowerCase().includes(q));
  }, [orders.data, query]);

  const closeSheet = () => {
    setCreating(false);
    if (params.get("new")) router.replace(status === "open" ? pathname : `${pathname}?status=${status}`, { scroll: false });
  };

  if (!allowed) {
    return (
      <div>
        <PageHeader title="Buy">
          <BuyTabs className="mt-4 -mb-1" />
        </PageHeader>
        <EmptyState title="You don't have access to purchase orders" hint="Ask an admin for a role that can see them." />
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title="Buy"
        subtitle="Purchase orders placed with suppliers, and how much of each has arrived."
        actions={
          off ? null : (
            <Button variant="primary" onClick={() => setCreating(true)} disabled={!canCreate} kbd="N" title={canCreate ? undefined : "Your role can't create purchase orders"}>
              <Plus className="size-3.5" /> New order
            </Button>
          )
        }
      >
        {off ? null : <BuyTabs className="mt-4 -mb-1" />}
      </PageHeader>

      {off ? (
        <BuyOff />
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2 px-5 py-3 md:px-8">
            <Tabs value={status} onChange={setStatus} tabs={FILTERS} />
            <div className="relative ml-auto w-full sm:w-64">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-subtle" />
              <input className="input pl-8" placeholder="Filter by number or supplier" value={query} onChange={(e) => setQuery(e.target.value)} />
            </div>
          </div>

          {orders.loading && !orders.data ? (
            <LoadingRows rows={10} />
          ) : orders.error ? (
            <Card className="mx-5 md:mx-8">
              <BuyError error={orders.error} onRetry={orders.reload} />
            </Card>
          ) : !orders.data?.length ? (
            <EmptyState
              icon={<ClipboardList className="size-4" />}
              title={EMPTY[status]}
              hint={status === "open" ? "Raise a purchase order to buy from a supplier. Goods and bills are then matched against it." : "Try another status."}
              action={
                status === "open" && canCreate ? (
                  <Button variant="primary" onClick={() => setCreating(true)}>
                    <Plus className="size-3.5" /> New order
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
                    <th>Supplier</th>
                    <th>Date</th>
                    <th>Expected</th>
                    <th>Received</th>
                    <th>Status</th>
                    <th className="num pr-5 md:pr-8">Total</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((o) => (
                    <tr key={o.id} className="row-link" onClick={() => router.push(orderHref(o.id))}>
                      <td className="pl-5 font-medium whitespace-nowrap md:pl-8">{o.number}</td>
                      <td className="max-w-[280px]">
                        <SupplierLink supplier={o.supplier} />
                      </td>
                      <td className="whitespace-nowrap text-fg-muted">{date(o.date)}</td>
                      <td className="whitespace-nowrap">
                        <span className="inline-flex items-center gap-1.5">
                          <span className={o.late ? "text-danger" : "text-fg-muted"}>{date(o.expected_date)}</span>
                          {o.late ? <Badge tone="danger">Late</Badge> : null}
                        </span>
                      </td>
                      <td className="whitespace-nowrap">{o.status === "draft" || o.status === "cancelled" ? <span className="text-fg-subtle">—</span> : <ReceivedBar pct={o.received_pct} />}</td>
                      <td>
                        <PoStatusBadge status={o.status} />
                      </td>
                      <td className="num pr-5 md:pr-8">{money(o.grand_total)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {rows.length === 0 ? <div className="px-8 py-10 text-center text-[13px] text-fg-muted">Nothing matches this filter.</div> : null}
              {orders.data.length === LIMIT ? (
                <div className="border-t border-line px-5 py-3 text-[12px] text-fg-subtle md:px-8">Showing the latest {LIMIT.toLocaleString("en-IN")} orders.</div>
              ) : null}
            </div>
          )}
        </>
      )}

      <NewPurchaseOrderSheet open={creating} onClose={closeSheet} />
    </div>
  );
}
