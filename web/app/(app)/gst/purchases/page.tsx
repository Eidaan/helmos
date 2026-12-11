"use client";

import { Plus, Search, ShoppingCart } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { Gstin, GstTabs, PeriodInput, periodLabel, TwoBBadge } from "@/components/gst";
import { RecordInwardSheet } from "@/components/gst-actions";
import { Badge, Button, Card, EmptyState, ErrorState, LoadingRows, PageHeader } from "@/components/ui";
import { listInward } from "@/lib/api";
import { date, money, toNumber } from "@/lib/format";
import { useApi, useHotkeys } from "@/lib/hooks";
import { useSession } from "@/lib/session";

export default function PurchasesPage() {
  const { can } = useSession();
  const [period, setPeriod] = useState("");
  const [query, setQuery] = useState("");
  const [q, setQ] = useState("");
  const [creating, setCreating] = useState(false);
  const canCreate = can("gst.record_inward_invoice");

  // Search runs on the server; wait for a pause in typing.
  useEffect(() => {
    const t = window.setTimeout(() => setQ(query.trim()), 250);
    return () => window.clearTimeout(t);
  }, [query]);

  const list = useApi(() => listInward({ period: period || undefined, q: q || undefined }), [period, q]);
  const d = list.data;
  const filtersOn = !!period || !!q;

  useHotkeys({
    n: (e) => {
      if (!canCreate) return;
      e.preventDefault();
      setCreating(true);
    },
  });

  const totals = useMemo(() => {
    const rows = d?.invoices ?? [];
    return {
      taxable: rows.reduce((s, r) => s + toNumber(r.taxable), 0),
      total: rows.reduce((s, r) => s + toNumber(r.total), 0),
    };
  }, [d]);

  return (
    <div>
      <PageHeader
        title="GST"
        subtitle="The purchase register: supplier tax invoices, the credit on them and whether each supplier has reported it in GSTR-2B."
        actions={
          <Button variant="primary" onClick={() => setCreating(true)} disabled={!canCreate} kbd="N" title={canCreate ? undefined : "Your role can't record supplier invoices"}>
            <Plus className="size-3.5" /> Record supplier invoice
          </Button>
        }
      >
        <GstTabs className="mt-4 -mb-1" />
      </PageHeader>

      <div className="flex flex-wrap items-center gap-2 px-5 py-3 md:px-8">
        <div className="flex items-center gap-2 text-[13px] text-fg-muted">
          <span>Period</span>
          <PeriodInput value={period} onChange={setPeriod} label="Period" allowEmpty />
          {period ? (
            <button className="hover:text-fg hover:underline" onClick={() => setPeriod("")}>
              All periods
            </button>
          ) : null}
        </div>
        {d ? (
          <span className="text-[13px] text-fg-muted">
            Credit on eligible invoices <span className="num ml-1 text-fg">{money(d.itc)}</span>
          </span>
        ) : null}
        <div className="relative ml-auto w-full sm:w-64">
          <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-subtle" />
          <input className="input pl-8" placeholder="Supplier, GSTIN or invoice number" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
      </div>

      {list.loading && !d ? (
        <LoadingRows rows={10} />
      ) : list.error ? (
        <Card className="mx-5 md:mx-8">
          <ErrorState error={list.error} onRetry={list.reload} />
        </Card>
      ) : !d?.invoices.length ? (
        <EmptyState
          icon={<ShoppingCart className="size-4" />}
          title={filtersOn ? "No supplier invoices match" : "No supplier invoices yet"}
          hint={filtersOn ? "Try another period or search." : "Record supplier tax invoices here. GSTR-2B is matched against this register to confirm the credit."}
          action={
            !filtersOn && canCreate ? (
              <Button variant="primary" onClick={() => setCreating(true)}>
                <Plus className="size-3.5" /> Record supplier invoice
              </Button>
            ) : undefined
          }
        />
      ) : (
        <div className="overflow-x-auto border-t border-line">
          <table className="table">
            <thead>
              <tr>
                <th className="pl-5 md:pl-8">Date</th>
                <th>Supplier</th>
                <th>Invoice</th>
                <th className="num">Taxable value</th>
                <th className="num">Tax</th>
                <th className="num">Total</th>
                <th>Credit</th>
                <th className="pr-5 md:pr-8">In GSTR-2B</th>
              </tr>
            </thead>
            <tbody>
              {d.invoices.map((r) => (
                <tr key={r.id}>
                  <td className="pl-5 whitespace-nowrap text-fg-muted md:pl-8">{date(r.date)}</td>
                  <td className="max-w-[300px]">
                    <div className="truncate">{r.supplier_name}</div>
                    <Gstin value={r.supplier_gstin} className="text-fg-subtle" />
                  </td>
                  <td className="whitespace-nowrap">
                    <div className="font-medium">{r.number}</div>
                    {r.reference ? <div className="text-[12px] text-fg-subtle">{r.reference}</div> : null}
                  </td>
                  <td className="num">{money(r.taxable)}</td>
                  <td className="num text-fg-muted">{money(r.itc)}</td>
                  <td className="num">{money(r.total)}</td>
                  <td className="whitespace-nowrap">
                    {r.reverse_charge ? <Badge tone="info">Reverse charge</Badge> : r.itc_eligible ? <span className="text-fg-muted">Eligible</span> : <Badge>Blocked</Badge>}
                  </td>
                  <td className="pr-5 whitespace-nowrap md:pr-8">
                    {r.gstr2b_status && r.gstr2b_period ? (
                      <Link href={`/gst/gstr2b/${r.gstr2b_period}`} className="inline-flex items-center gap-2 hover:underline">
                        <TwoBBadge status={r.gstr2b_status} />
                        <span className="text-[12px] text-fg-subtle">{periodLabel(r.gstr2b_period)}</span>
                      </Link>
                    ) : (
                      <span className="text-[13px] text-fg-subtle">Not yet</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <td colSpan={3} className="border-t border-line-strong px-3 py-2.5 pl-5 font-medium md:pl-8">
                  {d.invoices.length.toLocaleString("en-IN")} invoice{d.invoices.length === 1 ? "" : "s"}
                </td>
                <td className="num border-t border-line-strong px-3 py-2.5">{money(totals.taxable)}</td>
                <td className="num border-t border-line-strong px-3 py-2.5" />
                <td className="num border-t border-line-strong px-3 py-2.5 font-medium">{money(totals.total)}</td>
                <td colSpan={2} className="border-t border-line-strong" />
              </tr>
            </tfoot>
          </table>
          {d.invoices.length >= 1000 ? <div className="border-t border-line px-5 py-3 text-[12px] text-fg-subtle md:px-8">Showing the first 1,000 invoices. Pick a period to narrow the list.</div> : null}
        </div>
      )}

      <RecordInwardSheet open={creating} onClose={() => setCreating(false)} onDone={list.reload} />
    </div>
  );
}
