"use client";

import { ArrowRight, Ban, Check, Lock, PackageOpen, PackagePlus, Undo2 } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState, type ReactNode } from "react";
import { ActivityTimeline } from "@/components/activity";
import { actorName, reportOutcome } from "@/components/books";
import { Note } from "@/components/books-actions";
import { BomLink, LateBadge, LOG_LABEL, MakeError, MfgOff, mfgOff, Progress, WorkOrderStatusBadge } from "@/components/make";
import { CancelWorkOrderSheet, CloseWorkOrderSheet, FinishSheet, IssueMaterialsSheet, ReturnMaterialSheet } from "@/components/make-actions";
import { CancelConfirmationSheet, ComparisonCard, ConfirmationsCard, ConfirmSheet, OperationsCard } from "@/components/routing";
import { AgentDraftedBy, ItemLink, Qty } from "@/components/stock";
import { useToast } from "@/components/toast";
import { Button, Card, KV, LoadingRows, PageHeader, Section } from "@/components/ui";
import { ApiError, getWorkOrder, releaseWorkOrder } from "@/lib/api";
import { date, dateTime, money, qty, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { OperationConfirmationRow, WorkOrderDetail, WorkOrderMaterial, WorkOrderOperation } from "@/lib/types";

const BACK = { href: "/make/work-orders", label: "Work orders" };

export default function WorkOrderPage() {
  const { id } = useParams<{ id: string }>();
  const { can } = useSession();
  const toast = useToast();
  const order = useApi(() => getWorkOrder(id), [id]);
  const [busy, setBusy] = useState(false);
  const [sheet, setSheet] = useState<"issue" | "finish" | "close" | "cancel" | null>(null);
  const [returning, setReturning] = useState<WorkOrderMaterial | null>(null);
  const [confirming, setConfirming] = useState<WorkOrderOperation | null>(null);
  const [undoing, setUndoing] = useState<OperationConfirmationRow | null>(null);
  const w = order.data;

  if (order.loading && !w) return <LoadingRows rows={12} />;
  if (mfgOff(order.error)) {
    return (
      <div>
        <PageHeader title="Work order" back={BACK} />
        <MfgOff />
      </div>
    );
  }
  if (order.error || !w) {
    return (
      <div>
        <PageHeader title="Work order" back={BACK} />
        {order.error ? <MakeError error={order.error} onRetry={order.reload} /> : null}
      </div>
    );
  }

  const running = w.status === "released" || w.status === "in_progress";
  const nothingMoved = w.log.length === 0;
  const left = w.materials.some((m) => toNumber(m.left_qty) > 0);
  const canRelease = w.status === "draft" && can("mfg.release_work_order");
  const canIssue = running && left && can("mfg.issue_materials");
  const last = w.routed ? w.operations[w.operations.length - 1] : undefined;
  const passed = last ? toNumber(last.qty_good) - toNumber(w.qty_done) : Infinity;
  const canFinish = running && toNumber(w.qty_done) < toNumber(w.qty) && passed > 0 && can("mfg.complete_work_order");
  const canConfirm = w.routed && can("mfg.confirm_operation");
  const canUndo = w.routed && (running || w.status === "completed") && can("mfg.cancel_confirmation");
  const canClose = (w.status === "in_progress" || w.status === "completed" || (w.status === "released" && !nothingMoved)) && can("mfg.close_work_order");
  const canCancel = (w.status === "draft" || w.status === "released") && nothingMoved && can("mfg.cancel_work_order");
  const canReturn = (w.status === "in_progress" || w.status === "completed") && can("mfg.return_materials");

  const release = async () => {
    setBusy(true);
    try {
      const out = await releaseWorkOrder(w.id);
      const short = out.result?.shortages?.length ?? 0;
      reportOutcome(toast, out, {
        title: `${w.number} released`,
        body: short ? `Materials can be issued now. ${short} component${short === 1 ? " is" : "s are"} short in the stores.` : "Materials can be issued now.",
      });
      order.reload();
    } catch (err) {
      toast.error(`Couldn't release ${w.number}`, err instanceof ApiError ? err.friendly : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            {w.number}
            <WorkOrderStatusBadge status={w.status} />
            {w.late ? <LateBadge /> : null}
          </span>
        }
        subtitle={
          w.created_by.startsWith("agent:") ? (
            <AgentDraftedBy createdBy={w.created_by} />
          ) : (
            <>
              {qty(w.qty)} {w.item.uom} of {w.item.name}
              {w.sales_order ? ` for ${w.sales_order}${w.customer ? `, ${w.customer}` : ""}` : " for stock"}
            </>
          )
        }
        actions={
          <>
            {canCancel ? (
              <Button variant="danger" onClick={() => setSheet("cancel")}>
                <Ban className="size-3.5" /> Cancel
              </Button>
            ) : null}
            {canClose ? (
              <Button variant={w.status === "completed" ? "primary" : "secondary"} onClick={() => setSheet("close")}>
                <Lock className="size-3.5" /> {w.status === "completed" ? "Close" : "Close short"}
              </Button>
            ) : null}
            {canIssue ? (
              <Button variant={w.status === "released" ? "primary" : "secondary"} onClick={() => setSheet("issue")}>
                <PackageOpen className="size-3.5" /> Issue materials
              </Button>
            ) : null}
            {canFinish ? (
              <Button variant={w.status === "in_progress" ? "primary" : "secondary"} onClick={() => setSheet("finish")}>
                <PackagePlus className="size-3.5" /> Finish quantity
              </Button>
            ) : null}
            {canRelease ? (
              <Button variant="primary" loading={busy} onClick={release}>
                <Check className="size-3.5" /> Release
              </Button>
            ) : null}
          </>
        }
        back={BACK}
      />

      <div className="grid gap-6 px-5 py-6 md:px-8 xl:grid-cols-[1fr_320px]">
        <div className="min-w-0 space-y-6">
          {w.status === "draft" ? (
            <Note tone="neutral">This is a draft. Nothing has moved yet. Release it when you are ready to issue materials and start production.</Note>
          ) : null}
          {w.shortages.length ? (
            <Note>
              {w.shortages.length === 1 ? "One component is" : `${w.shortages.length} components are`} short in{" "}
              <span className="font-mono text-[12px]">{w.materials_warehouse ?? "the materials warehouse"}</span>: {w.shortages.map((s) => `${s.sku} by ${qty(s.short)}`).join(", ")}.
            </Note>
          ) : null}

          <Card>
            <div className="p-4">
              <KV rows={facts(w)} />
            </div>
          </Card>

          {w.routed && w.operations.length ? <OperationsCard wo={w} canConfirm={canConfirm} onConfirm={setConfirming} /> : null}
          <MaterialsCard wo={w} canReturn={canReturn} onReturn={setReturning} />
          <ConfirmationsCard wo={w} canCancel={canUndo} onCancel={setUndoing} />
          <CostCard wo={w} />
          {w.status !== "draft" && w.status !== "cancelled" ? <ComparisonCard wo={w} /> : null}
          <LogCard wo={w} />
        </div>

        <aside className="min-w-0">
          <Section title="Activity" className="mt-0">
            <ActivityTimeline events={[...(w.activity ?? [])].sort((a, b) => b.seq - a.seq)} />
          </Section>
        </aside>
      </div>

      <IssueMaterialsSheet open={sheet === "issue"} onClose={() => setSheet(null)} wo={w} onDone={order.reload} />
      <FinishSheet open={sheet === "finish"} onClose={() => setSheet(null)} wo={w} onDone={order.reload} />
      <CloseWorkOrderSheet open={sheet === "close"} onClose={() => setSheet(null)} wo={w} onDone={order.reload} />
      <CancelWorkOrderSheet open={sheet === "cancel"} onClose={() => setSheet(null)} wo={w} onDone={order.reload} />
      <ReturnMaterialSheet open={!!returning} onClose={() => setReturning(null)} wo={w} material={returning} onDone={order.reload} />
      <ConfirmSheet open={!!confirming} onClose={() => setConfirming(null)} wo={w} op={confirming} onDone={order.reload} />
      <CancelConfirmationSheet open={!!undoing} onClose={() => setUndoing(null)} wo={w} conf={undoing} onDone={order.reload} />
    </div>
  );
}

function facts(w: WorkOrderDetail): [ReactNode, ReactNode][] {
  const rows: [ReactNode, ReactNode][] = [
    ["Item", <ItemLink key="it" sku={w.item.sku} name={w.item.name} />],
    ["Made", <span key="q" className="num">
      <Progress done={w.qty_done} total={w.qty} uom={w.item.uom} />
    </span>],
    ["Bill of materials", w.bom ? <BomLink key="bom" code={w.bom} /> : "—"],
    ["Costed by", w.routed ? `Routing, ${w.operations.length} step${w.operations.length === 1 ? "" : "s"}` : "Flat conversion cost from the BOM"],
    ["Started", date(w.date)],
    ["Due", <span key="due" className={w.late ? "text-danger" : undefined}>{date(w.due_date)}</span>],
  ];
  if (w.sales_order_id) {
    rows.push([
      "Sales order",
      <span key="so">
        <Link href={`/sales/sales_orders/${w.sales_order_id}`} className="hover:underline">
          {w.sales_order}
        </Link>
        {w.customer ? <span className="text-fg-muted"> · {w.customer}</span> : null}
      </span>,
    ]);
  } else rows.push(["Made for", "Stock"]);
  rows.push([
    "Warehouses",
    <span key="wh" className="inline-flex items-center gap-1 font-mono text-[12px]">
      {w.materials_warehouse ?? "—"}
      <ArrowRight className="size-3 text-fg-subtle" />
      {w.finished_warehouse ?? "—"}
    </span>,
  ]);
  if (w.operation) rows.push(["Now at", w.operation]);
  if (toNumber(w.scrap_qty)) rows.push(["Scrapped", <span key="sc" className="text-danger">{qty(w.scrap_qty)} {w.item.uom}</span>]);
  if (w.notes) rows.push(["Notes", <span key="n" className="whitespace-pre-line">{w.notes}</span>]);
  const agent = w.created_by.startsWith("agent:") ? w.created_by.slice(6) : null;
  rows.push([
    agent ? "Drafted by" : "Created by",
    agent ? (
      <Link key="by" href={`/agents/${agent}`} className="hover:underline">
        {actorName(w.created_by)}
      </Link>
    ) : (
      actorName(w.created_by)
    ),
  ]);
  rows.push(["Created", dateTime(w.created_at)]);
  if (w.closed_at) rows.push([w.status === "cancelled" ? "Cancelled" : "Closed", dateTime(w.closed_at)]);
  return rows;
}

function MaterialsCard({ wo: w, canReturn, onReturn }: { wo: WorkOrderDetail; canReturn: boolean; onReturn: (m: WorkOrderMaterial) => void }) {
  const short = new Map(w.shortages.map((s) => [s.sku, s.short]));
  const open = w.status === "draft" || w.status === "released" || w.status === "in_progress";
  return (
    <Card title={`Materials (${w.materials.length})`}>
      <div className="overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th>Component</th>
              <th className="num">Required</th>
              <th className="num">Issued</th>
              {open ? <th className="num">Available</th> : null}
              {open ? <th className="num">Short</th> : null}
              <th className="num">Issued value</th>
              {canReturn ? <th className="w-24" /> : null}
            </tr>
          </thead>
          <tbody>
            {w.materials.map((m) => {
              const s = short.get(m.sku);
              return (
                <tr key={m.sku}>
                  <td className="max-w-[300px]">
                    <ItemLink sku={m.sku} name={m.name} />
                  </td>
                  <td className="num">
                    <Qty value={m.required_qty} uom={m.uom} />
                  </td>
                  <td className="num">{toNumber(m.issued_qty) ? qty(m.issued_qty) : <span className="text-fg-subtle">—</span>}</td>
                  {open ? <td className="num text-fg-muted">{qty(m.available)}</td> : null}
                  {open ? <td className="num">{s ? <span className="text-danger">{qty(s)}</span> : <span className="text-fg-subtle">—</span>}</td> : null}
                  <td className="num text-fg-muted">{toNumber(m.issued_value) ? money(m.issued_value) : "—"}</td>
                  {canReturn ? (
                    <td className="text-right">
                      {toNumber(m.issued_qty) > 0 ? (
                        <Button size="sm" variant="ghost" onClick={() => onReturn(m)} title={`Return unused ${m.sku} to the stores`}>
                          <Undo2 className="size-3.5" /> Return
                        </Button>
                      ) : null}
                    </td>
                  ) : null}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function CostRow({ label, planned, actual, strong, hint }: { label: ReactNode; planned?: unknown; actual: unknown; strong?: boolean; hint?: ReactNode }) {
  const cls = strong ? "border-t border-line-strong font-medium" : "";
  return (
    <tr>
      <td className={cls}>
        {label}
        {hint ? <span className="ml-1.5 text-[12px] font-normal text-fg-subtle">{hint}</span> : null}
      </td>
      <td className={`num text-fg-muted ${cls}`}>{planned === undefined ? "" : money(planned)}</td>
      <td className={`num ${cls}`}>{money(actual)}</td>
    </tr>
  );
}

function CostCard({ wo: w }: { wo: WorkOrderDetail }) {
  const c = w.cost;
  const actualTotal = toNumber(c.material_issued) + toNumber(w.routed ? c.conversion_confirmed : c.conversion_absorbed);
  const plannedUnit = toNumber(w.qty) ? toNumber(c.planned_total) / toNumber(w.qty) : null;
  const wip = toNumber(c.wip);
  const variance = toNumber(c.variance);
  return (
    <Card title="Cost">
      <div className="overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th />
              <th className="num">Planned</th>
              <th className="num">Actual</th>
            </tr>
          </thead>
          <tbody>
            <CostRow label="Material" planned={c.planned_material} actual={c.material_issued} hint="issued" />
            <CostRow
              label="Conversion"
              planned={c.planned_conversion}
              actual={w.routed ? c.conversion_confirmed : c.conversion_absorbed}
              hint={w.routed ? "hours confirmed" : "labour and overhead"}
            />
            <CostRow label="Total" planned={c.planned_total} actual={actualTotal} strong />
          </tbody>
        </table>
      </div>
      <div className="grid gap-x-8 gap-y-1.5 border-t border-line px-4 py-3 text-[13px] sm:grid-cols-2">
        <div className="flex items-baseline justify-between gap-4">
          <span className="text-fg-muted">Finished goods value</span>
          <span className="num">{money(toNumber(c.material_absorbed) + toNumber(c.conversion_absorbed))}</span>
        </div>
        <div className="flex items-baseline justify-between gap-4">
          <span className="text-fg-muted">Still in work in progress</span>
          <span className="num">{wip ? money(wip) : <span className="text-fg-subtle">—</span>}</span>
        </div>
        <div className="flex items-baseline justify-between gap-4">
          <span className="text-fg-muted">Unit cost</span>
          <span className="num">
            {c.unit_cost !== null ? money(c.unit_cost) : <span className="text-fg-subtle">—</span>}
            {plannedUnit !== null ? <span className="ml-1.5 text-[12px] text-fg-subtle">planned {money(plannedUnit)}</span> : null}
          </span>
        </div>
        <div className="flex items-baseline justify-between gap-4">
          <span className="text-fg-muted">Variance written off</span>
          <span className={variance > 0 ? "num text-danger" : "num"}>{variance ? money(variance) : <span className="text-fg-subtle">—</span>}</span>
        </div>
      </div>
    </Card>
  );
}

function LogCard({ wo: w }: { wo: WorkOrderDetail }) {
  return (
    <Card title="Production log">
      {!w.log.length ? (
        <div className="px-4 py-6 text-center text-[13px] text-fg-muted">Nothing booked yet. Issued materials, confirmed hours, returns and finished goods show here.</div>
      ) : (
        <div className="overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th>Date</th>
                <th>What</th>
                <th>Item</th>
                <th className="num">Qty</th>
                <th className="num">Value</th>
                <th>Details</th>
              </tr>
            </thead>
            <tbody>
              {w.log.map((l, i) => (
                <tr key={i}>
                  <td className="whitespace-nowrap text-fg-muted">{date(l.date)}</td>
                  <td className="whitespace-nowrap">
                    {LOG_LABEL[l.kind] ?? l.kind}
                    <div className="text-[12px] text-fg-subtle">{actorName(l.by)}</div>
                  </td>
                  <td>{l.sku ? <span className="font-mono text-[12px]">{l.sku}</span> : <span className="text-fg-subtle">—</span>}</td>
                  <td className="num">{l.qty !== null ? qty(l.qty) : <span className="text-fg-subtle">—</span>}</td>
                  <td className="num">{toNumber(l.value) ? money(l.value) : <span className="text-fg-subtle">—</span>}</td>
                  <td className="max-w-[260px] text-[13px] text-fg-muted">
                    <div className="flex flex-wrap items-baseline gap-x-2">
                      {l.batch_no ? <span className="font-mono text-[12px]">batch {l.batch_no}</span> : null}
                      {l.note ? <span className="truncate">{l.note}</span> : null}
                      {l.journal_entry_id ? (
                        <Link href={`/books/journals/${l.journal_entry_id}`} className="hover:text-fg hover:underline">
                          journal
                        </Link>
                      ) : null}
                    </div>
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
