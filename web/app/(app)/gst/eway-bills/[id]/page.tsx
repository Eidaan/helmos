"use client";

import { CalendarClock, Truck, X } from "lucide-react";
import { useParams } from "next/navigation";
import { useState, type ReactNode } from "react";
import { Note } from "@/components/books-actions";
import { CancelEWaySheet, ExtendSheet, VehicleSheet } from "@/components/eway-actions";
import { EWayBadge, ewayNumber, Gstin, JsonBlock } from "@/components/gst";
import { Badge, Button, Card, ErrorState, KV, LoadingRows, PageHeader, TextLink } from "@/components/ui";
import { getEWayBill } from "@/lib/api";
import { date, dateTime, humanize, money } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { EWayDetail } from "@/lib/types";

const BACK = { href: "/gst/eway-bills", label: "E-way bills" };

export default function EWayBillPage() {
  const { id } = useParams<{ id: string }>();
  const { can } = useSession();
  const detail = useApi(() => getEWayBill(id), [id]);
  const [sheet, setSheet] = useState<null | "vehicle" | "extend" | "cancel">(null);
  const e = detail.data;

  if (detail.loading && !e) return <LoadingRows rows={12} />;
  if (detail.error || !e) {
    return (
      <div>
        <PageHeader title="E-way bill" back={BACK} />
        {detail.error ? <ErrorState error={detail.error} onRetry={detail.reload} /> : null}
      </div>
    );
  }

  const live = e.status === "part_a" || e.status === "active";
  const canVehicle = live && can("gst.update_eway_vehicle");
  const canExtend = e.can_extend && can("gst.extend_eway_bill");
  const canCancel = !!e.cancel_until && can("gst.cancel_eway_bill");

  return (
    <div>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            <span className="font-mono">{ewayNumber(e.number)}</span>
            <EWayBadge status={e.status} />
            {e.mode === "sandbox" ? <Badge tone="info">Sandbox</Badge> : null}
          </span>
        }
        subtitle={`E-way bill${e.customer ? ` for ${e.customer}` : ""}`}
        back={BACK}
        actions={
          <>
            {canVehicle ? (
              <Button variant={e.status === "part_a" ? "primary" : "secondary"} onClick={() => setSheet("vehicle")}>
                <Truck className="size-3.5" /> {e.status === "part_a" ? "Add vehicle" : "Change vehicle"}
              </Button>
            ) : null}
            {canExtend ? (
              <Button onClick={() => setSheet("extend")}>
                <CalendarClock className="size-3.5" /> Extend
              </Button>
            ) : null}
            {canCancel ? (
              <Button variant="danger" onClick={() => setSheet("cancel")}>
                <X className="size-3.5" /> Cancel
              </Button>
            ) : null}
          </>
        }
      />

      <div className="max-w-4xl space-y-6 px-5 py-6 md:px-8">
        {e.status === "part_a" ? <Note>Part A only. Add the vehicle (Part B) before the goods move; the validity starts then.</Note> : null}
        {e.status === "expired" ? (
          <Note>
            The bill ran out on {dateTime(e.valid_until)}.{" "}
            {e.can_extend ? "It can still be extended for a few hours." : "Goods still on the road need a new e-way bill."}
          </Note>
        ) : null}
        {e.status === "active" && !e.can_extend && e.extend_opens ? <Note tone="neutral">Extension opens at {dateTime(e.extend_opens)}, 8 hours before it runs out.</Note> : null}

        <div className="grid gap-6 md:grid-cols-2">
          <Card title="Document">
            <div className="p-4">
              <KV rows={docFacts(e)} />
            </div>
          </Card>
          <Card title="Transport">
            <div className="p-4">
              <KV rows={transportFacts(e)} />
            </div>
          </Card>
        </div>

        <Card title="Vehicle history">
          {e.vehicles.length === 0 ? (
            <div className="px-4 py-6 text-[13px] text-fg-muted">No vehicle yet.</div>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>Vehicle</th>
                  <th>Reason</th>
                  <th>Place</th>
                  <th>When</th>
                </tr>
              </thead>
              <tbody>
                {e.vehicles.map((v, i) => (
                  <tr key={i}>
                    <td className="font-mono text-[12px]">{v.vehicle_no}</td>
                    <td>
                      {v.reason === "first_time" ? "First vehicle" : humanize(v.reason)}
                      {v.remark ? <div className="text-[12px] text-fg-subtle">{v.remark}</div> : null}
                    </td>
                    <td>{v.place || "—"}</td>
                    <td className="whitespace-nowrap tabular-nums">{dateTime(v.at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>

        {e.extensions.length ? (
          <Card title="Extensions">
            <table className="table">
              <thead>
                <tr>
                  <th>Reason</th>
                  <th className="num">Distance left</th>
                  <th>Was valid until</th>
                  <th>Now valid until</th>
                </tr>
              </thead>
              <tbody>
                {e.extensions.map((x, i) => (
                  <tr key={i}>
                    <td>
                      {humanize(x.reason)}
                      <div className="text-[12px] text-fg-subtle">
                        at {x.place}
                        {x.remark ? `, ${x.remark}` : ""}
                      </div>
                    </td>
                    <td className="num">{x.remaining_km} km</td>
                    <td className="whitespace-nowrap tabular-nums text-fg-muted">{dateTime(x.from)}</td>
                    <td className="whitespace-nowrap tabular-nums">{dateTime(x.to)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        ) : null}

        {e.payload ? <JsonBlock title="E-way bill payload" value={e.payload} hint="The JSON for the e-way bill portal" /> : null}
      </div>

      <VehicleSheet open={sheet === "vehicle"} onClose={() => setSheet(null)} id={e.id} number={e.number} firstTime={e.status === "part_a"} onDone={detail.reload} />
      <ExtendSheet open={sheet === "extend"} onClose={() => setSheet(null)} id={e.id} number={e.number} onDone={detail.reload} />
      <CancelEWaySheet open={sheet === "cancel"} onClose={() => setSheet(null)} id={e.id} number={e.number} until={e.cancel_until} onDone={detail.reload} />
    </div>
  );
}

function docFacts(e: EWayDetail): [ReactNode, ReactNode][] {
  const rows: [ReactNode, ReactNode][] = [
    [
      "Invoice",
      <span key="inv">
        <TextLink href={`/sales/invoices/${e.invoice_id}`}>{e.invoice ?? "Invoice"}</TextLink>
        {e.invoice_date ? <span className="text-fg-subtle"> of {date(e.invoice_date)}</span> : null}
      </span>,
    ],
    ["Customer", e.customer ?? "—"],
    ["Customer GSTIN", <Gstin key="g" value={e.customer_gstin} />],
    ["Value", <span key="v" className="num">{money(e.value)}</span>],
    ["Generated", dateTime(e.generated_at)],
    ["Valid from", e.valid_from ? dateTime(e.valid_from) : "When the vehicle is added"],
    ["Valid until", e.valid_until ? dateTime(e.valid_until) : "—"],
  ];
  if (e.cancel_until) rows.push(["Can be cancelled until", dateTime(e.cancel_until)]);
  if (e.status === "cancelled") {
    rows.push(["Cancelled", dateTime(e.cancelled_at)]);
    if (e.cancel_reason) rows.push(["Reason", e.cancel_reason]);
  }
  return rows;
}

function transportFacts(e: EWayDetail): [ReactNode, ReactNode][] {
  const rows: [ReactNode, ReactNode][] = [
    ["Mode", humanize(e.transport_mode)],
    ["Distance", `${e.distance_km} km`],
    ["Vehicle", e.vehicle_no ? <span key="vn" className="font-mono text-[12px]">{e.vehicle_no}</span> : "Not added yet"],
  ];
  if (e.transporter_gstin) rows.push(["Transporter", <span key="t">{e.transporter_name || "—"} <Gstin value={e.transporter_gstin} className="text-fg-subtle" /></span>]);
  if (e.transport_doc_no) rows.push(["Transport document", `${e.transport_doc_no}${e.transport_doc_date ? `, ${date(e.transport_doc_date)}` : ""}`]);
  rows.push(["From", e.from_place || "—"]);
  rows.push(["To", `${e.to_place || "—"}, ${e.to_pincode}`]);
  return rows;
}
