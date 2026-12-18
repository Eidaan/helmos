"use client";

import { Check, CircleCheck, CircleX, Trash2, Undo2 } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import { ActivityTimeline } from "@/components/activity";
import { actorName } from "@/components/books";
import { Note } from "@/components/books-actions";
import { InventoryJournalsCard } from "@/components/doc-flow";
import { RecordInspectionSheet, ScrapRejectedSheet } from "@/components/quality-actions";
import { InspectionStatusBadge, inventoryOff, InventoryOff, ItemLink, Qty, StockError } from "@/components/stock";
import { Button, Card, KV, LoadingRows, PageHeader, Section } from "@/components/ui";
import { getInspection } from "@/lib/api";
import { date, dateTime, money, qty, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { InspectionLotDetail } from "@/lib/types";

const BACK = { href: "/stock/inspections", label: "Quality" };

export default function InspectionLotPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { can } = useSession();
  const lot = useApi(() => getInspection(id), [id]);
  const [deciding, setDeciding] = useState(false);
  const [scrapping, setScrapping] = useState(false);
  const l = lot.data;

  if (lot.loading && !l) return <LoadingRows rows={12} />;
  if (inventoryOff(lot.error)) {
    return (
      <div>
        <PageHeader title="Inspection lot" back={BACK} />
        <InventoryOff />
      </div>
    );
  }
  if (lot.error || !l) {
    return (
      <div>
        <PageHeader title="Inspection lot" back={BACK} />
        {lot.error ? <StockError error={lot.error} onRetry={lot.reload} /> : null}
      </div>
    );
  }

  const open = l.status === "open";
  const left = toNumber(l.rejected_left);
  const canDecide = open && can("inv.record_inspection");
  const canScrap = l.status === "decided" && left > 0 && can("inv.scrap_rejected");

  return (
    <div>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            {l.number}
            <InspectionStatusBadge status={l.status} rejectedLeft={l.rejected_left} />
          </span>
        }
        subtitle={
          <span>
            {qty(l.qty)} {l.uom} of {l.name}
            {l.supplier ? ` from ${l.supplier}` : ""}
          </span>
        }
        back={BACK}
        actions={
          <>
            {canScrap ? (
              <Button variant="danger" onClick={() => setScrapping(true)}>
                <Trash2 className="size-3.5" /> Scrap rejected
              </Button>
            ) : null}
            {l.status === "decided" && left > 0 && l.receipt ? (
              <Button onClick={() => router.push(`/buy/orders/${l.receipt?.order_id}`)} title="Open the purchase order to record the return">
                <Undo2 className="size-3.5" /> Return to supplier
              </Button>
            ) : null}
            {canDecide ? (
              <Button variant="primary" onClick={() => setDeciding(true)}>
                <Check className="size-3.5" /> Record decision
              </Button>
            ) : null}
          </>
        }
      />

      <div className="grid gap-6 px-5 py-6 md:px-8 xl:grid-cols-[1fr_320px]">
        <div className="min-w-0 space-y-6">
          {open ? (
            <Note>
              This stock is in quality inspection and can&apos;t be sold, issued or transferred yet. Its value is already in the books at the order rate. Record a decision to free the accepted
              part.
            </Note>
          ) : left > 0 ? (
            <Note>
              {qty(left)} {l.uom} rejected stock is still blocked in {l.warehouse}. Return it to the supplier from the purchase order (rejected stock goes back first), or scrap it.
            </Note>
          ) : null}

          <QuantityBar lot={l} />

          <Card>
            <div className="p-4">
              <KV rows={facts(l)} />
            </div>
          </Card>

          {l.checks.length ? (
            <Card title="Checks">
              <ul className="divide-y divide-line">
                {l.checks.map((c, i) => (
                  <li key={i} className="flex items-start gap-3 px-4 py-2.5 text-[13px]">
                    {c.result === "pass" ? <CircleCheck className="mt-0.5 size-4 shrink-0 text-ok" /> : <CircleX className="mt-0.5 size-4 shrink-0 text-danger" />}
                    <span className="flex-1">{c.name}</span>
                    {c.note ? <span className="text-fg-muted">{c.note}</span> : null}
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}

          {l.returns.length || l.scraps.length ? (
            <Card title="What happened to the rejected stock">
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Date</th>
                      <th>Action</th>
                      <th className="num">Quantity</th>
                      <th className="num">Value</th>
                    </tr>
                  </thead>
                  <tbody>
                    {l.returns.map((r) => (
                      <tr key={r.id}>
                        <td className="whitespace-nowrap">{date(r.date)}</td>
                        <td>
                          Returned to supplier on{" "}
                          <Link href={`/buy/returns/${r.id}`} className="font-mono text-[12px] hover:underline">
                            {r.number}
                          </Link>
                        </td>
                        <td className="num">
                          <Qty value={r.qty} uom={l.uom} />
                        </td>
                        <td className="num">{money(r.value)}</td>
                      </tr>
                    ))}
                    {l.scraps.map((s, i) => (
                      <tr key={`s${i}`}>
                        <td className="whitespace-nowrap">{date(s.date)}</td>
                        <td>
                          Scrapped: {s.reason}
                          {s.by ? <span className="text-fg-subtle"> · {actorName(s.by)}</span> : null}
                        </td>
                        <td className="num">
                          <Qty value={s.qty} uom={l.uom} />
                        </td>
                        <td className="num">{money(s.value)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          ) : null}

          <InventoryJournalsCard kind="inspection" id={l.id} version={l.scraps.length} />
        </div>

        <aside className="min-w-0">
          <Section title="Activity" className="mt-0">
            <ActivityTimeline events={[...(l.activity ?? [])].sort((a, b) => b.seq - a.seq)} />
          </Section>
        </aside>
      </div>

      <RecordInspectionSheet open={deciding} onClose={() => setDeciding(false)} lot={l} onDone={lot.reload} />
      <ScrapRejectedSheet open={scrapping} onClose={() => setScrapping(false)} lot={l} onDone={lot.reload} />
    </div>
  );
}

/** One bar for the lot: accepted, returned, scrapped and still blocked. */
function QuantityBar({ lot: l }: { lot: InspectionLotDetail }) {
  const total = toNumber(l.qty) || 1;
  if (l.status !== "decided") return null;
  const parts = [
    { label: "Accepted", value: toNumber(l.accepted_qty), cls: "bg-ok" },
    { label: "Returned", value: toNumber(l.returned_qty), cls: "bg-fg-subtle" },
    { label: "Scrapped", value: toNumber(l.scrapped_qty), cls: "bg-fg-muted" },
    { label: "Still blocked", value: toNumber(l.rejected_left), cls: "bg-danger" },
  ].filter((p) => p.value > 0);
  return (
    <Card>
      <div className="space-y-3 p-4">
        <div className="flex h-2 overflow-hidden rounded-full bg-bg-subtle">
          {parts.map((p) => (
            <div key={p.label} className={p.cls} style={{ width: `${(p.value / total) * 100}%` }} />
          ))}
        </div>
        <div className="flex flex-wrap gap-x-5 gap-y-1 text-[13px]">
          {parts.map((p) => (
            <span key={p.label} className="inline-flex items-center gap-1.5">
              <span className={`size-2 rounded-full ${p.cls}`} />
              <span className="text-fg-muted">{p.label}</span>
              <span className="num">
                {qty(p.value)} {l.uom}
              </span>
            </span>
          ))}
        </div>
      </div>
    </Card>
  );
}

function facts(l: InspectionLotDetail): [ReactNode, ReactNode][] {
  const rows: [ReactNode, ReactNode][] = [
    ["Item", <ItemLink key="i" sku={l.sku} name={l.name} />],
    ["Received", date(l.date)],
    ["Warehouse", <span key="w" className="font-mono text-[12px]">{l.warehouse}</span>],
  ];
  if (l.batch) rows.push(["Batch", <span key="b" className="font-mono text-[12px]">{l.batch}</span>]);
  rows.push(["Quantity", <Qty key="q" value={l.qty} uom={l.uom} />]);
  rows.push(["Value", <span key="v" className="num">{money(l.value)} at {money(l.rate)}</span>]);
  if (l.receipt) {
    rows.push([
      "Goods receipt",
      <span key="g">
        <span className="font-mono text-[12px]">{l.receipt.number}</span>
        {l.receipt.order ? (
          <>
            {" "}
            on{" "}
            <Link href={`/buy/orders/${l.receipt.order_id}`} className="font-mono text-[12px] hover:underline">
              {l.receipt.order}
            </Link>
          </>
        ) : null}
      </span>,
    ]);
    rows.push([
      "Supplier",
      <Link key="s" href={`/buy/suppliers/${l.receipt.supplier_id}`} className="hover:underline">
        {l.receipt.supplier}
      </Link>,
    ]);
  } else if (l.supplier) rows.push(["Supplier", l.supplier]);
  if (l.stock_entry)
    rows.push([
      "Stock entry",
      <Link key="e" href={`/stock/entries/${l.stock_entry.id}`} className="font-mono text-[12px] hover:underline">
        {l.stock_entry.number}
      </Link>,
    ]);
  if (l.reference) rows.push(["Reference", l.reference]);
  if (l.defect) rows.push(["Defect", <span key="d" className="text-danger">{l.defect}</span>]);
  if (l.notes) rows.push(["Notes", l.notes]);
  if (l.decided_by) rows.push(["Decided", `${actorName(l.decided_by)}${l.decided_at ? `, ${dateTime(l.decided_at)}` : ""}`]);
  return rows;
}
