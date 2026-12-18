"use client";

import { FileCheck2, Search } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import { Note } from "@/components/books-actions";
import { daysLeftClass, daysLeftLabel, EInvoiceBadge, EINVOICE_LABEL, Gstin, GstTabs } from "@/components/gst";
import { CancelIrnSheet, ReportIrnSheet, usePrepareEInvoice } from "@/components/gst-actions";
import { Badge, Button, Card, EmptyState, ErrorState, LoadingRows, PageHeader, Tabs } from "@/components/ui";
import { listEInvoices } from "@/lib/api";
import { date, money } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import { EINVOICE_STATUSES, type EInvoiceRow, type EInvoiceStatus } from "@/lib/types";

type StatusFilter = "all" | EInvoiceStatus;
const WINDOWS = [30, 60, 90, 180, 365];

export default function EInvoicesPage() {
  return (
    <Suspense fallback={<LoadingRows rows={10} />}>
      <EInvoices />
    </Suspense>
  );
}

function EInvoices() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const { can } = useSession();
  const raw = params.get("status");
  const status: StatusFilter = raw && (EINVOICE_STATUSES as string[]).includes(raw) ? (raw as EInvoiceStatus) : "all";
  const [days, setDays] = useState(60);
  const [query, setQuery] = useState("");
  const [reporting, setReporting] = useState<EInvoiceRow | null>(null);
  const [cancelling, setCancelling] = useState<EInvoiceRow | null>(null);

  const list = useApi(() => listEInvoices({ status: status === "all" ? undefined : status, days }), [status, days]);
  const d = list.data;
  const { prepare, busyId } = usePrepareEInvoice(list.reload);
  const canPrepare = (r: EInvoiceRow) => can(r.kind === "credit_note" ? "gst.prepare_credit_note_einvoice" : "gst.prepare_einvoice");
  const canReport = (r: EInvoiceRow) => can(r.kind === "credit_note" ? "gst.generate_credit_note_irn" : "gst.generate_irn");
  // A posted credit note stands, so its IRN is not cancelled either.
  // The IRP takes a cancellation only within 24 hours of the IRN, so older ones show no button.
  const canCancel = (r: EInvoiceRow) =>
    r.kind !== "credit_note" &&
    can("gst.cancel_einvoice") &&
    !!r.cancel_until &&
    new Date(r.cancel_until).getTime() > Date.now();
  const actionsOn = !!d?.enabled;

  const setStatus = (s: StatusFilter) => router.replace(s === "all" ? pathname : `${pathname}?status=${s}`, { scroll: false });

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (d?.invoices ?? []).filter((r) => !q || `${r.number} ${r.customer} ${r.customer_gstin ?? ""} ${r.irn ?? ""}`.toLowerCase().includes(q));
  }, [d, query]);

  const total = d ? Object.values(d.counts).reduce((s, n) => s + (n ?? 0), 0) : undefined;

  return (
    <div>
      <PageHeader
        title="GST"
        subtitle={
          d?.report_within_days
            ? `Posted invoices to registered buyers and where each stands with the IRP. Report each within ${d.report_within_days} days of its date.`
            : "Posted invoices to registered buyers and where each stands with the IRP."
        }
        actions={d?.enabled && d.mode === "sandbox" ? <Badge tone="info">Sandbox</Badge> : null}
      >
        <GstTabs className="mt-4 -mb-1" />
      </PageHeader>

      <div className="flex flex-wrap items-center gap-2 px-5 py-3 md:px-8">
        <Tabs
          value={status}
          onChange={setStatus}
          tabs={[
            { value: "all" as StatusFilter, label: "All", count: total },
            ...EINVOICE_STATUSES.map((s) => ({ value: s as StatusFilter, label: EINVOICE_LABEL[s].label, count: d ? (d.counts[s] ?? 0) : undefined })),
          ]}
        />
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <div className="w-[150px]">
            <select className="input" aria-label="Invoices from" value={days} onChange={(e) => setDays(Number(e.target.value))}>
              {WINDOWS.map((n) => (
                <option key={n} value={n}>
                  Last {n} days
                </option>
              ))}
            </select>
          </div>
          <div className="relative w-full sm:w-56">
            <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-subtle" />
            <input className="input pl-8" placeholder="Filter by number or customer" value={query} onChange={(e) => setQuery(e.target.value)} />
          </div>
        </div>
      </div>

      {d && !d.enabled ? (
        <div className="px-5 pb-3 md:px-8">
          <Note tone="neutral">E-invoicing is turned off for this company, so invoices can&apos;t be prepared or reported here. Turn it on in the company settings.</Note>
        </div>
      ) : null}

      {list.loading && !d ? (
        <LoadingRows rows={10} />
      ) : list.error ? (
        <Card className="mx-5 md:mx-8">
          <ErrorState error={list.error} onRetry={list.reload} />
        </Card>
      ) : !d?.invoices.length ? (
        <EmptyState
          icon={<FileCheck2 className="size-4" />}
          title={status === "all" ? "No invoices to registered buyers" : `Nothing ${EINVOICE_LABEL[status].label.toLowerCase()}`}
          hint={status === "all" ? `Posted invoices to customers with a GSTIN from the last ${days} days appear here.` : "Try another status or a longer window."}
        />
      ) : (
        <div className="overflow-x-auto border-t border-line">
          <table className="table">
            <thead>
              <tr>
                <th className="pl-5 md:pl-8">Invoice</th>
                <th>Date</th>
                <th>Customer</th>
                <th className="num">Total</th>
                <th>Status</th>
                <th className="num">Days left to report</th>
                <th className="pr-5 md:pr-8" />
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.invoice_id} className="row-link" onClick={() => router.push(`/gst/einvoices/${r.invoice_id}`)}>
                  <td className="pl-5 align-top font-medium whitespace-nowrap md:pl-8">
                    {r.number}
                    {r.kind === "credit_note" || r.kind === "debit_note" ? <div className="text-[12px] font-normal text-fg-subtle">{r.kind === "credit_note" ? "Credit note" : "Debit note"}</div> : null}
                  </td>
                  <td className="align-top whitespace-nowrap text-fg-muted">{date(r.date)}</td>
                  <td className="max-w-[340px] align-top">
                    <div className="truncate">{r.customer}</div>
                    <Gstin value={r.customer_gstin} className="text-fg-subtle" />
                    {r.status === "invalid" && r.errors.length ? (
                      <ul className="mt-1.5 space-y-0.5 text-[12px] whitespace-normal text-danger">
                        {r.errors.map((e, i) => (
                          <li key={i}>{e}</li>
                        ))}
                      </ul>
                    ) : null}
                  </td>
                  <td className="num align-top">{money(r.grand_total)}</td>
                  <td className="align-top">
                    <EInvoiceBadge status={r.status} />
                    {r.invoice_status === "cancelled" ? <div className="mt-1 text-[12px] text-fg-subtle">Invoice cancelled</div> : null}
                  </td>
                  <td className={`num align-top ${daysLeftClass(r.days_left)}`} title={r.report_by ? `Report by ${date(r.report_by)}` : undefined}>
                    {r.status === "generated" ? <span className="text-fg-subtle">Reported</span> : r.status === "cancelled" ? <span className="text-fg-subtle">—</span> : daysLeftLabel(r.days_left)}
                  </td>
                  <td className="pr-5 text-right align-top whitespace-nowrap md:pr-8" onClick={(e) => e.stopPropagation()}>
                    {actionsOn ? (
                      <RowActions
                        row={r}
                        busy={busyId === r.invoice_id}
                        canPrepare={canPrepare(r)}
                        canReport={canReport(r)}
                        canCancel={canCancel(r)}
                        onPrepare={() => prepare(r.invoice_id, r.number, r.kind)}
                        onReport={() => setReporting(r)}
                        onCancel={() => setCancelling(r)}
                      />
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {rows.length === 0 ? <div className="px-8 py-10 text-center text-[13px] text-fg-muted">Nothing matches this filter.</div> : null}
        </div>
      )}

      {reporting && d ? (
        <ReportIrnSheet open={!!reporting} onClose={() => setReporting(null)} invoice={reporting} mode={d.mode} onDone={list.reload} />
      ) : null}
      {cancelling ? (
        <CancelIrnSheet open={!!cancelling} onClose={() => setCancelling(null)} invoiceId={cancelling.invoice_id} number={cancelling.number} onDone={list.reload} />
      ) : null}
    </div>
  );
}

function RowActions({
  row,
  busy,
  canPrepare,
  canReport,
  canCancel,
  onPrepare,
  onReport,
  onCancel,
}: {
  row: EInvoiceRow;
  busy: boolean;
  canPrepare: boolean;
  canReport: boolean;
  canCancel: boolean;
  onPrepare: () => void;
  onReport: () => void;
  onCancel: () => void;
}) {
  if (row.invoice_status === "cancelled" && row.status !== "generated") return null;
  if (row.status === "not_prepared" || row.status === "invalid") {
    return canPrepare ? (
      <Button size="sm" loading={busy} onClick={onPrepare}>
        {row.status === "invalid" ? "Check again" : "Prepare"}
      </Button>
    ) : null;
  }
  if (row.status === "ready") {
    return canReport ? (
      <Button size="sm" variant="primary" onClick={onReport} disabled={row.days_left !== null && row.days_left < 0} title={row.days_left !== null && row.days_left < 0 ? "Past the reporting window" : undefined}>
        Report to IRP
      </Button>
    ) : null;
  }
  if (row.status === "generated") {
    return canCancel ? (
      <Button size="sm" variant="ghost" onClick={onCancel}>
        Cancel IRN
      </Button>
    ) : null;
  }
  return null;
}
