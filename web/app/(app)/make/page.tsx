"use client";

import { ArrowRight, ClipboardList, Factory, PackageCheck, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { reportOutcome } from "@/components/books";
import { LateBadge, MakeError, MakeTabs, MfgOff, mfgOff, Progress, useMakeSections, WipLine, workOrderHref, WorkOrderStatusBadge } from "@/components/make";
import { NewWorkOrderSheet } from "@/components/make-actions";
import { ItemLink, Qty } from "@/components/stock";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, EmptyState, LoadingRows, PageHeader, Skeleton, Stat } from "@/components/ui";
import { ApiError, createWorkOrder, getMfgOverview, getMfgPlan, listWorkOrders } from "@/lib/api";
import { date, isoDay, money, moneyShort, qty, toNumber } from "@/lib/format";
import { useApi, useHotkeys, type ApiState } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { MfgPlan, PlanMake } from "@/lib/types";

const HORIZONS = [14, 30, 60, 90];

export default function MakeOverviewPage() {
  const router = useRouter();
  const { can } = useSession();
  const sections = useMakeSections();
  const allowed = can("read:mfg.work_orders");
  const canPlan = can("read:mfg.plan");
  const canCreate = can("mfg.create_work_order");
  const [horizon, setHorizon] = useState(30);
  const [creating, setCreating] = useState(false);

  const overview = useApi(allowed ? getMfgOverview : null, [allowed]);
  const plan = useApi(canPlan ? () => getMfgPlan(horizon) : null, [canPlan, horizon]);
  const open = useApi(allowed ? () => listWorkOrders({ status: "open", limit: 50 }) : null, [allowed]);
  const d = overview.data;
  const off = mfgOff(overview.error) || mfgOff(plan.error) || mfgOff(open.error);

  // Without work order access the overview can't load: open the first tab this person may see.
  useEffect(() => {
    if (!allowed && sections.length) router.replace(sections[0].value);
  }, [allowed, sections, router]);

  useHotkeys({
    n: (e) => {
      if (!canCreate || off || !allowed) return;
      e.preventDefault();
      setCreating(true);
    },
  });

  if (!allowed) {
    return sections.length ? (
      <LoadingRows rows={8} />
    ) : canPlan ? (
      <div>
        <PageHeader title="Make" subtitle="What to make and what it needs." />
        <div className="space-y-6 px-5 py-6 md:px-8">
          <PlanCards plan={plan} horizon={horizon} setHorizon={setHorizon} canCreate={canCreate} />
        </div>
      </div>
    ) : (
      <div>
        <PageHeader title="Make" />
        <EmptyState title="You don't have access to manufacturing" hint="Ask an admin for a role that can see work orders, bills of materials or the production plan." />
      </div>
    );
  }

  const wo = d?.work_orders;
  const openCount = wo ? wo.draft + wo.released + wo.in_progress : 0;
  const variance = toNumber(d?.variance_this_month);

  return (
    <div>
      <PageHeader
        title="Make"
        subtitle="What to make, what it needs and what it cost."
        actions={
          off ? null : (
            <Button variant="primary" onClick={() => setCreating(true)} disabled={!canCreate} kbd="N" title={canCreate ? undefined : "Your role can't create work orders"}>
              <Plus className="size-3.5" /> New work order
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
          {overview.error && !d ? (
            <Card>
              <MakeError error={overview.error} onRetry={overview.reload} />
            </Card>
          ) : !d || !wo ? (
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              {Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-[108px] rounded-xl" />
              ))}
            </div>
          ) : (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                <Stat
                  label="Open work orders"
                  value={openCount}
                  hint={openCount ? `${wo.draft} draft · ${wo.released} released · ${wo.in_progress} in progress` : "Nothing in production"}
                />
                <Stat label="Late" value={d.late} tone={d.late ? "danger" : undefined} hint={d.late ? "Past their due date" : "Everything is on time"} />
                <Stat
                  label="Made this month"
                  value={moneyShort(d.finished_this_month.value)}
                  hint={`${d.finished_this_month.receipts.toLocaleString("en-IN")} receipt${d.finished_this_month.receipts === 1 ? "" : "s"} of finished goods`}
                />
                <Stat
                  label="Variance this month"
                  value={moneyShort(variance)}
                  tone={variance > 0 ? "danger" : undefined}
                  hint={variance ? "Written off when closing work orders" : "No write-offs on closing"}
                />
              </div>
              <WipLine check={d.wip} />
            </div>
          )}

          {canPlan ? <PlanCards plan={plan} horizon={horizon} setHorizon={setHorizon} canCreate={canCreate} onDrafted={open.reload} /> : null}

          <Card
            title="Open work orders"
            actions={
              <Link href="/make/work-orders" className="inline-flex items-center gap-1 text-[13px] text-fg-muted hover:text-fg">
                All work orders <ArrowRight className="size-3.5" />
              </Link>
            }
          >
            {open.loading && !open.data ? (
              <LoadingRows rows={4} />
            ) : open.error ? (
              <MakeError error={open.error} onRetry={open.reload} compact />
            ) : !open.data?.length ? (
              <EmptyState
                icon={<ClipboardList className="size-4" />}
                title="No open work orders"
                hint="Draft one from the plan above, or start a new work order for any item with a bill of materials."
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Number</th>
                      <th>Item</th>
                      <th className="num">Made</th>
                      <th>Due</th>
                      <th>For</th>
                      <th>Status</th>
                      <th className="num">In progress</th>
                    </tr>
                  </thead>
                  <tbody>
                    {open.data.map((w) => (
                      <tr key={w.id} className="row-link" onClick={() => router.push(workOrderHref(w.id))}>
                        <td className="font-medium whitespace-nowrap">{w.number}</td>
                        <td className="max-w-[300px]">
                          <ItemLink sku={w.item.sku} name={w.item.name} />
                        </td>
                        <td className="num">
                          <Progress done={w.qty_done} total={w.qty} uom={w.item.uom} />
                        </td>
                        <td className="whitespace-nowrap">
                          <span className="inline-flex items-center gap-1.5">
                            <span className={w.late ? "text-danger" : "text-fg-muted"}>{date(w.due_date)}</span>
                            {w.late ? <LateBadge /> : null}
                          </span>
                        </td>
                        <td className="whitespace-nowrap text-fg-muted">{w.sales_order ?? "Stock"}</td>
                        <td className="whitespace-nowrap">
                          <WorkOrderStatusBadge status={w.status} />
                          {w.operation ? <div className="mt-0.5 max-w-[180px] truncate text-[12px] text-fg-subtle">At {w.operation}</div> : null}
                        </td>
                        <td className="num text-fg-muted">{toNumber(w.wip) ? money(w.wip) : "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      )}

      <NewWorkOrderSheet open={creating} onClose={() => setCreating(false)} />
    </div>
  );
}

/* ------------------------------------------------------------------ plan */

function PlanCards({
  plan,
  horizon,
  setHorizon,
  canCreate,
  onDrafted,
}: {
  plan: ApiState<MfgPlan>;
  horizon: number;
  setHorizon: (n: number) => void;
  canCreate: boolean;
  onDrafted?: () => void;
}) {
  const p = plan.data;
  return (
    <div className="grid gap-6 xl:grid-cols-2">
      <Card
        title="To make"
        actions={
          <select className="input h-7 w-auto text-[13px]" aria-label="Look ahead" value={horizon} onChange={(e) => setHorizon(Number(e.target.value))}>
            {HORIZONS.map((h) => (
              <option key={h} value={h}>
                Next {h} days
              </option>
            ))}
          </select>
        }
      >
        {plan.loading && !p ? (
          <LoadingRows rows={4} />
        ) : plan.error ? (
          <MakeError error={plan.error} onRetry={plan.reload} compact />
        ) : !p?.make.length ? (
          <EmptyState
            icon={<Factory className="size-4" />}
            title="Nothing to make"
            hint={`Stock and open work orders cover every sales order due in the next ${horizon} days, and nothing made here is below its reorder level.`}
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="table">
              <thead>
                <tr>
                  <th>Item</th>
                  <th className="num">Qty</th>
                  <th>For</th>
                  <th>Due</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {p.make.map((m, i) => (
                  <MakeRow key={`${m.sku}-${m.sales_order_id ?? "stock"}-${i}`} row={m} canCreate={canCreate} onDone={() => {
                    plan.reload();
                    onDrafted?.();
                  }} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card title="Short for production">
        {plan.loading && !p ? (
          <LoadingRows rows={4} />
        ) : plan.error ? (
          <MakeError error={plan.error} onRetry={plan.reload} compact />
        ) : !p?.buy.length ? (
          <EmptyState icon={<PackageCheck className="size-4" />} title="Nothing short" hint="The stores hold every component that open and suggested work orders need." />
        ) : (
          <div className="overflow-x-auto">
            <table className="table">
              <thead>
                <tr>
                  <th>Component</th>
                  <th className="num">Needed</th>
                  <th className="num">On hand</th>
                  <th className="num">Short now</th>
                </tr>
              </thead>
              <tbody>
                {p.buy.map((b) => {
                  const needed = toNumber(b.needed_open) + toNumber(b.needed_planned);
                  const now = toNumber(b.short_now);
                  return (
                    <tr key={b.sku}>
                      <td className="max-w-[280px]">
                        <div className="flex min-w-0 items-center gap-2">
                          <ItemLink sku={b.sku} name={b.name} />
                          {b.made_here ? <Badge>made here</Badge> : null}
                        </div>
                        {b.lead_time_days ? <div className="mt-0.5 text-[12px] text-fg-subtle">Takes about {b.lead_time_days} days to arrive</div> : null}
                      </td>
                      <td className="num" title={`${qty(b.needed_open)} for open work orders, ${qty(b.needed_planned)} for suggested ones`}>
                        <Qty value={needed} uom={b.uom} />
                      </td>
                      <td className="num text-fg-muted">{qty(b.on_hand)}</td>
                      <td className="num">
                        {now ? <span className="text-danger">{qty(now)}</span> : <span className="text-fg-subtle" title={`Short ${qty(b.short)} once suggested work orders are raised`}>—</span>}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}

function MakeRow({ row: m, canCreate, onDone }: { row: PlanMake; canCreate: boolean; onDone: () => void }) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const today = isoDay();
  const late = !!m.due_date && m.due_date < today;

  const draft = async () => {
    setBusy(true);
    try {
      const out = await createWorkOrder({
        sku: m.sku,
        qty: m.qty,
        ...(m.sales_order_id ? { sales_order_id: m.sales_order_id } : {}),
        // A work order can't be due before it starts: a late order is due today.
        ...(m.due_date ? { due_date: late ? today : m.due_date } : {}),
      });
      const ran = reportOutcome(toast, out, {
        title: out.result?.number ? `Work order ${out.result.number} drafted` : "Work order drafted",
        body: `${qty(m.qty)} ${m.uom} of ${m.sku}${m.sales_order ? ` for ${m.sales_order}` : " for stock"}.${late ? " The sales order is already late, so it is due today." : ""}`,
        href: out.result?.id ? workOrderHref(out.result.id) : undefined,
        hrefLabel: "Open the work order",
      });
      if (ran) onDone();
    } catch (e) {
      toast.error(`Couldn't draft a work order for ${m.sku}`, e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <tr>
      <td className="max-w-[260px]">
        <ItemLink sku={m.sku} name={m.name} />
      </td>
      <td className="num">
        <Qty value={m.qty} uom={m.uom} />
      </td>
      <td className="max-w-[200px]">
        {m.sales_order_id ? (
          <Link href={`/sales/sales_orders/${m.sales_order_id}`} className="block truncate hover:underline">
            {m.sales_order}
            {m.customer ? <span className="text-fg-muted"> · {m.customer}</span> : null}
          </Link>
        ) : (
          <span className="text-fg-muted" title={m.reorder_level ? `${qty(m.on_hand)} on hand, reorder level ${qty(m.reorder_level)}` : undefined}>
            For stock
          </span>
        )}
      </td>
      <td className={late ? "whitespace-nowrap text-danger" : "whitespace-nowrap text-fg-muted"}>{date(m.due_date)}</td>
      <td className="text-right">
        <Button size="sm" loading={busy} disabled={!canCreate} onClick={draft} title={canCreate ? `Draft a work order for ${qty(m.qty)} ${m.uom}` : "Your role can't create work orders"}>
          Draft work order
        </Button>
      </td>
    </tr>
  );
}
