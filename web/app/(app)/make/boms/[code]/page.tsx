"use client";

import { Archive, ArchiveRestore, Plus, Star } from "lucide-react";
import { useParams } from "next/navigation";
import { useState, type ReactNode } from "react";
import { actorName } from "@/components/books";
import { Note } from "@/components/books-actions";
import { BomLink, CostTree, MakeError, MfgOff, mfgOff } from "@/components/make";
import { BomStatusSheet, NewWorkOrderSheet, type BomChange } from "@/components/make-actions";
import { RoutingCard, RoutingSheet } from "@/components/routing";
import { ItemLink, Qty } from "@/components/stock";
import { Badge, Button, Card, KV, LoadingRows, PageHeader, Section } from "@/components/ui";
import { getBom } from "@/lib/api";
import { dateTime, money, qty, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { BomDetail } from "@/lib/types";

const BACK = { href: "/make/boms", label: "Bills of materials" };

export default function BomPage() {
  const { code } = useParams<{ code: string }>();
  const ref = decodeURIComponent(code);
  const { can } = useSession();
  const bom = useApi(() => getBom(ref), [ref]);
  const [change, setChange] = useState<BomChange | null>(null);
  const [drafting, setDrafting] = useState(false);
  const [routing, setRouting] = useState(false);
  const b = bom.data;

  if (bom.loading && !b) return <LoadingRows rows={12} />;
  if (mfgOff(bom.error)) {
    return (
      <div>
        <PageHeader title="Bill of materials" back={BACK} />
        <MfgOff />
      </div>
    );
  }
  if (bom.error || !b) {
    return (
      <div>
        <PageHeader title="Bill of materials" back={BACK} />
        {bom.error ? <MakeError error={bom.error} onRetry={bom.reload} /> : null}
      </div>
    );
  }

  const canStatus = can("mfg.set_bom_status");
  const canDraft = b.is_active && can("mfg.create_work_order");

  return (
    <div>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            <span className="font-mono">{b.code}</span>
            {b.is_default ? <Badge tone="accent">Default</Badge> : null}
            {b.is_active ? null : <Badge>Retired</Badge>}
          </span>
        }
        subtitle={`Makes ${qty(b.output_qty)} ${b.item.uom} of ${b.item.name} a batch`}
        actions={
          <>
            {canStatus && b.is_active ? (
              <Button variant="danger" onClick={() => setChange("retire")}>
                <Archive className="size-3.5" /> Retire
              </Button>
            ) : null}
            {canStatus && !b.is_active ? (
              <Button onClick={() => setChange("reactivate")}>
                <ArchiveRestore className="size-3.5" /> Reactivate
              </Button>
            ) : null}
            {canStatus && b.is_active && !b.is_default ? (
              <Button onClick={() => setChange("default")}>
                <Star className="size-3.5" /> Make default
              </Button>
            ) : null}
            {canDraft ? (
              <Button variant="primary" onClick={() => setDrafting(true)}>
                <Plus className="size-3.5" /> New work order
              </Button>
            ) : null}
          </>
        }
        back={BACK}
      />

      <div className="grid gap-6 px-5 py-6 md:px-8 xl:grid-cols-[1fr_320px]">
        <div className="min-w-0 space-y-6">
          {b.cost.missing.length ? (
            <Note>
              No cost yet for {b.cost.missing.join(", ")}. {b.cost.missing.length === 1 ? "It has" : "They have"} never been in stock and {b.cost.missing.length === 1 ? "has" : "have"} no bill of
              materials, so the unit cost below leaves {b.cost.missing.length === 1 ? "it" : "them"} out. Record a purchase receipt to give {b.cost.missing.length === 1 ? "it" : "them"} a cost.
            </Note>
          ) : null}
          {!b.is_active ? <Note tone="neutral">This BOM is retired. Work orders already raised on it keep it; new work orders can&apos;t use it.</Note> : null}

          <LinesCard bom={b} />
          <RoutingCard bom={b} canEdit={can("mfg.set_bom_routing")} onEdit={() => setRouting(true)} />

          <Card title="Cost roll-up">
            <CostTree tree={b.cost.tree} />
            <div className="border-t border-line px-4 py-3 text-[13px] text-fg-subtle">
              For one batch of {qty(b.output_qty)} {b.item.uom}, scrap included. Costs come from stock on hand, or from a component&apos;s own BOM when it has none in stock.
            </div>
          </Card>
        </div>

        <aside className="min-w-0 space-y-6">
          <CostSummary bom={b} />
          <Card>
            <div className="p-4">
              <KV rows={facts(b)} />
            </div>
          </Card>
          <Section title="Where used" className="mt-0">
            {b.where_used.length ? (
              <ul className="space-y-1.5 text-[13px]">
                {b.where_used.map((u) => (
                  <li key={u.code} className="flex items-baseline gap-2">
                    <BomLink code={u.code} />
                    <span className="font-mono text-[12px] text-fg-subtle">{u.sku}</span>
                    {u.is_default ? <Badge tone="accent">Default</Badge> : null}
                  </li>
                ))}
              </ul>
            ) : (
              <div className="text-[13px] text-fg-subtle">{b.item.sku} is not a component of any other active BOM.</div>
            )}
          </Section>
        </aside>
      </div>

      <RoutingSheet open={routing} onClose={() => setRouting(false)} bom={b} onDone={bom.reload} />
      <BomStatusSheet open={!!change} change={change} onClose={() => setChange(null)} bom={b} onDone={bom.reload} />
      <NewWorkOrderSheet open={drafting} onClose={() => setDrafting(false)} preset={{ sku: b.item.sku, bom: b.is_default ? undefined : b.code }} />
    </div>
  );
}

