"use client";

import { Plus, Search, Wallet } from "lucide-react";
import { useMemo, useState } from "react";
import { BuyError, BuyOff, buyOff, BuyTabs, CAN_RECORD_PAYMENT, modeLabel, MoneyOrDash, PAYMENTS_READ, SupplierLink } from "@/components/buy";
import { RecordSupplierPaymentSheet } from "@/components/buy-actions";
import { Button, Card, EmptyState, LoadingRows, PageHeader } from "@/components/ui";
import { listSupplierPayments } from "@/lib/api";
import { date, money, toNumber } from "@/lib/format";
import { useApi, useHotkeys } from "@/lib/hooks";
import { useSession } from "@/lib/session";

const LIMIT = 500;

export default function PaymentsPage() {
  const { can } = useSession();
  const allowed = can(PAYMENTS_READ);
  const canRecord = can(CAN_RECORD_PAYMENT);
  const [query, setQuery] = useState("");
  const [recording, setRecording] = useState(false);

  const payments = useApi(allowed ? () => listSupplierPayments() : null, [allowed]);
  const off = buyOff(payments.error);

  useHotkeys({
    n: (e) => {
      if (!canRecord || off) return;
      e.preventDefault();
      setRecording(true);
    },
  });

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (payments.data ?? []).filter((p) => !q || `${p.number} ${p.reference} ${p.supplier?.name ?? ""} ${p.supplier?.code ?? ""}`.toLowerCase().includes(q));
  }, [payments.data, query]);
  const total = rows.reduce((t, p) => t + toNumber(p.amount), 0);

  if (!allowed) {
    return (
      <div>
        <PageHeader title="Buy">
          <BuyTabs className="mt-4 -mb-1" />
        </PageHeader>
        <EmptyState title="You don't have access to supplier payments" hint="Ask an admin for a role that can see them." />
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title="Buy"
        subtitle="Money paid to suppliers, and the bills each payment settled. Helmos records payments; it does not move money."
        actions={
          off ? null : (
            <Button variant="primary" onClick={() => setRecording(true)} disabled={!canRecord} kbd="N" title={canRecord ? undefined : "Your role can't record payments"}>
              <Plus className="size-3.5" /> Record payment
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
            <div className="relative ml-auto w-full sm:w-64">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-subtle" />
              <input className="input pl-8" placeholder="Filter by number, supplier or reference" value={query} onChange={(e) => setQuery(e.target.value)} />
            </div>
          </div>

          {payments.loading && !payments.data ? (
            <LoadingRows rows={10} />
          ) : payments.error ? (
            <Card className="mx-5 md:mx-8">
              <BuyError error={payments.error} onRetry={payments.reload} />
            </Card>
          ) : !payments.data?.length ? (
            <EmptyState
              icon={<Wallet className="size-4" />}
              title="No supplier payments yet"
              hint="Record what you paid a supplier, or pay due bills from the overview, to settle their bills."
              action={
                canRecord ? (
                  <Button variant="primary" onClick={() => setRecording(true)}>
                    <Plus className="size-3.5" /> Record payment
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
                    <th>Supplier</th>
                    <th>Paid to</th>
                    <th>Mode</th>
                    <th className="num">Bills</th>
                    <th className="num">Advance</th>
                    <th className="num pr-5 md:pr-8">Amount</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((p) => (
                    <tr key={p.id}>
                      <td className="pl-5 font-medium whitespace-nowrap md:pl-8">{p.number}</td>
                      <td className="whitespace-nowrap text-fg-muted">{date(p.date)}</td>
                      <td className="max-w-[240px]">
                        <SupplierLink supplier={p.supplier} />
                      </td>
                      <td className="font-mono text-[12px] whitespace-nowrap text-fg-muted">{p.paid_to || "—"}</td>
                      <td className="whitespace-nowrap text-fg-muted">
                        {modeLabel(p.mode)}
                        {p.reference ? <div className="max-w-[180px] truncate font-mono text-[12px] text-fg-subtle">{p.reference}</div> : null}
                      </td>
                      <td className="num text-fg-muted">{p.bills || "—"}</td>
                      <td className="num text-fg-muted">
                        <MoneyOrDash value={p.unallocated} />
                      </td>
                      <td className="num pr-5 md:pr-8">{money(p.amount)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {rows.length === 0 ? (
                <div className="px-8 py-10 text-center text-[13px] text-fg-muted">Nothing matches this filter.</div>
              ) : (
                <div className="flex justify-end border-t border-line px-5 py-3 text-[13px] text-fg-muted md:px-8">
                  {rows.length} {rows.length === 1 ? "payment" : "payments"} <span className="num ml-3 text-fg">{money(total)}</span>
                </div>
              )}
              {payments.data.length === LIMIT ? (
                <div className="border-t border-line px-5 py-3 text-[12px] text-fg-subtle md:px-8">Showing the latest {LIMIT.toLocaleString("en-IN")} payments.</div>
              ) : null}
            </div>
          )}
        </>
      )}

      {canRecord ? <RecordSupplierPaymentSheet open={recording} onClose={() => setRecording(false)} onDone={payments.reload} /> : null}
    </div>
  );
}
