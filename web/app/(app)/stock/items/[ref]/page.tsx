"use client";

import Link from "next/link";
import { useParams, usePathname, useRouter, useSearchParams } from "next/navigation";
import { Settings2 } from "lucide-react";
import { Suspense, useMemo, useState } from "react";
import { ItemStockSettingsSheet } from "@/components/quality-actions";
import { Amt, DateRange } from "@/components/books";
import { BatchStateBadge, HeldNote, InspectionStatusBadge, inventoryOff, InventoryOff, Qty, QtyCell, StockError, stockSourceHref, stockSourceLabel, WarehouseSelect } from "@/components/stock";
import { Badge, Button, Card, KV, LoadingRows, PageHeader, Skeleton, Stat } from "@/components/ui";
import { getItemLedger, listWarehouses } from "@/lib/api";
import { date, isoDay, money, qty, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";

const DAY = /^\d{4}-\d{2}-\d{2}$/;

export default function ItemLedgerPage() {
  return (
    <Suspense fallback={<LoadingRows rows={12} />}>
      <ItemLedgerView />
    </Suspense>
  );
}

function ItemLedgerView() {
  const { ref: raw } = useParams<{ ref: string }>();
  const ref = decodeURIComponent(raw);
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const today = isoDay();
  const start = DAY.test(params.get("start") ?? "") ? (params.get("start") as string) : "";
  const end = DAY.test(params.get("end") ?? "") ? (params.get("end") as string) : "";
  const warehouse = params.get("warehouse") ?? "";
  const valid = !start || !end || start <= end;

  const ledger = useApi(valid ? () => getItemLedger(ref, { warehouse: warehouse || undefined, start: start || undefined, end: end || undefined }) : null, [ref, warehouse, start, end]);
  const warehouses = useApi(listWarehouses, []);
  const d = ledger.data;
  const { can } = useSession();
  const [editing, setEditing] = useState(false);

  const setParams = (next: { warehouse?: string; start?: string; end?: string }) => {
    const p = new URLSearchParams();
    const w = next.warehouse ?? warehouse;
    const s = next.start ?? start;
    const e = next.end ?? end;
    if (w) p.set("warehouse", w);
    if (s) p.set("start", s);
    if (e) p.set("end", e);
    const q = p.toString();
    router.replace(q ? `${pathname}?${q}` : pathname, { scroll: false });
  };

  const moves = useMemo(() => {
    let inQ = 0;
    let outQ = 0;
    for (const l of d?.lines ?? []) {
      const n = toNumber(l.qty);
      if (n > 0) inQ += n;
      else outQ -= n;
    }
    return { inQ, outQ };
  }, [d]);

  if (inventoryOff(ledger.error)) {
    return (
      <div>
        <PageHeader title={<span className="font-mono">{ref}</span>} back={{ href: "/stock", label: "Stock" }} />
        <InventoryOff />
      </div>
    );
  }

  const it = d?.item;
  const uom = it?.uom ?? "";
  const ranged = !!(start || end);

  return (
    <div>
      <PageHeader
        title={
          it ? (
            <span className="flex items-center gap-2">
              <span className="font-mono text-fg-subtle">{it.sku}</span>
              {it.name}
              {!it.is_stock_item ? <Badge>not stocked</Badge> : null}
            </span>
          ) : (
            <span className="font-mono">{ref}</span>
          )
        }
        subtitle={it ? `Stock ledger${warehouse ? ` in ${warehouse}` : ", all warehouses"}${ranged ? ` · ${start ? date(start) : "the start"} to ${end ? date(end) : "today"}` : ""}` : " "}
        back={{ href: "/stock", label: "Stock" }}
      >
        <div className="mt-4 -mb-1 flex flex-wrap items-center gap-2">
          <div className="w-[180px]">
            <WarehouseSelect warehouses={warehouses.data ?? []} value={warehouse} onChange={(w) => setParams({ warehouse: w })} placeholder="All warehouses" label="Warehouse" />
          </div>
          <div className="ml-auto flex items-center gap-2">
            <DateRange start={start} end={end} max={today} onChange={(s, e) => setParams({ start: s, end: e })} />
            {ranged ? (
              <button className="text-[13px] text-fg-muted hover:text-fg hover:underline" onClick={() => setParams({ start: "", end: "" })}>
                All dates
              </button>
            ) : null}
          </div>
        </div>
      </PageHeader>

      <div className="space-y-6 px-5 py-6 md:px-8">
        {!valid ? (
          <Card>
            <div className="px-4 py-10 text-center text-[13px] text-fg-muted">The start date is after the end date.</div>
          </Card>
        ) : ledger.error ? (
          <Card>
            <StockError error={ledger.error} onRetry={ledger.reload} />
          </Card>
        ) : !d || !it ? (
          <>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              {Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-[108px] rounded-xl" />
              ))}
            </div>
            <Card>
              <LoadingRows rows={8} />
            </Card>
          </>
        ) : (
          <>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Stat label="Opening" value={<Qty value={d.opening.qty} uom={uom} />} hint={start ? `${money(d.opening.value)} on ${date(start)}` : "Before the first movement"} />
              <Stat label="Received" value={qty(moves.inQ)} hint={uom} />
              <Stat label="Issued" value={qty(moves.outQ)} hint={uom} />
              <Stat label="Closing" value={<Qty value={d.closing.qty} uom={uom} signed />} hint={`${money(d.closing.value)}${end ? ` on ${date(end)}` : ""}`} />
            </div>

            <div className="grid gap-6 xl:grid-cols-[1fr_360px]">
              <Card
                title="Item"
                actions={
                  can("inv.set_item_stock") ? (
                    <Button size="sm" variant="ghost" onClick={() => setEditing(true)}>
                      <Settings2 className="size-3.5" /> Stock settings
                    </Button>
                  ) : null
                }
              >
                <div className="p-4">
                  <KV
                    rows={[
                      ["SKU", <span key="sku" className="font-mono">{it.sku}</span>],
                      ["Unit", it.uom],
                      ["Sale rate", <span key="rate" className="num">{money(it.sale_rate)}</span>],
                      ["Reorder level", it.reorder_level !== null ? `${qty(it.reorder_level)} ${uom}` : "Not set"],
                      ["Reorder quantity", it.reorder_qty !== null ? `${qty(it.reorder_qty)} ${uom}` : "Not set"],
                      ["Lead time", it.lead_time_days !== null ? `${it.lead_time_days} day${it.lead_time_days === 1 ? "" : "s"}` : "Not set"],
                      ["Batches", it.has_batch ? (it.shelf_life_days ? `Tracked, shelf life ${it.shelf_life_days} days` : "Tracked") : "Not tracked"],
                      ["Quality", it.inspect_on_receipt ? "Inspected on receipt" : "Not inspected"],
                    ]}
                  />
                </div>
              </Card>

              <Card title="By warehouse" actions={<span className="text-[12px] text-fg-subtle">Now</span>}>
                {d.bins.length ? (
                  <div className="overflow-x-auto">
                    <table className="table">
                      <thead>
                        <tr>
                          <th>Warehouse</th>
                          <th className="num">On hand</th>
                          <th className="num">Value</th>
                          <th className="num">Avg cost</th>
                        </tr>
                      </thead>
                      <tbody>
                        {d.bins.map((b) => (
                          <tr key={b.warehouse}>
                            <td className="font-mono text-[12px]">{b.warehouse}</td>
                            <td className="num">
                              <Qty value={b.qty} signed />
                              <HeldNote quality={b.quality_qty} blocked={b.blocked_qty} />
                            </td>
                            <td className="num">{money(b.value)}</td>
                            <td className="num text-fg-muted">{b.avg_cost !== null ? money(b.avg_cost) : "—"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <div className="px-4 py-8 text-center text-[13px] text-fg-muted">No stock held in any warehouse.</div>
                )}
              </Card>
            </div>

            {d.inspections?.length ? (
              <Card title="Quality inspections" actions={<span className="text-[12px] text-fg-subtle">Latest 20</span>}>
                <div className="overflow-x-auto">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>Lot</th>
                        <th>Supplier</th>
                        <th className="num">Quantity</th>
                        <th className="num">Rejected</th>
                        <th>Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {d.inspections.map((lot) => (
                        <tr key={lot.id} className="row-link" onClick={() => router.push(`/stock/inspections/${lot.id}`)}>
                          <td className="whitespace-nowrap">
                            <span className="font-mono text-[12px]">{lot.number}</span> <span className="text-[12px] text-fg-subtle">{date(lot.date)}</span>
                          </td>
                          <td className="text-fg-muted">{lot.supplier || "—"}</td>
                          <td className="num">{qty(lot.qty)}</td>
                          <td className="num">{toNumber(lot.rejected_qty) ? <span className="text-danger">{qty(lot.rejected_qty)}</span> : <span className="text-fg-subtle">—</span>}</td>
                          <td>
                            <InspectionStatusBadge status={lot.status} rejectedLeft={lot.rejected_left} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Card>
            ) : null}

            {it.has_batch && d.batches.length ? (
              <Card title="Batches" actions={<span className="text-[12px] text-fg-subtle">Soonest expiry first</span>}>
                <div className="overflow-x-auto">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>Batch</th>
                        <th>Warehouse</th>
                        <th className="num">Qty</th>
                        <th>Made</th>
                        <th>Expires</th>
                        <th className="num">Days left</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {d.batches.map((b) => (
                        <tr key={`${b.batch_id}-${b.warehouse}`}>
                          <td className="font-mono text-[12px]">{b.batch}</td>
                          <td className="font-mono text-[12px] text-fg-muted">{b.warehouse ?? "—"}</td>
                          <td className="num">{qty(b.qty)}</td>
                          <td className="whitespace-nowrap text-fg-muted">{date(b.mfg_date)}</td>
                          <td className="whitespace-nowrap">{date(b.expiry_date)}</td>
                          <td className="num text-fg-muted">{b.days_left ?? "—"}</td>
                          <td>
                            <BatchStateBadge state={b.state} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Card>
            ) : null}

            <Card title="Ledger" actions={<span className="text-[12px] text-fg-subtle">{d.lines.length} movement{d.lines.length === 1 ? "" : "s"}</span>}>
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Date</th>
                      <th>Source</th>
                      <th>Warehouse</th>
                      {it.has_batch ? <th>Batch</th> : null}
                      <th className="num">In</th>
                      <th className="num">Out</th>
                      <th className="num">Rate</th>
                      <th className="num">Value</th>
                      <th className="num">Balance</th>
                      <th className="num">Balance value</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      <td className="whitespace-nowrap text-fg-muted">{start ? date(start) : "—"}</td>
                      <td colSpan={it.has_batch ? 7 : 6} className="text-fg-muted">
                        Opening balance
                      </td>
                      <td className="num font-medium">{qty(d.opening.qty)}</td>
                      <td className="num font-medium">{money(d.opening.value)}</td>
                    </tr>
                    {d.lines.map((l) => {
                      const n = toNumber(l.qty);
                      const href = stockSourceHref(l.source);
                      return (
                        <tr key={l.id}>
                          <td className="whitespace-nowrap text-fg-muted">{date(l.date)}</td>
                          <td className="whitespace-nowrap">
                            <span className="inline-flex items-center gap-2">
                              {href ? (
                                <Link href={href} className="font-medium hover:underline">
                                  {l.source.number ?? stockSourceLabel(l.source)}
                                </Link>
                              ) : (
                                <span className="font-medium">{l.source.number ?? "—"}</span>
                              )}
                              <span className="text-[12px] text-fg-subtle">{stockSourceLabel(l.source)}</span>
                              {l.reversal ? <Badge>reversal</Badge> : null}
                            </span>
                          </td>
                          <td className="font-mono text-[12px] text-fg-muted">{l.warehouse}</td>
                          {it.has_batch ? <td className="font-mono text-[12px] text-fg-muted">{l.batch ?? "—"}</td> : null}
                          <td className="num">
                            <QtyCell value={n > 0 ? n : 0} />
                          </td>
                          <td className="num">
                            <QtyCell value={n < 0 ? -n : 0} />
                          </td>
                          <td className="num text-fg-muted">{money(l.rate)}</td>
                          <td className="num">
                            <Amt value={l.value} signed />
                          </td>
                          <td className="num">
                            <Qty value={l.balance_qty} signed />
                          </td>
                          <td className="num">{money(l.balance_value)}</td>
                        </tr>
                      );
                    })}
                    {!d.lines.length ? (
                      <tr>
                        <td colSpan={it.has_batch ? 10 : 9} className="py-8 text-center text-[13px] text-fg-muted">
                          {ranged ? "No movements in these dates." : "No stock has moved for this item yet."}
                        </td>
                      </tr>
                    ) : null}
                  </tbody>
                  <tfoot>
                    <tr>
                      <td className="border-t border-line-strong px-3 py-2.5 whitespace-nowrap text-fg-muted">{end ? date(end) : "—"}</td>
                      <td colSpan={it.has_batch ? 3 : 2} className="border-t border-line-strong px-3 py-2.5 font-medium">
                        Closing balance
                      </td>
                      <td className="num border-t border-line-strong px-3 py-2.5">{qty(moves.inQ)}</td>
                      <td className="num border-t border-line-strong px-3 py-2.5">{qty(moves.outQ)}</td>
                      <td colSpan={2} className="border-t border-line-strong" />
                      <td className="num border-t border-line-strong px-3 py-2.5 font-medium">{qty(d.closing.qty)}</td>
                      <td className="num border-t border-line-strong px-3 py-2.5 font-medium">{money(d.closing.value)}</td>
                    </tr>
                  </tfoot>
                </table>
              </div>
            </Card>
          </>
        )}
      </div>
      {it ? <ItemStockSettingsSheet open={editing} onClose={() => setEditing(false)} item={it} onDone={ledger.reload} /> : null}
    </div>
  );
}
