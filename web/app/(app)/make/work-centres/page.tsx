"use client";

import clsx from "clsx";
import { Factory, Pencil, Plus } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { LateBadge, MakeError, MakeTabs, MfgOff, mfgOff, workOrderHref } from "@/components/make";
import { hrs, OperationStatusBadge, WorkCentreSheet } from "@/components/routing";
import { ItemLink } from "@/components/stock";
import { Badge, Button, Card, EmptyState, LoadingRows, PageHeader, Stat } from "@/components/ui";
import { getCapacity, getDispatchQueue, listWorkCentres } from "@/lib/api";
import { date, money, moneyShort, qty, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { CapacityCell, WorkCentre } from "@/lib/types";

const WEEKS = 6;

export default function WorkCentresPage() {
  const { can } = useSession();
  const allowed = can("read:mfg.work_orders");
  const canCreate = can("mfg.create_work_centre");
  const canEdit = can("mfg.update_work_centre");
  const list = useApi(allowed ? listWorkCentres : null, [allowed]);
  const cap = useApi(allowed ? () => getCapacity(WEEKS) : null, [allowed]);
  const [editing, setEditing] = useState<WorkCentre | null>(null);
  const [creating, setCreating] = useState(false);
  const [queueCode, setQueueCode] = useState<string | null>(null);
  const off = mfgOff(list.error) || mfgOff(cap.error);

  const rows = list.data?.rows ?? [];
  const active = rows.filter((w) => w.is_active);
  const code = queueCode ?? active.find((w) => toNumber(w.open_load_hours) > 0)?.code ?? active[0]?.code ?? null;
  const totalHours = rows.reduce((t, w) => t + toNumber(w.hours_this_month), 0);
  const absorbed = rows.reduce((t, w) => t + toNumber(w.absorbed_this_month), 0);
  const load = rows.reduce((t, w) => t + toNumber(w.open_load_hours), 0);
  const overloaded = (cap.data?.rows ?? []).filter((r) => r.overloaded.length).length;

  if (!allowed) {
    return (
      <div>
        <PageHeader title="Make" />
        <EmptyState title="You don't have access to work centres" hint="Ask an admin for a role that can see work orders." />
      </div>
    );
  }

  const reload = () => {
    list.reload();
    cap.reload();
  };

  return (
    <div>
      <PageHeader
        title="Make"
        subtitle="Where the work happens, what an hour costs, and how full each week is."
        actions={
          off ? null : (
            <Button variant="primary" onClick={() => setCreating(true)} disabled={!canCreate} title={canCreate ? undefined : "Your role can't add work centres"}>
              <Plus className="size-3.5" /> New work centre
            </Button>
          )
        }
      >
        {off ? null : <MakeTabs className="mt-4 -mb-1" />}
      </PageHeader>

      {off ? (
        <MfgOff />
      ) : (
        <div className="space-y-6 px-5 py-6 md:px-8">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Work centres" value={list.data ? active.length : "—"} hint={list.data ? `${rows.length - active.length} switched off` : undefined} />
            <Stat label="Hours booked this month" value={list.data ? hrs(totalHours) : "—"} hint="From operation confirmations" />
            <Stat label="Cost absorbed this month" value={list.data ? moneyShort(absorbed) : "—"} hint="Charged to work in progress" />
            <Stat
              label="Open load"
              value={list.data ? hrs(load) : "—"}
              tone={overloaded ? "danger" : undefined}
              hint={overloaded ? `${overloaded} work centre${overloaded === 1 ? " is" : "s are"} over capacity in a week` : "Standard hours still to run"}
            />
          </div>

          <Card title="Work centres">
            {list.loading && !list.data ? (
              <LoadingRows rows={4} />
            ) : list.error ? (
              <MakeError error={list.error} onRetry={list.reload} compact />
            ) : !rows.length ? (
              <EmptyState icon={<Factory className="size-4" />} title="No work centres yet" hint="Add the machines, lines or desks where routing steps run." />
            ) : (
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Work centre</th>
                      <th>Cost centre</th>
                      <th className="num">Capacity a week</th>
                      <th className="num">Labour</th>
                      <th className="num">Overhead</th>
                      <th className="num">Rate</th>
                      <th className="num">This month</th>
                      <th className="num">Open load</th>
                      {canEdit ? <th className="w-16" /> : null}
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((w) => (
                      <tr key={w.code} className={w.is_active ? undefined : "text-fg-subtle"}>
                        <td className="max-w-[260px]">
                          <div className="flex items-center gap-2">
                            <span className="font-mono text-[12px]">{w.code}</span>
                            <span className="truncate">{w.name}</span>
                            {w.is_active ? null : <Badge>Off</Badge>}
                          </div>
                          <div className="text-[12px] text-fg-subtle">
                            {w.boms ? `Routed by ${w.boms} BOM${w.boms === 1 ? "" : "s"}` : "No BOM routes through it"}
                            {w.notes ? ` · ${w.notes}` : ""}
                          </div>
                        </td>
                        <td className="font-mono text-[12px] text-fg-muted">{w.cost_centre ?? "—"}</td>
                        <td className="num" title={`${qty(w.hours_per_day)} hours a day, ${w.days_per_week} days a week`}>
                          {hrs(w.weekly_hours)}
                        </td>
                        <td className="num text-fg-muted">{money(w.labour_rate)}</td>
                        <td className="num text-fg-muted">{money(w.overhead_rate)}</td>
                        <td className="num font-medium">{money(w.rate)}/h</td>
                        <td className="num">
                          {toNumber(w.hours_this_month) ? (
                            <>
                              {hrs(w.hours_this_month)}
                              <div className="text-[12px] text-fg-subtle">{money(w.absorbed_this_month)}</div>
                            </>
                          ) : (
                            <span className="text-fg-subtle">—</span>
                          )}
                        </td>
                        <td className="num">{toNumber(w.open_load_hours) ? hrs(w.open_load_hours) : <span className="text-fg-subtle">—</span>}</td>
                        {canEdit ? (
                          <td className="text-right">
                            <Button size="sm" variant="ghost" onClick={() => setEditing(w)} aria-label={`Edit ${w.code}`}>
                              <Pencil className="size-3.5" />
                            </Button>
                          </td>
                        ) : null}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <Card title={`Capacity, next ${WEEKS} weeks`}>
            {cap.loading && !cap.data ? (
              <LoadingRows rows={3} />
            ) : cap.error ? (
              <MakeError error={cap.error} onRetry={cap.reload} compact />
            ) : !cap.data?.rows.length ? (
              <EmptyState title="Nothing to plan" hint="Capacity shows once work centres are in use." />
            ) : (
              <>
                <div className="overflow-x-auto">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>Work centre</th>
                        {cap.data.weeks.map((wk, i) => (
                          <th key={wk} className="num whitespace-nowrap">
                            {i === 0 ? "This week" : `From ${date(wk).replace(/ \d{4}$/, "")}`}
                          </th>
                        ))}
                        <th className="num">Later</th>
                      </tr>
                    </thead>
                    <tbody>
                      {cap.data.rows.map((r) => (
                        <tr key={r.code}>
                          <td className="whitespace-nowrap">
                            <span className="font-mono text-[12px]">{r.code}</span> <span className="text-fg-muted">{r.name}</span>
                            {toNumber(r.late_hours) ? <div className="text-[12px] text-danger">{hrs(r.late_hours)} already late</div> : null}
                          </td>
                          {r.weeks.map((c) => (
                            <td key={c.week} className="num">
                              <LoadCell cell={c} />
                            </td>
                          ))}
                          <td className="num text-fg-muted">{toNumber(r.later_hours) ? hrs(r.later_hours) : "—"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div className="flex flex-wrap items-center gap-x-5 gap-y-1 border-t border-line px-4 py-3 text-[12px] text-fg-subtle">
                  <span className="inline-flex items-center gap-1.5">
                    <span className="h-2 w-3 rounded-sm bg-fg-muted" /> Released and started orders
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <span className="h-2 w-3 rounded-sm border border-dashed border-fg-subtle" /> Drafts not yet released
                  </span>
                  <span>Hours land in the week each order is due; late work counts this week.</span>
                </div>
              </>
            )}
          </Card>

          {active.length ? (
            <QueueCard
              code={code}
              centres={active}
              onPick={setQueueCode}
            />
          ) : null}
        </div>
      )}

      <WorkCentreSheet open={creating} onClose={() => setCreating(false)} centre={null} onDone={reload} />
      <WorkCentreSheet open={!!editing} onClose={() => setEditing(null)} centre={editing} onDone={reload} />
    </div>
  );
}

function LoadCell({ cell: c }: { cell: CapacityCell }) {
  const capH = toNumber(c.capacity);
  const firm = toNumber(c.firm);
  const draft = toNumber(c.draft);
  if (!firm && !draft) return <span className="text-fg-subtle">—</span>;
  const firmPct = capH ? Math.min(100, (firm / capH) * 100) : 0;
  const draftPct = capH ? Math.min(100 - firmPct, (draft / capH) * 100) : 0;
  const over = firm > capH;
  return (
    <div className="inline-flex flex-col items-end gap-1" title={`${hrs(firm)} firm${draft ? ` and ${hrs(draft)} in drafts` : ""} against ${hrs(capH)}`}>
      <span className={clsx("tabular-nums", over ? "text-danger" : undefined)}>
        {hrs(firm + draft)}
        <span className="text-fg-subtle"> / {toNumber(c.capacity).toLocaleString("en-IN")}</span>
      </span>
      <span className="relative flex h-1.5 w-20 overflow-hidden rounded-full bg-bg-muted">
        <span className={clsx("h-full", over ? "bg-danger" : firmPct > 75 ? "bg-warn" : "bg-fg-muted")} style={{ width: `${firmPct}%` }} />
        {draftPct ? <span className="h-full border border-dashed border-fg-subtle" style={{ width: `${draftPct}%` }} /> : null}
      </span>
    </div>
  );
}

function QueueCard({ code, centres, onPick }: { code: string | null; centres: WorkCentre[]; onPick: (c: string) => void }) {
  const router = useRouter();
  const queue = useApi(code ? () => getDispatchQueue(code) : null, [code]);
  const q = queue.data;
  return (
    <Card
      title="Queue"
      actions={
        <select className="input h-7 w-auto text-[13px]" aria-label="Work centre" value={code ?? ""} onChange={(e) => onPick(e.target.value)}>
          {centres.map((w) => (
            <option key={w.code} value={w.code}>
              {w.code} · {w.name}
            </option>
          ))}
        </select>
      }
    >
      {queue.loading && !q ? (
        <LoadingRows rows={3} />
      ) : queue.error ? (
        <MakeError error={queue.error} onRetry={queue.reload} compact />
      ) : !q?.rows.length ? (
        <EmptyState title="Nothing waiting here" hint="Released work orders with a step at this work centre show here, earliest due first." />
      ) : (
        <div className="overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th>Work order</th>
                <th>Step</th>
                <th>Item</th>
                <th className="num">Ready here</th>
                <th className="num">Done</th>
                <th className="num">Hours left</th>
                <th>Due</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {q.rows.map((r) => (
                <tr key={`${r.work_order_id}-${r.seq}`} className="row-link" onClick={() => router.push(workOrderHref(r.work_order_id))}>
                  <td className="font-medium whitespace-nowrap">{r.number}</td>
                  <td className="max-w-[200px] truncate">
                    <span className="font-mono text-[12px] text-fg-muted">{r.seq}</span> {r.description}
                  </td>
                  <td className="max-w-[220px]">
                    <ItemLink sku={r.item.sku} name={r.item.name} />
                  </td>
                  <td className="num">{toNumber(r.ready_qty) ? qty(r.ready_qty) : <span className="text-fg-subtle">0</span>}</td>
                  <td className="num text-fg-muted">
                    {qty(r.qty_good)} / {qty(r.qty)}
                    {toNumber(r.qty_scrap) ? <span className="text-danger"> · {qty(r.qty_scrap)} scrap</span> : null}
                  </td>
                  <td className="num">{hrs(r.remaining_hours)}</td>
                  <td className="whitespace-nowrap">
                    <span className="inline-flex items-center gap-1.5">
                      <span className={r.late ? "text-danger" : "text-fg-muted"}>{date(r.due_date)}</span>
                      {r.late ? <LateBadge /> : null}
                    </span>
                  </td>
                  <td>
                    <OperationStatusBadge status={r.status} />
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
