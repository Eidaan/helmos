"use client";

import clsx from "clsx";
import { FileText, Plus, Search } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { billHref, BILLS_READ, BillStatusBadge, BuyError, BuyOff, buyOff, BuyTabs, CAN_CREATE_BILL, MatchBadge, MoneyOrDash, SupplierLink } from "@/components/buy";
import { NewBillSheet } from "@/components/buy-actions";
import { Button, Card, EmptyState, LoadingRows, PageHeader, Tabs } from "@/components/ui";
import { listPurchaseBills } from "@/lib/api";
import { date, money, toNumber } from "@/lib/format";
import { useApi, useHotkeys } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { PurchaseBillFilter } from "@/lib/types";

const FILTERS: { value: PurchaseBillFilter; label: string }[] = [
  { value: "open", label: "To pay" },
  { value: "draft", label: "Draft" },
  { value: "paid", label: "Paid" },
  { value: "cancelled", label: "Cancelled" },
];

const EMPTY: Record<string, string> = {
  open: "Nothing to pay",
  draft: "No draft bills",
  paid: "No paid bills",
  cancelled: "No cancelled bills",
};

type MatchFilter = "all" | "exceptions";
const LIMIT = 500;

export default function BillsPage() {
  return (
    <Suspense fallback={<LoadingRows rows={10} />}>
      <Bills />
    </Suspense>
  );
}

function Bills() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const { can } = useSession();
  const allowed = can(BILLS_READ);
  const status = (FILTERS.some((f) => f.value === params.get("status")) ? params.get("status") : "open") as PurchaseBillFilter;
  const [query, setQuery] = useState("");
  const [match, setMatch] = useState<MatchFilter>("all");
  const [creating, setCreating] = useState(params.get("new") === "1");
  const canCreate = can(CAN_CREATE_BILL);

  useEffect(() => {
    if (params.get("new") === "1") setCreating(true);
  }, [params]);

  const setStatus = (s: PurchaseBillFilter) => router.replace(s === "open" ? pathname : `${pathname}?status=${s}`, { scroll: false });

  const bills = useApi(allowed ? () => listPurchaseBills({ status }) : null, [allowed, status]);
  const off = buyOff(bills.error);

  useHotkeys({
    n: (e) => {
      if (!canCreate || off) return;
      e.preventDefault();
      setCreating(true);
    },
  });

  const withExceptions = (bills.data ?? []).filter((b) => b.match === "exceptions").length;
  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (bills.data ?? []).filter(
      (b) => (match === "all" || b.match === "exceptions") && (!q || `${b.number} ${b.supplier_invoice_no} ${b.supplier?.name ?? ""} ${b.supplier?.code ?? ""}`.toLowerCase().includes(q)),
    );
  }, [bills.data, query, match]);
  const total = rows.reduce((t, b) => t + toNumber(status === "open" ? b.outstanding : b.grand_total), 0);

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
        <EmptyState title="You don't have access to supplier bills" hint="Ask an admin for a role that can see them." />
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title="Buy"
        subtitle="Supplier bills, each checked against its order and what was received."
        actions={
          off ? null : (
            <Button variant="primary" onClick={() => setCreating(true)} disabled={!canCreate} kbd="N" title={canCreate ? undefined : "Your role can't book bills"}>
              <Plus className="size-3.5" /> New bill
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
            {withExceptions ? (
              <Tabs
                className="border-l border-line pl-2"
                value={match}
                onChange={setMatch}
                tabs={[
                  { value: "all", label: "Any match" },
                  { value: "exceptions", label: "With exceptions", count: withExceptions },
                ]}
              />
            ) : null}
            <div className="relative ml-auto w-full sm:w-64">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-subtle" />
              <input className="input pl-8" placeholder="Filter by number, invoice or supplier" value={query} onChange={(e) => setQuery(e.target.value)} />
            </div>
          </div>

          {bills.loading && !bills.data ? (
            <LoadingRows rows={10} />
          ) : bills.error ? (
            <Card className="mx-5 md:mx-8">
              <BuyError error={bills.error} onRetry={bills.reload} />
            </Card>
          ) : !bills.data?.length ? (
            <EmptyState
              icon={<FileText className="size-4" />}
              title={EMPTY[status] ?? "No bills"}
              hint={status === "open" ? "Book a supplier's invoice as a bill. Bills against an order are matched to what was ordered and received." : "Try another status."}
              action={
                status === "open" && canCreate ? (
                  <Button variant="primary" onClick={() => setCreating(true)}>
                    <Plus className="size-3.5" /> New bill
                  </Button>
                ) : undefined
              }
            />
          ) : (
            <div className="overflow-x-auto border-t border-line">
              <table className="table">
                <thead>
                  <tr>
                    <th className="pl-5 md:pl-8">Bill</th>
                    <th>Supplier</th>
                    <th>Booked</th>
                    <th>Due</th>
                    <th>Match</th>
                    <th>Status</th>
                    <th className="num">TDS</th>
                    <th className="num pr-5 md:pr-8">{status === "open" ? "Outstanding" : "Total"}</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((b) => (
                    <tr key={b.id} className="row-link" onClick={() => router.push(billHref(b.id))}>
                      <td className="pl-5 whitespace-nowrap md:pl-8">
                        <div className="font-medium">{b.number}</div>
                        <div className="font-mono text-[12px] text-fg-subtle">{b.supplier_invoice_no}</div>
                      </td>
                      <td className="max-w-[260px]">
                        <SupplierLink supplier={b.supplier} />
                      </td>
                      <td className="whitespace-nowrap text-fg-muted">{date(b.date)}</td>
                      <td className={clsx("whitespace-nowrap", b.overdue_days > 0 ? "text-danger" : "text-fg-muted")}>{date(b.due_date)}</td>
                      <td>
                        <MatchBadge match={b.match} exceptions={b.exceptions} />
                      </td>
                      <td>
                        <BillStatusBadge status={b.status} overdueDays={b.overdue_days} />
                      </td>
                      <td className="num text-fg-muted">
                        <MoneyOrDash value={b.tds_amount} />
                      </td>
                      <td className="num pr-5 md:pr-8">{money(status === "open" ? b.outstanding : b.grand_total)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {rows.length === 0 ? (
                <div className="px-8 py-10 text-center text-[13px] text-fg-muted">Nothing matches this filter.</div>
              ) : (
                <div className="flex justify-end border-t border-line px-5 py-3 text-[13px] text-fg-muted md:px-8">
                  {rows.length} {rows.length === 1 ? "bill" : "bills"} <span className="num ml-3 text-fg">{money(total)}</span>
                </div>
              )}
              {bills.data.length === LIMIT ? (
                <div className="border-t border-line px-5 py-3 text-[12px] text-fg-subtle md:px-8">Showing the latest {LIMIT.toLocaleString("en-IN")} bills.</div>
              ) : null}
            </div>
          )}
        </>
      )}

      {canCreate ? <NewBillSheet open={creating} onClose={closeSheet} /> : null}
    </div>
  );
}
