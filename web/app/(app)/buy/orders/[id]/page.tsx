"use client";

import { Ban, Check, FileText, Lock, PackageCheck, Undo2 } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState, type ReactNode } from "react";
import { ActivityTimeline } from "@/components/activity";
import { actorName, FigureRow, reportOutcome } from "@/components/books";
import { Note } from "@/components/books-actions";
import { billHref, BillStatusBadge, BuyError, BuyOff, buyOff, CAN_CANCEL_PO, CAN_CLOSE_PO, CAN_CREATE_BILL, CAN_RECEIVE, CAN_RETURN_GOODS, CAN_SUBMIT_PO, PoStatusBadge, ReceivedBar, returnHref, SupplierLink } from "@/components/buy";
import { NewBillSheet, OrderReasonSheet, ReceiveGoodsSheet, type OrderChange } from "@/components/buy-actions";
import { RETURN_REASON, ReturnGoodsSheet } from "@/components/buy-notes";
import { DocFlowCard } from "@/components/doc-flow";
import { AgentDraftedBy } from "@/components/stock";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, KV, LoadingRows, PageHeader, Section } from "@/components/ui";
import { ApiError, getPurchaseOrder, submitPurchaseOrder } from "@/lib/api";
import { date, money, qty, rate, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { PurchaseOrderDetail, PurchaseReturnReason } from "@/lib/types";

const BACK = { href: "/buy/orders", label: "Purchase orders" };

export default function PurchaseOrderPage() {
  const { id } = useParams<{ id: string }>();
  const { can } = useSession();
  const toast = useToast();
  const order = useApi(() => getPurchaseOrder(id), [id]);
  const [busy, setBusy] = useState(false);
  const [sheet, setSheet] = useState<"receive" | "bill" | "return" | null>(null);
  const [change, setChange] = useState<OrderChange | null>(null);
  const po = order.data;

  if (order.loading && !po) return <LoadingRows rows={12} />;
  if (buyOff(order.error)) {
    return (
      <div>
        <PageHeader title="Purchase order" back={BACK} />
        <BuyOff />
      </div>
    );
  }
  if (order.error || !po) {
    return (
      <div>
        <PageHeader title="Purchase order" back={BACK} />
        {order.error ? <BuyError error={order.error} onRetry={order.reload} /> : null}
      </div>
    );
  }

  const placed = po.status === "open" || po.status === "partly_received" || po.status === "received";
  const touched = po.lines.some((l) => toNumber(l.received_qty) > 0 || toNumber(l.billed_qty) > 0);
  const toReceive = po.lines.some((l) => l.stocked && toNumber(l.received_qty) < toNumber(l.qty));
  const canSubmit = po.status === "draft" && can(CAN_SUBMIT_PO);
  const canReceive = (po.status === "open" || po.status === "partly_received") && toReceive && can(CAN_RECEIVE);
  const canBill = placed && can(CAN_CREATE_BILL);
  const canClose = placed && can(CAN_CLOSE_PO);
  const canCancel = (po.status === "draft" || po.status === "open") && !touched && can(CAN_CANCEL_PO);
  const returnable = po.receipts.some((g) => g.lines.some((l) => toNumber(l.qty) > toNumber(l.returned_qty)));
  const canReturn = po.status !== "draft" && po.status !== "cancelled" && returnable && can(CAN_RETURN_GOODS);

  const submit = async () => {
    setBusy(true);
    try {
      const out = await submitPurchaseOrder(po.id);
      reportOutcome(toast, out, { title: `${po.number} placed with ${po.supplier?.name ?? "the supplier"}`, body: "Goods can now be received and billed against it." });
      order.reload();
    } catch (err) {
      toast.error(`Couldn't submit ${po.number}`, err instanceof ApiError ? err.friendly : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            {po.number}
            <PoStatusBadge status={po.status} />
            {po.late ? <Badge tone="danger">Late</Badge> : null}
          </span>
        }
        subtitle={po.created_by.startsWith("agent:") ? <AgentDraftedBy createdBy={po.created_by} /> : <>{po.supplier?.name ?? "Supplier"} · {money(po.grand_total)}</>}
        actions={
          <>
            {canCancel ? (
              <Button variant="danger" onClick={() => setChange("cancel")}>
                <Ban className="size-3.5" /> Cancel
              </Button>
            ) : null}
            {canClose ? (
              <Button onClick={() => setChange("close")}>
                <Lock className="size-3.5" /> Close
              </Button>
            ) : null}
            {canReturn ? (
              <Button onClick={() => setSheet("return")}>
                <Undo2 className="size-3.5" /> Return goods
              </Button>
            ) : null}
            {canBill ? (
              <Button variant={po.status === "received" ? "primary" : "secondary"} onClick={() => setSheet("bill")}>
                <FileText className="size-3.5" /> Book bill
              </Button>
            ) : null}
            {canReceive ? (
              <Button variant="primary" onClick={() => setSheet("receive")}>
                <PackageCheck className="size-3.5" /> Receive goods
              </Button>
            ) : null}
            {canSubmit ? (
              <Button variant="primary" loading={busy} onClick={submit}>
                <Check className="size-3.5" /> Submit
              </Button>
            ) : null}
          </>
        }
        back={BACK}
      />

      <div className="grid gap-6 px-5 py-6 md:px-8 xl:grid-cols-[1fr_320px]">
        <div className="min-w-0 space-y-6">
          {po.status === "draft" ? <Note tone="neutral">This is a draft. Submit it to place it with the supplier; goods can then be received and billed against it.</Note> : null}

          <Card>
            <div className="p-4">
              <KV rows={facts(po)} />
            </div>
          </Card>

          <LinesCard po={po} />
          <ReceiptsCard po={po} />
          <ReturnsCard po={po} />
          <BillsCard po={po} />
          {po.status !== "draft" ? <DocFlowCard area="buy" kind="purchase_orders" id={po.id} /> : null}
        </div>

        <aside className="min-w-0">
          <Section title="Activity" className="mt-0">
            <ActivityTimeline events={[...(po.activity ?? [])].sort((a, b) => b.seq - a.seq)} />
          </Section>
        </aside>
      </div>

      {canReturn ? <ReturnGoodsSheet open={sheet === "return"} onClose={() => setSheet(null)} po={po} onDone={order.reload} /> : null}
      <ReceiveGoodsSheet open={sheet === "receive"} onClose={() => setSheet(null)} po={po} onDone={order.reload} />
      {canBill ? <NewBillSheet open={sheet === "bill"} onClose={() => setSheet(null)} supplierId={po.supplier?.id} poId={po.id} /> : null}
      <OrderReasonSheet open={!!change} onClose={() => setChange(null)} po={po} change={change ?? "close"} onDone={order.reload} />
    </div>
  );
}

function facts(po: PurchaseOrderDetail): [ReactNode, ReactNode][] {
  const rows: [ReactNode, ReactNode][] = [
    ["Supplier", <SupplierLink key="s" supplier={po.supplier} showCode />],
    ["Ordered on", date(po.date)],
    ["Expected by", <span key="e" className={po.late ? "text-danger" : undefined}>{date(po.expected_date)}</span>],
  ];
  if (po.status !== "draft" && po.status !== "cancelled") rows.push(["Received", <ReceivedBar key="r" pct={po.received_pct} />]);
  if (po.notes) rows.push(["Notes", <span key="n" className="whitespace-pre-line">{po.notes}</span>]);
  const agent = po.created_by.startsWith("agent:") ? po.created_by.slice(6) : null;
  rows.push([
    agent ? "Drafted by" : "Created by",
    agent ? (
      <Link key="by" href={`/agents/${agent}`} className="hover:underline">
        {actorName(po.created_by)}
      </Link>
    ) : (
      actorName(po.created_by)
    ),
  ]);
  return rows;
}

function Done({ value, of }: { value: unknown; of: unknown }) {
  const v = toNumber(value);
  if (!v) return <span className="text-fg-subtle">—</span>;
  return <span className={v >= toNumber(of) ? "text-ok" : undefined}>{qty(v)}</span>;
}

function LinesCard({ po }: { po: PurchaseOrderDetail }) {
  return (
    <Card title={`Lines (${po.lines.length})`}>
      <div className="overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th>Item</th>
              <th className="num">Ordered</th>
              <th className="num">Received</th>
              <th className="num">Billed</th>
              <th className="num">Rate</th>
              <th className="num">GST</th>
              <th className="num">Taxable</th>
            </tr>
          </thead>
          <tbody>
            {po.lines.map((l) => (
              <tr key={l.id}>
                <td className="max-w-[300px]">
                  <div className="truncate">{l.description}</div>
                  <div className="text-[12px] text-fg-subtle">
                    {l.sku ? <span className="font-mono">{l.sku}</span> : null}
                    {l.hsn ? <span className="font-mono"> · HSN {l.hsn}</span> : null}
                    {l.stocked ? null : <span> · not stocked</span>}
                  </div>
                </td>
                <td className="num">{qty(l.qty)}</td>
                <td className="num">{l.stocked ? <Done value={l.received_qty} of={l.qty} /> : <span className="text-fg-subtle" title="Billed straight against the order">n/a</span>}</td>
                <td className="num">
                  <Done value={l.billed_qty} of={l.qty} />
                  {toNumber(l.returned_qty) ? <div className="text-[11px] text-fg-subtle">{qty(l.returned_qty)} sent back</div> : null}
                </td>
                <td className="num text-fg-muted">{money(l.rate)}</td>
                <td className="num text-fg-muted">{rate(l.gst_rate)}</td>
                <td className="num">{money(l.taxable)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="ml-auto max-w-xs space-y-1 border-t border-line px-4 py-3 text-[13px]">
        <FigureRow label="Taxable" value={money(po.subtotal)} />
        {toNumber(po.igst) ? <FigureRow label="IGST" value={money(po.igst)} muted /> : null}
        {toNumber(po.cgst) ? <FigureRow label="CGST" value={money(po.cgst)} muted /> : null}
        {toNumber(po.sgst) ? <FigureRow label="SGST" value={money(po.sgst)} muted /> : null}
        {toNumber(po.round_off) ? <FigureRow label="Round off" value={money(po.round_off)} muted /> : null}
        <FigureRow label="Total" value={money(po.grand_total)} strong />
      </div>
    </Card>
  );
}

function ReceiptsCard({ po }: { po: PurchaseOrderDetail }) {
  if (po.status === "draft" || po.status === "cancelled") return null;
  return (
    <Card title="Goods receipts">
      {!po.receipts.length ? (
        <div className="px-4 py-6 text-center text-[13px] text-fg-muted">Nothing received yet.</div>
      ) : (
        <div className="overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th>Number</th>
                <th>Date</th>
                <th>Supplier&apos;s challan</th>
                <th className="num">Sent back</th>
                <th className="num">Value</th>
              </tr>
            </thead>
            <tbody>
              {po.receipts.map((g) => (
                <tr key={g.id}>
                  <td className="font-medium whitespace-nowrap">{g.number}</td>
                  <td className="whitespace-nowrap text-fg-muted">{date(g.date)}</td>
                  <td className="font-mono text-[12px] text-fg-muted">{g.challan || "—"}</td>
                  <td className="num text-fg-muted">{g.lines.some((l) => toNumber(l.returned_qty)) ? qty(g.lines.reduce((t, l) => t + toNumber(l.returned_qty), 0)) : "—"}</td>
                  <td className="num">{money(g.value)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function ReturnsCard({ po }: { po: PurchaseOrderDetail }) {
  if (!po.returns.length) return null;
  return (
    <Card title="Returns to the supplier">
      <div className="overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th>Number</th>
              <th>Date</th>
              <th>Why</th>
              <th className="num">Qty</th>
              <th className="num">Value</th>
            </tr>
          </thead>
          <tbody>
            {po.returns.map((r) => (
              <tr key={r.id}>
                <td className="font-medium whitespace-nowrap">
                  <Link href={returnHref(r.id)} className="hover:underline">
                    {r.number}
                  </Link>
                </td>
                <td className="whitespace-nowrap text-fg-muted">{date(r.date)}</td>
                <td className="text-fg-muted">{RETURN_REASON[r.reason as PurchaseReturnReason] ?? r.reason}</td>
                <td className="num">{qty(r.qty)}</td>
                <td className="num">{money(r.value)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function BillsCard({ po }: { po: PurchaseOrderDetail }) {
  if (po.status === "draft" || po.status === "cancelled") return null;
  return (
    <Card title="Bills">
      {!po.bills.length ? (
        <div className="px-4 py-6 text-center text-[13px] text-fg-muted">No supplier bill booked against this order yet.</div>
      ) : (
        <div className="overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th>Number</th>
                <th>Supplier&apos;s invoice</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {po.bills.map((b) => (
                <tr key={b.id}>
                  <td className="font-medium whitespace-nowrap">
                    <Link href={billHref(b.id)} className="hover:underline">
                      {b.number}
                    </Link>
                  </td>
                  <td className="font-mono text-[12px] text-fg-muted">{b.invoice}</td>
                  <td>
                    <BillStatusBadge status={b.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