function facts(b: BomDetail): [ReactNode, ReactNode][] {
  const rows: [ReactNode, ReactNode][] = [
    ["Makes", <ItemLink key="it" sku={b.item.sku} name={b.item.name} />],
    ["Batch", <Qty key="q" className="num" value={b.output_qty} uom={b.item.uom} />],
    [
      "Conversion",
      b.operations.length ? (
        `From ${b.operations.length} routing step${b.operations.length === 1 ? "" : "s"}`
      ) : (
        <span key="c" className="num">
          {money(b.conversion_cost)} a batch
        </span>
      ),
    ],
  ];
  if (b.notes) rows.push(["Notes", <span key="n" className="whitespace-pre-line">{b.notes}</span>]);
  rows.push(["Created by", actorName(b.created_by)]);
  rows.push(["Created", dateTime(b.created_at)]);
  return rows;
}

function CostSummary({ bom: b }: { bom: BomDetail }) {
  const c = b.cost;
  const margin = c.margin_pct !== null ? toNumber(c.margin_pct) : null;
  return (
    <Card>
      <div className="space-y-1.5 p-4 text-[13px]">
        <div className="flex items-baseline justify-between gap-4">
          <span className="text-fg-muted">Material a unit</span>
          <span className="num">{money(c.material_per_unit)}</span>
        </div>
        <div className="flex items-baseline justify-between gap-4">
          <span className="text-fg-muted">Conversion a unit</span>
          <span className="num">{money(c.conversion_per_unit)}</span>
        </div>
        <div className="flex items-baseline justify-between gap-4 border-t border-line pt-1.5 font-medium">
          <span>Unit cost</span>
          <span className="num">{c.unit_cost !== null ? money(c.unit_cost) : "—"}</span>
        </div>
        <div className="flex items-baseline justify-between gap-4 pt-2">
          <span className="text-fg-muted">Selling price</span>
          <span className="num">{toNumber(c.selling_price) ? money(c.selling_price) : "—"}</span>
        </div>
        <div className="flex items-baseline justify-between gap-4">
          <span className="text-fg-muted">Margin</span>
          <span className={margin !== null && margin < 0 ? "num text-danger" : "num"}>{margin !== null ? `${margin.toLocaleString("en-IN", { maximumFractionDigits: 1 })}%` : "—"}</span>
        </div>
      </div>
    </Card>
  );
}

function LinesCard({ bom: b }: { bom: BomDetail }) {
  return (
    <Card title={`Components (${b.lines.length})`}>
      <div className="overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th className="w-8">#</th>
              <th>Component</th>
              <th className="num">Qty per batch</th>
              <th className="num">Scrap</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {b.lines.map((l) => (
              <tr key={l.line_no}>
                <td className="text-fg-subtle tabular-nums">{l.line_no}</td>
                <td className="max-w-[320px]">
                  <ItemLink sku={l.sku} name={l.name} />
                </td>
                <td className="num">
                  <Qty value={l.qty} uom={l.uom} />
                </td>
                <td className="num text-fg-muted">{toNumber(l.scrap_pct) ? `${qty(l.scrap_pct)}%` : "—"}</td>
                <td>{l.has_bom ? <Badge title="Made here from its own bill of materials">made here</Badge> : null}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
