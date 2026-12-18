"use client";

import { AlertTriangle, Check, Save, Search, X } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { ActivityTimeline } from "@/components/activity";
import { actorName, reportOutcome } from "@/components/books";
import { Note } from "@/components/books-actions";
import { InventoryJournalsCard } from "@/components/doc-flow";
import { CancelStockCountSheet } from "@/components/quality-actions";
import { CountStatusBadge, inventoryOff, InventoryOff, ItemLink, StockError } from "@/components/stock";
import { useToast } from "@/components/toast";
import { Button, Card, LoadingRows, PageHeader, Section, Stat, Tabs } from "@/components/ui";
import { ApiError, enterCounts, getStockCount, postStockCount } from "@/lib/api";
import { date, money, qty, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { StockCountLine } from "@/lib/types";

const BACK = { href: "/stock/counts", label: "Counts" };
type Filter = "all" | "todo" | "diff";

function cleanQty(v: string): string {
  const s = v.replace(/[^0-9.]/g, "");
  const [a, ...rest] = s.split(".");
  return rest.length ? `${a}.${rest.join("").slice(0, 3)}` : a;
}

export default function StockCountPage() {
  const { id } = useParams<{ id: string }>();
  const { can } = useSession();
  const toast = useToast();
  const count = useApi(() => getStockCount(id), [id]);
  const c = count.data;
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [filter, setFilter] = useState<Filter>("all");
  const [query, setQuery] = useState("");
  const [saving, setSaving] = useState(false);
  const [posting, setPosting] = useState(false);
  const [cancelling, setCancelling] = useState(false);

  useEffect(() => {
    if (!c) return;
    setDraft(Object.fromEntries(c.lines.map((l) => [l.id, l.counted_qty !== null ? String(toNumber(l.counted_qty)) : ""])));
  }, [c]);

  const editable = !!c && (c.status === "open" || c.status === "counted") && can("inv.enter_counts");
  const changed = useMemo(() => (c ? c.lines.filter((l) => draft[l.id] !== undefined && draft[l.id] !== "" && (l.counted_qty === null || toNumber(draft[l.id]) !== toNumber(l.counted_qty))) : []), [c, draft]);

  const live = useMemo(() => {
    if (!c) return { gain: 0, loss: 0, diffs: 0, counted: 0 };
    let gain = 0;
    let loss = 0;
    let diffs = 0;
    let counted = 0;
    for (const l of c.lines) {
      const v = draft[l.id];
      if (v === undefined || v === "") continue;
      counted++;
      const d = toNumber(v) - toNumber(l.book_qty);
      if (d) diffs++;
      const val = c.status === "posted" ? toNumber(l.value) : d * toNumber(l.rate);
      if (val > 0) gain += val;
      else loss -= val;
    }
    return { gain, loss, diffs, counted };
  }, [c, draft]);

  const rows = useMemo(() => {
    if (!c) return [];
    const q = query.trim().toLowerCase();
    return c.lines.filter((l) => {
      if (q && !`${l.sku} ${l.name} ${l.batch ?? ""}`.toLowerCase().includes(q)) return false;
      const v = draft[l.id];
      if (filter === "todo") return v === undefined || v === "";
      if (filter === "diff") return v !== undefined && v !== "" && toNumber(v) !== toNumber(l.book_qty);
      return true;
    });
  }, [c, draft, filter, query]);

  if (count.loading && !c) return <LoadingRows rows={12} />;
  if (inventoryOff(count.error)) {
    return (
      <div>
        <PageHeader title="Physical count" back={BACK} />
        <InventoryOff />
      </div>
    );
  }
  if (count.error || !c) {
    return (
      <div>
        <PageHeader title="Physical count" back={BACK} />
        {count.error ? <StockError error={count.error} onRetry={count.reload} /> : null}
      </div>
    );
  }

  const save = async () => {
    setSaving(true);
    try {
      const out = await enterCounts({ count_id: c.id, lines: changed.map((l) => ({ line_id: l.id, counted_qty: draft[l.id] })) });
      reportOutcome(toast, out, {
        title: `${changed.length} line${changed.length === 1 ? "" : "s"} saved`,
        body: out.result?.lines_left ? `${out.result.lines_left} still to count.` : "Every line is counted. Post the count to book the differences.",
      });
      count.reload();
    } catch (e) {
      toast.error("Couldn't save the counts", e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setSaving(false);
    }
  };

  const post = async () => {
    setPosting(true);
    try {
      const out = await postStockCount(c.id);
      reportOutcome(toast, out, {
        title: `${c.number} posted`,
        body: out.result ? `${out.result.differences} difference${out.result.differences === 1 ? "" : "s"} booked: ${money(out.result.gain_value)} gain, ${money(out.result.loss_value)} loss.` : undefined,
      });
      count.reload();
    } catch (e) {
      toast.error(`Couldn't post ${c.number}`, e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setPosting(false);
    }
  };

  const moved = c.lines.filter((l) => l.moved_since);
  const canPost = c.status === "counted" && !changed.length && can("inv.post_stock_count");
  const canCancel = (c.status === "open" || c.status === "counted") && can("inv.cancel_stock_count");
  const net = live.gain - live.loss;

  return (
    <div>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            {c.number}
            <CountStatusBadge status={c.status} />
          </span>
        }
        subtitle={`${c.warehouse} · ${date(c.date)}${c.notes ? ` · ${c.notes}` : ""}`}
        back={BACK}
        actions={
          <>
            {canCancel ? (
              <Button variant="danger" onClick={() => setCancelling(true)}>
                <X className="size-3.5" /> Cancel
              </Button>
            ) : null}
            {editable ? (
              <Button onClick={save} loading={saving} disabled={!changed.length}>
                <Save className="size-3.5" /> Save counts{changed.length ? ` (${changed.length})` : ""}
              </Button>
            ) : null}
            {c.status === "counted" || c.status === "open" ? (
              <Button variant="primary" onClick={post} loading={posting} disabled={!canPost} title={c.status === "open" ? "Count every line first" : changed.length ? "Save the counts first" : undefined}>
                <Check className="size-3.5" /> Post differences
              </Button>
            ) : null}
          </>
        }
      />

      <div className="grid gap-6 px-5 py-6 md:px-8 xl:grid-cols-[1fr_300px]">
        <div className="min-w-0 space-y-6">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Counted" value={`${live.counted} of ${c.lines.length}`} hint={live.counted < c.lines.length ? `${c.lines.length - live.counted} to go` : "All lines counted"} />
            <Stat label="Differences" value={live.diffs} tone={live.diffs ? "warn" : undefined} hint="Lines where the shelf differs from the book" />
            <Stat label="Gain" value={money(live.gain)} hint="Found more than the book" />
            <Stat label="Loss" value={money(live.loss)} tone={live.loss ? "danger" : undefined} hint={live.loss > 10000 && c.status !== "posted" ? "Over ₹10,000: a finance head approves" : "Short against the book"} />
          </div>

          {moved.length ? (
            <Note>
              {moved.length} item{moved.length === 1 ? " has" : "s have"} moved since the count opened. The book quantity stays frozen; recount{" "}
              {moved.length === 1 ? "it" : "them"} if the movement happened before you reached the shelf.
            </Note>
          ) : null}
          {c.status === "posted" && c.stock_entry ? (
            <Note tone="neutral">
              Posted as adjustment{" "}
              <Link href={`/stock/entries/${c.stock_entry.id}`} className="font-mono text-[12px] text-fg hover:underline">
                {c.stock_entry.number}
              </Link>
              . The net {money(net)} went to the Stock adjustment account.
            </Note>
          ) : null}

          <div className="flex flex-wrap items-center gap-2">
            <Tabs
              value={filter}
              onChange={setFilter}
              tabs={[
                { value: "all", label: "All", count: c.lines.length },
                { value: "todo", label: "To count", count: c.lines.length - live.counted },
                { value: "diff", label: "Differences", count: live.diffs },
              ]}
            />
            <div className="relative ml-auto w-full sm:w-56">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-subtle" />
              <input className="input pl-8" placeholder="Filter by SKU or batch" value={query} onChange={(e) => setQuery(e.target.value)} />
            </div>
          </div>

          <Card>
            <div className="overflow-x-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th className="w-8">#</th>
                    <th>Item</th>
                    <th className="num">Book</th>
                    <th className="num w-36">Counted</th>
                    <th className="num">Difference</th>
                    <th className="num">Value</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((l) => (
                    <CountRow key={l.id} line={l} value={draft[l.id] ?? ""} editable={editable} posted={c.status === "posted"} onChange={(v) => setDraft((d) => ({ ...d, [l.id]: cleanQty(v) }))} />
                  ))}
                </tbody>
                <tfoot>
                  <tr>
                    <td colSpan={5} className="border-t border-line-strong px-3 py-2.5 font-medium">
                      Net {c.status === "posted" ? "posted" : "estimate"}
                    </td>
                    <td className={`num border-t border-line-strong px-3 py-2.5 font-medium ${net < 0 ? "text-danger" : ""}`}>{money(net)}</td>
                  </tr>
                </tfoot>
              </table>
              {!rows.length ? <div className="px-8 py-10 text-center text-[13px] text-fg-muted">Nothing matches these filters.</div> : null}
            </div>
          </Card>

          {c.stock_entry ? <InventoryJournalsCard kind="count" id={c.id} version={c.status} /> : null}
        </div>

        <aside className="min-w-0 space-y-6">
          <Card>
            <div className="space-y-2 p-4 text-[13px]">
              <Fact label="Opened by" value={actorName(c.created_by)} />
              {c.counted_by ? <Fact label="Counted by" value={actorName(c.counted_by)} /> : null}
              {c.posted_by ? <Fact label="Posted by" value={actorName(c.posted_by)} /> : null}
              <p className="pt-2 text-fg-muted">Book quantities were frozen when the count opened. Values use each item&apos;s average cost at that moment.</p>
            </div>
          </Card>
          <Section title="Activity" className="mt-0">
            <ActivityTimeline events={[...(c.activity ?? [])].sort((a, b) => b.seq - a.seq)} />
          </Section>
        </aside>
      </div>

      <CancelStockCountSheet open={cancelling} onClose={() => setCancelling(false)} count={c} onDone={count.reload} />
    </div>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex justify-between gap-3">
      <span className="text-fg-muted">{label}</span>
      <span>{value}</span>
    </div>
  );
}

function CountRow({ line: l, value, editable, posted, onChange }: { line: StockCountLine; value: string; editable: boolean; posted: boolean; onChange: (v: string) => void }) {
  const has = value !== "";
  const diff = has ? Math.round((toNumber(value) - toNumber(l.book_qty)) * 1000) / 1000 : null;
  const val = posted ? toNumber(l.value) : diff !== null ? diff * toNumber(l.rate) : null;
  return (
    <tr>
      <td className="text-fg-subtle tabular-nums">{l.line_no}</td>
      <td className="max-w-[320px]">
        <ItemLink sku={l.sku} name={l.name} />
        <div className="flex items-center gap-2 text-[12px] text-fg-subtle">
          {l.batch ? <span>batch {l.batch}</span> : null}
          {l.moved_since ? (
            <span className="inline-flex items-center gap-1 text-warn" title={`Now ${qty(l.current_qty)} ${l.uom} on hand`}>
              <AlertTriangle className="size-3" /> moved since
            </span>
          ) : null}
        </div>
      </td>
      <td className="num text-fg-muted">
        {qty(l.book_qty)} <span className="text-[12px] text-fg-subtle">{l.uom}</span>
      </td>
      <td className="num">
        {editable ? (
          <input className="input num h-8 text-right" inputMode="decimal" value={value} placeholder="—" onChange={(e) => onChange(e.target.value)} aria-label={`Counted ${l.sku}`} />
        ) : has ? (
          qty(value)
        ) : (
          <span className="text-fg-subtle">—</span>
        )}
      </td>
      <td className={`num ${diff ? (diff > 0 ? "text-ok" : "text-danger") : "text-fg-subtle"}`}>{diff === null ? "—" : diff === 0 ? "0" : `${diff > 0 ? "+" : ""}${qty(diff)}`}</td>
      <td className={`num ${val && val < 0 ? "text-danger" : ""}`}>{val ? money(val) : <span className="text-fg-subtle">—</span>}</td>
    </tr>
  );
}
