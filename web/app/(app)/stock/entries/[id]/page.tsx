"use client";

import { ArrowRight, Check, X } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState, type ReactNode } from "react";
import { ActivityTimeline } from "@/components/activity";
import { actorName, Amt, reportOutcome } from "@/components/books";
import { Note } from "@/components/books-actions";
import { CancelStockEntrySheet } from "@/components/stock-actions";
import { InventoryJournalsCard } from "@/components/doc-flow";
import { AgentDraftedBy, EntryKindBadge, InspectionStatusBadge, EntryStatusBadge, entryKindLabel, inventoryOff, InventoryOff, ItemLink, Qty, StockError } from "@/components/stock";
import { useToast } from "@/components/toast";
import { Button, Card, KV, LoadingRows, PageHeader, Section } from "@/components/ui";
import { ApiError, getStockEntry, submitStockEntry } from "@/lib/api";
import { date, dateTime, money, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { StockEntryDetail } from "@/lib/types";

export default function StockEntryPage() {
  const { id } = useParams<{ id: string }>();
  const { can } = useSession();
  const toast = useToast();
  const entry = useApi(() => getStockEntry(id), [id]);
  const [busy, setBusy] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const e = entry.data;

  if (entry.loading && !e) return <LoadingRows rows={12} />;
  if (inventoryOff(entry.error)) {
    return (
      <div>
        <PageHeader title="Stock entry" back={{ href: "/stock/entries", label: "Stock entries" }} />
        <InventoryOff />
      </div>
    );
  }
  if (entry.error || !e) {
    return (
      <div>
        <PageHeader title="Stock entry" back={{ href: "/stock/entries", label: "Stock entries" }} />
        {entry.error ? <StockError error={entry.error} onRetry={entry.reload} /> : null}
      </div>
    );
  }

  const label = entryKindLabel(e.kind, e.purpose);
  const draft = e.status === "draft";
  const canSubmit = draft && can("inv.submit_stock_entry");
  const canCancel = e.status !== "cancelled" && can("inv.cancel_stock_entry");

  const submit = async () => {
    setBusy(true);
    try {
      const out = await submitStockEntry(e.id);
      reportOutcome(toast, out, {
        title: `${label} ${out.result?.number ?? e.number} submitted`,
        body:
          e.kind === "transfer"
            ? "The stock has moved. Transfers keep their cost, so nothing is posted to the books."
            : out.result?.value !== undefined
              ? `The stock has moved and ${money(Math.abs(toNumber(out.result.value)))} is posted to the books.`
              : "The stock has moved.",
      });
      entry.reload();
    } catch (err) {
      toast.error(`Couldn't submit ${e.number}`, err instanceof ApiError ? err.friendly : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            {e.number}
            <EntryKindBadge kind={e.kind} purpose={e.purpose} />
            <EntryStatusBadge status={e.status} />
          </span>
        }
        subtitle={e.created_by.startsWith("agent:") ? <AgentDraftedBy createdBy={e.created_by} /> : subtitleFor(e)}
        actions={
          <>
            {canCancel ? (
              <Button variant="danger" onClick={() => setCancelling(true)}>
                <X className="size-3.5" /> Cancel
              </Button>
            ) : null}
            {canSubmit ? (
              <Button variant="primary" loading={busy} onClick={submit}>
                <Check className="size-3.5" /> Submit
              </Button>
            ) : null}
          </>
        }
        back={{ href: "/stock/entries", label: "Stock entries" }}
      />

      <div className="grid gap-6 px-5 py-6 md:px-8 xl:grid-cols-[1fr_320px]">
        <div className="min-w-0 space-y-6">
          {draft ? (
            <Note tone="neutral">
              {e.created_by.startsWith("agent:") ? (
                <>
                  An agent drafted this {label.toLowerCase()}. Check the lines, then submit it to move the stock
                  {e.kind === "transfer" ? "" : " and post its value to the books"}.
                </>
              ) : (
                <>
                  This is a draft. Nothing has moved yet. Submit it to move the stock
                  {e.kind === "transfer" ? "" : " and post its value to the books"}.
                </>
              )}
            </Note>
          ) : null}

          <Card>
            <div className="p-4">
              <KV rows={facts(e)} />
            </div>
          </Card>

          <LinesCard entry={e} />

          {e.inspections?.length ? (
            <Card title="Quality inspection">
              <ul className="divide-y divide-line">
                {e.inspections.map((lot) => (
                  <li key={lot.id} className="flex items-center justify-between gap-3 px-4 py-2.5 text-[13px]">
                    <Link href={`/stock/inspections/${lot.id}`} className="font-mono text-[12px] font-medium hover:underline">
                      {lot.number}
                    </Link>
                    <InspectionStatusBadge status={lot.status} />
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}

          {e.status !== "draft" && e.kind !== "transfer" ? <InventoryJournalsCard kind="entry" id={e.id} version={e.status} /> : null}
        </div>

        <aside className="min-w-0">
          <Section title="Activity" className="mt-0">
            <ActivityTimeline events={[...(e.activity ?? [])].sort((a, b) => b.seq - a.seq)} />
          </Section>
        </aside>
      </div>

      <CancelStockEntrySheet open={cancelling} onClose={() => setCancelling(false)} entry={e} onDone={entry.reload} />
    </div>
  );
}

function subtitleFor(e: StockEntryDetail): string {
  if (e.kind === "adjustment") return e.reason;
  if (e.kind === "receipt") return e.purpose === "opening" ? "Stock held when the books started" : e.supplier ? `From ${e.supplier}` : "Goods received";
  return `${e.from_warehouse ?? "—"} to ${e.to_warehouse ?? "—"}`;
}

function facts(e: StockEntryDetail): [ReactNode, ReactNode][] {
  const rows: [ReactNode, ReactNode][] = [["Date", date(e.date)]];
  if (e.kind === "transfer") {
    rows.push([
      "Warehouses",
      <span key="wh" className="inline-flex items-center gap-1 font-mono text-[12px]">
        {e.from_warehouse ?? "—"}
        <ArrowRight className="size-3 text-fg-subtle" />
        {e.to_warehouse ?? "—"}
      </span>,
    ]);
  } else {
    rows.push(["Warehouse", <span key="wh" className="font-mono text-[12px]">{e.to_warehouse ?? e.from_warehouse ?? "—"}</span>]);
  }
  if (e.kind === "receipt") rows.push(["Purpose", e.purpose === "opening" ? "Opening stock" : "Purchase"]);
  if (e.supplier) rows.push(["Supplier", e.supplier]);
  if (e.reference) rows.push(["Reference", e.reference]);
  if (e.reason_label) rows.push(["Reason code", e.reason_label]);
  if (e.reason) rows.push(["Reason", e.reason]);
  if (e.count)
    rows.push([
      "Physical count",
      <Link key="pc" href={`/stock/counts/${e.count.id}`} className="font-mono text-[12px] hover:underline">
        {e.count.number}
      </Link>,
    ]);
  if (e.status !== "draft") rows.push(["Value", <span key="v" className="num">{money(e.value)}</span>]);
  const agent = e.created_by.startsWith("agent:") ? e.created_by.slice(6) : null;
  rows.push([
    agent ? "Drafted by" : "Created by",
    agent ? (
      <Link key="by" href={`/agents/${agent}`} className="hover:underline">
        {actorName(e.created_by)}
      </Link>
    ) : (
      actorName(e.created_by)
    ),
  ]);
  rows.push(["Created", dateTime(e.created_at)]);
  return rows;
}

function LinesCard({ entry: e }: { entry: StockEntryDetail }) {
  const draft = e.status === "draft";
  const batched = e.lines.some((l) => l.batch_no);
  const counted = e.kind === "adjustment" && e.lines.some((l) => l.counted_qty !== null);
  const estimate = draft && e.kind === "receipt" ? e.lines.reduce((s, l) => s + toNumber(l.qty) * toNumber(l.rate), 0) : null;
  const total = draft ? estimate : e.lines.reduce((s, l) => s + toNumber(l.value), 0);
  const showValue = e.kind !== "transfer" || !draft;
  const showRate = e.kind === "receipt" || e.lines.some((l) => l.rate !== null);
  const span = 2 + (batched ? 1 : 0) + (counted ? 1 : 0) + 1 + (showRate ? 1 : 0);

  return (
    <Card title={`Lines (${e.lines.length})`}>
      <div className="overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th className="w-8">#</th>
              <th>Item</th>
              {batched ? <th>Batch</th> : null}
              {counted ? <th className="num">Counted</th> : null}
              <th className="num">{e.kind === "adjustment" ? "Change" : "Qty"}</th>
              {showRate ? <th className="num">{e.kind === "receipt" ? "Unit cost" : "Rate"}</th> : null}
              {showValue ? <th className="num">Value</th> : null}
            </tr>
          </thead>
          <tbody>
            {e.lines.map((l) => (
              <tr key={l.line_no}>
                <td className="text-fg-subtle tabular-nums">{l.line_no}</td>
                <td>
                  <ItemLink sku={l.sku} name={l.name} />
                </td>
                {batched ? (
                  <td className="whitespace-nowrap">
                    {l.batch_no ? (
                      <>
                        <span className="font-mono text-[12px]">{l.batch_no}</span>
                        {l.expiry_date ? <span className="ml-2 text-[12px] text-fg-subtle">expires {date(l.expiry_date)}</span> : null}
                      </>
                    ) : (
                      <span className="text-fg-subtle">—</span>
                    )}
                  </td>
                ) : null}
                {counted ? <td className="num">{l.counted_qty !== null ? <Qty value={l.counted_qty} uom={l.uom} /> : <span className="text-fg-subtle">—</span>}</td> : null}
                <td className="num">
                  {l.qty !== null ? (
                    <Qty value={l.qty} uom={l.uom} signed={e.kind === "adjustment"} />
                  ) : (
                    <span className="text-fg-subtle" title="Worked out from the count when the entry is submitted">
                      on submit
                    </span>
                  )}
                </td>
                {showRate ? <td className="num text-fg-muted">{l.rate !== null ? money(l.rate) : "—"}</td> : null}
                {showValue ? (
                  <td className="num">
                    {draft ? (
                      e.kind === "receipt" ? (
                        <span className="text-fg-muted">{money(toNumber(l.qty) * toNumber(l.rate))}</span>
                      ) : (
                        <span className="text-fg-subtle">—</span>
                      )
                    ) : (
                      <Amt value={l.value} signed />
                    )}
                  </td>
                ) : null}
              </tr>
            ))}
          </tbody>
          {showValue && total !== null ? (
            <tfoot>
              <tr>
                <td colSpan={span} className="border-t border-line-strong px-3 py-2.5 font-medium">
                  {draft ? "Estimated value" : "Total"}
                </td>
                <td className="num border-t border-line-strong px-3 py-2.5 font-medium">{money(total)}</td>
              </tr>
            </tfoot>
          ) : null}
        </table>
      </div>
    </Card>
  );
}
