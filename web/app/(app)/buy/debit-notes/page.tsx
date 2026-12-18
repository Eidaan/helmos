"use client";

import clsx from "clsx";
import { FileMinus, Search } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { billHref, BILLS_READ, BuyError, BuyOff, buyOff, BuyTabs, debitNoteHref, MoneyOrDash, SupplierLink } from "@/components/buy";
import { noteReason } from "@/components/buy-notes";
import { Card, EmptyState, LoadingRows, PageHeader, StatusBadge } from "@/components/ui";
import { listSupplierDebitNotes } from "@/lib/api";
import { date, money, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";

type Filter = "all" | "open" | "applied";
const FILTERS: { value: Filter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "open", label: "Not yet set off" },
  { value: "applied", label: "Set off" },
];

export default function DebitNotesPage() {
  const { can } = useSession();
  const allowed = can(BILLS_READ);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const notes = useApi(allowed ? () => listSupplierDebitNotes(filter === "all" ? {} : { status: filter }) : null, [allowed, filter]);
  const off = buyOff(notes.error);

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (notes.data ?? []).filter((n) => !q || `${n.number} ${n.supplier_note_no} ${n.bill?.number ?? ""} ${n.supplier?.name ?? ""}`.toLowerCase().includes(q));
  }, [notes.data, query]);
  const total = rows.reduce((t, n) => t + toNumber(n.amount), 0);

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
      <PageHeader title="Buy" subtitle="Debit notes reduce what you owe a supplier: for goods sent back, a price the supplier lowered, or a discount after the bill.">
        {off ? null : <BuyTabs className="mt-4 -mb-1" />}
      </PageHeader>

      {off ? (
        <BuyOff />
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2 px-5 py-3 md:px-8">
            <div className="flex gap-1">
              {FILTERS.map((f) => (
                <button key={f.value} type="button" onClick={() => setFilter(f.value)} className={clsx("rounded-md px-2.5 py-1 text-[13px]", filter === f.value ? "bg-bg-muted font-medium text-fg" : "text-fg-muted hover:text-fg")}>
                  {f.label}
                </button>
              ))}
            </div>
            <div className="relative ml-auto w-full sm:w-64">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-subtle" />
              <input className="input pl-8" placeholder="Filter by number, bill or supplier" value={query} onChange={(e) => setQuery(e.target.value)} />
            </div>
          </div>

          {notes.loading && !notes.data ? (
            <LoadingRows rows={8} />
          ) : notes.error ? (
            <Card className="mx-5 md:mx-8">
              <BuyError error={notes.error} onRetry={notes.reload} />
            </Card>
          ) : !notes.data?.length ? (
            <EmptyState icon={<FileMinus className="size-4" />} title="No debit notes" hint="Raise one from a booked bill, or record a return on its purchase order." />
          ) : (
            <div className="overflow-x-auto border-t border-line">
              <table className="table">
                <thead>
                  <tr>
                    <th className="pl-5 md:pl-8">Number</th>
                    <th>Date</th>
                    <th>Supplier</th>
                    <th>Against bill</th>
                    <th>Why</th>
                    <th>Status</th>
                    <th className="num">GST</th>
                    <th className="num">Not set off</th>
                    <th className="num pr-5 md:pr-8">Amount</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((n) => (
                    <tr key={n.id}>
                      <td className="pl-5 font-medium whitespace-nowrap md:pl-8">
                        <Link href={debitNoteHref(n.id)} className="hover:underline">
                          {n.number}
                        </Link>
                        {n.supplier_note_no ? <div className="font-mono text-[12px] font-normal text-fg-subtle">{n.supplier_note_no}</div> : null}
                      </td>
                      <td className="whitespace-nowrap text-fg-muted">{date(n.date)}</td>
                      <td className="max-w-[220px]">
                        <SupplierLink supplier={n.supplier} />
                      </td>
                      <td className="whitespace-nowrap">
                        {n.bill ? (
                          <Link href={billHref(n.bill.id)} className="hover:underline">
                            {n.bill.number}
                          </Link>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="text-fg-muted">{noteReason(n.reason)}</td>
                      <td>
                        <StatusBadge status={n.status} />
                      </td>
                      <td className="num text-fg-muted">
                        <MoneyOrDash value={n.tax} />
                      </td>
                      <td className="num text-fg-muted">
                        <MoneyOrDash value={n.unapplied} />
                      </td>
                      <td className="num pr-5 md:pr-8">{money(n.amount)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {rows.length === 0 ? (
                <div className="px-8 py-10 text-center text-[13px] text-fg-muted">Nothing matches this filter.</div>
              ) : (
                <div className="flex justify-end border-t border-line px-5 py-3 text-[13px] text-fg-muted md:px-8">
                  {rows.length} {rows.length === 1 ? "note" : "notes"} <span className="num ml-3 text-fg">{money(total)}</span>
                </div>
              )}
            </div>
          )}
        </>
      )}
    </div>
  );
}
