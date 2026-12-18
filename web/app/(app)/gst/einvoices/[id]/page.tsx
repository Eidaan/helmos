"use client";

import { CircleAlert, Send, X } from "lucide-react";
import { useParams } from "next/navigation";
import { useState, type ReactNode } from "react";
import { Note } from "@/components/books-actions";
import { EInvoiceBadge, JsonBlock } from "@/components/gst";
import { CancelIrnSheet, ReportIrnSheet, usePrepareEInvoice } from "@/components/gst-actions";
import { Badge, Button, Card, ErrorState, KV, LoadingRows, PageHeader, TextLink } from "@/components/ui";
import { getEInvoice } from "@/lib/api";
import { date, dateTime, isoDay, money } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { EInvoiceDetail } from "@/lib/types";

const BACK = { href: "/gst/einvoices", label: "E-invoices" };

export default function EInvoicePage() {
  const { id } = useParams<{ id: string }>();
  const { can } = useSession();
  const detail = useApi(() => getEInvoice(id), [id]);
  const { prepare, busyId } = usePrepareEInvoice(detail.reload);
  const [reporting, setReporting] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const e = detail.data;

  if (detail.loading && !e) return <LoadingRows rows={12} />;
  if (detail.error || !e) {
    return (
      <div>
        <PageHeader title="E-invoice" back={BACK} />
        {detail.error ? <ErrorState error={detail.error} onRetry={detail.reload} /> : null}
      </div>
    );
  }

  const lapsed = !!e.report_by && e.report_by < isoDay();
  const isNote = e.kind === "credit_note";
  const cancelOpen = !isNote && e.status === "generated" && !!e.cancel_until && new Date(e.cancel_until).getTime() > Date.now();
  const docLabel = isNote ? "Credit note" : e.kind === "debit_note" ? "Debit note" : "Invoice";

  return (
    <div>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            {e.number}
            <EInvoiceBadge status={e.status} />
            {e.mode === "sandbox" ? <Badge tone="info">Sandbox</Badge> : null}
          </span>
        }
        subtitle={`${isNote ? "Credit note e-invoice" : e.kind === "debit_note" ? "Debit note e-invoice" : "E-invoice"}${e.customer ? ` for ${e.customer}` : ""}`}
        back={BACK}
        actions={
          <>
            {(e.status === "not_prepared" || e.status === "invalid") && can(isNote ? "gst.prepare_credit_note_einvoice" : "gst.prepare_einvoice") ? (
              <Button loading={busyId === e.invoice_id} onClick={() => prepare(e.invoice_id, e.number, e.kind)}>
                {e.status === "invalid" ? "Check again" : "Prepare"}
              </Button>
            ) : null}
            {e.status === "ready" && can(isNote ? "gst.generate_credit_note_irn" : "gst.generate_irn") ? (
              <Button variant="primary" onClick={() => setReporting(true)} disabled={lapsed} title={lapsed ? "Past the reporting window" : undefined}>
                <Send className="size-3.5" /> Report to IRP
              </Button>
            ) : null}
            {cancelOpen && can("gst.cancel_einvoice") ? (
              <Button variant="danger" onClick={() => setCancelling(true)}>
                <X className="size-3.5" /> Cancel IRN
              </Button>
            ) : null}
          </>
        }
      />

      <div className="max-w-4xl space-y-6 px-5 py-6 md:px-8">
        {e.status === "not_prepared" ? (
          <Note tone="neutral">Not prepared yet. Preparing builds the IRP JSON from the {docLabel.toLowerCase()} and checks it. Nothing is sent.</Note>
        ) : null}
        {e.status === "ready" ? (
          <Note tone="neutral">The e-invoice passed the checks and is ready to report{e.report_by ? `, by ${date(e.report_by)}` : ""}.</Note>
        ) : null}
        {e.status === "ready" && lapsed ? <Note>The reporting window closed on {date(e.report_by)}. The IRP no longer accepts this invoice.</Note> : null}

        {e.status === "invalid" && e.errors.length ? (
          <Card className="border-danger/30">
            <div className="flex items-start gap-2 px-4 py-3 text-[13px]">
              <CircleAlert className="mt-0.5 size-3.5 shrink-0 text-danger" />
              <div className="min-w-0">
                <div className="font-medium">Fix these, then check again</div>
                <ul className="mt-1 list-disc space-y-0.5 pl-4 text-fg-muted">
                  {e.errors.map((err, i) => (
                    <li key={i}>{err}</li>
                  ))}
                </ul>
              </div>
            </div>
          </Card>
        ) : null}

        <Card>
          <div className="p-4">
            <KV rows={facts(e)} />
          </div>
        </Card>

        {e.payload ? <JsonBlock title="IRP payload" value={e.payload} hint="The JSON sent to the Invoice Registration Portal" /> : null}
      </div>

      {reporting ? (
        <ReportIrnSheet
          open={reporting}
          onClose={() => setReporting(false)}
          invoice={{ invoice_id: e.invoice_id, number: e.number, customer: e.customer, grand_total: e.grand_total, date: e.date, report_by: e.report_by, kind: e.kind }}
          mode={e.mode}
          onDone={detail.reload}
        />
      ) : null}
      {isNote ? null : <CancelIrnSheet open={cancelling} onClose={() => setCancelling(false)} invoiceId={e.invoice_id} number={e.number} onDone={detail.reload} />}
    </div>
  );
}

function facts(e: EInvoiceDetail): [ReactNode, ReactNode][] {
  const isNote = e.kind === "credit_note";
  const label = isNote ? "Credit note" : e.kind === "debit_note" ? "Debit note" : "Invoice";
  const rows: [ReactNode, ReactNode][] = [
    [
      label,
      <TextLink key="inv" href={`/sales/${isNote ? "credit_notes" : "invoices"}/${e.invoice_id}`}>
        {e.number}
      </TextLink>,
    ],
    [`${label} date`, date(e.date)],
    ["Customer", e.customer ?? "—"],
    ["Total", <span key="t" className="num">{money(e.grand_total)}</span>],
  ];
  if (e.against) {
    rows.push([
      "Corrects invoice",
      <span key="ag">
        <TextLink href={`/sales/invoices/${e.against.id}`}>{e.against.number}</TextLink>
        <span className="text-fg-subtle"> of {date(e.against.date)}</span>
      </span>,
    ]);
  }
  if (e.report_by && e.status !== "generated" && e.status !== "cancelled") rows.push(["Report by", date(e.report_by)]);
  if (e.irn) {
    rows.push(["IRN", <span key="irn" className="font-mono text-[12px] break-all">{e.irn}</span>]);
    rows.push(["Ack no", <span key="ack" className="font-mono text-[12px]">{e.ack_no ?? "—"}</span>]);
    rows.push(["Ack date", dateTime(e.ack_at)]);
  }
  if (e.status === "generated" && e.cancel_until) rows.push(["Can be cancelled until", dateTime(e.cancel_until)]);
  if (e.status === "cancelled") {
    rows.push(["Cancelled", dateTime(e.cancelled_at)]);
    if (e.cancel_reason) rows.push(["Reason", e.cancel_reason]);
  }
  rows.push(["Mode", e.mode === "sandbox" ? "Sandbox (simulated IRN)" : "Live"]);
  return rows;
}
