"use client";

import { useState } from "react";
import { DateRange, ReportActions } from "@/components/books";
import { inventoryOff, InventoryOff, ItemLink, StockError, StockTabs, VALUATION_LABEL, WarehouseSelect } from "@/components/stock";
import { Card, LoadingRows, PageHeader, Tabs } from "@/components/ui";
import { getStockAgeing, getStockStatement, listWarehouses } from "@/lib/api";
import { downloadCsv } from "@/lib/csv";
import { date, isoDay, money, qty, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { StockAgeing, StockStatement } from "@/lib/types";

type Report = "statement" | "ageing";

export default function StockReportsPage() {
  const today = isoDay();
  const [report, setReport] = useState<Report>("statement");
  const [warehouse, setWarehouse] = useState("");
  const [start, setStart] = useState(`${today.slice(0, 8)}01`);
  const [end, setEnd] = useState(today);
  const warehouses = useApi(listWarehouses, []);
  const statement = useApi(report === "statement" ? () => getStockStatement({ start, end, warehouse: warehouse || undefined }) : null, [report, start, end, warehouse]);
  const ageing = useApi(report === "ageing" ? () => getStockAgeing(warehouse || undefined) : null, [report, warehouse]);
  const off = inventoryOff(statement.error) || inventoryOff(ageing.error) || inventoryOff(warehouses.error);

  return (
    <div>
      <PageHeader title="Stock" subtitle="Stock movement over a period, and how old the stock on hand is.">
        {off ? null : <StockTabs className="mt-4 -mb-1" />}
      </PageHeader>
      {off ? (
        <InventoryOff />
      ) : (
        <div className="space-y-6 px-5 py-6 md:px-8">
          <div className="flex flex-wrap items-center gap-3">
            <Tabs
              value={report}
              onChange={setReport}
              tabs={[
                { value: "statement", label: "Stock statement" },
                { value: "ageing", label: "Stock ageing" },
              ]}
            />
            <div className="ml-auto w-[200px]">
              <WarehouseSelect warehouses={warehouses.data ?? []} value={warehouse} onChange={setWarehouse} placeholder="All warehouses" label="Warehouse" />
            </div>
          </div>
          {report === "statement" ? (
            <>
              <DateRange
                start={start}
                end={end}
                max={today}
                presets
                onChange={(s, e) => {
                  setStart(s);
                  setEnd(e);
                }}
              />
              {statement.error ? (
                <Card>
                  <StockError error={statement.error} onRetry={statement.reload} />
                </Card>
              ) : !statement.data ? (
                <Card>
                  <LoadingRows rows={8} />
                </Card>
              ) : (
                <StatementTable s={statement.data} />
              )}
            </>
          ) : ageing.error ? (
            <Card>
              <StockError error={ageing.error} onRetry={ageing.reload} />
            </Card>
          ) : !ageing.data ? (
            <Card>
              <LoadingRows rows={8} />
            </Card>
          ) : (
            <AgeingTable a={ageing.data} />
          )}
        </div>
      )}
    </div>
  );
}

function StatementTable({ s }: { s: StockStatement }) {
  const csv = () =>
    downloadCsv(`stock-statement-${s.start}-${s.end}.csv`, [
      ["SKU", "Item", "Unit", "Opening qty", "Opening value", "In qty", "In value", "Out qty", "Out value", "Closing qty", "Closing value"],
      ...s.items.map((r) => [r.sku, r.name, r.uom, r.opening_qty, r.opening_value, r.in_qty, r.in_value, r.out_qty, r.out_value, r.closing_qty, r.closing_value]),
      ["", "Total", "", "", s.totals.opening_value, "", s.totals.in_value, "", s.totals.out_value, "", s.totals.closing_value],
    ]);
  return (
    <Card title={`${date(s.start)} to ${date(s.end)}${s.warehouse ? ` · ${s.warehouse}` : ""}`} actions={<ReportActions onCsv={csv} />}>
      {!s.items.length ? (
        <div className="px-8 py-10 text-center text-[13px] text-fg-muted">No stock moved and nothing was held in this period.</div>
      ) : (
        <div className="overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th rowSpan={2}>Item</th>
                <th colSpan={2} className="num border-l border-line">
                  Opening
                </th>
                <th colSpan={2} className="num border-l border-line">
                  In
                </th>
                <th colSpan={2} className="num border-l border-line">
                  Out
                </th>
                <th colSpan={2} className="num border-l border-line">
                  Closing
                </th>
              </tr>
              <tr>
                {["Opening", "In", "Out", "Closing"].map((k) => (
                  <Pair key={k} />
                ))}
              </tr>
            </thead>
            <tbody>
              {s.items.map((r) => (
                <tr key={r.item_id}>
                  <td className="max-w-[260px]">
                    <ItemLink sku={r.sku} name={r.name} />
                  </td>
                  <Cells q={r.opening_qty} v={r.opening_value} />
                  <Cells q={r.in_qty} v={r.in_value} tone="text-ok" />
                  <Cells q={r.out_qty} v={r.out_value} tone="text-danger" />
                  <Cells q={r.closing_qty} v={r.closing_value} strong />
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr className="font-medium">
                <td className="border-t border-line-strong px-3 py-2.5">Total</td>
                {[s.totals.opening_value, s.totals.in_value, s.totals.out_value, s.totals.closing_value].map((v, i) => (
                  <td key={i} colSpan={2} className="num border-t border-l border-line-strong border-l-line px-3 py-2.5">
                    {money(v)}
                  </td>
                ))}
              </tr>
            </tfoot>
          </table>
        </div>
      )}
    </Card>
  );
}

function Pair() {
  return (
    <>
      <th className="num border-l border-line text-[12px] font-normal">Qty</th>
      <th className="num text-[12px] font-normal">Value</th>
    </>
  );
}

function Cells({ q, v, tone, strong }: { q: unknown; v: unknown; tone?: string; strong?: boolean }) {
  const zero = !toNumber(q) && !toNumber(v);
  return (
    <>
      <td className={`num border-l border-line ${zero ? "text-fg-subtle" : ""}`}>{zero ? "—" : qty(q)}</td>
      <td className={`num ${zero ? "text-fg-subtle" : (tone ?? "")} ${strong ? "font-medium" : ""}`}>{zero ? "—" : money(v)}</td>
    </>
  );
}

function AgeingTable({ a }: { a: StockAgeing }) {
  const total = toNumber(a.total_value) || 1;
  const csv = () =>
    downloadCsv(`stock-ageing-${a.as_of}.csv`, [
      ["SKU", "Item", "Unit", "Qty", "Value", "Oldest (days)", ...a.buckets.map((b) => `${b} days value`)],
      ...a.items.map((r) => [r.sku, r.name, r.uom, r.qty, r.value, r.oldest_days, ...a.buckets.map((b) => r.buckets[b]?.value ?? 0)]),
      ["", "Total", "", "", a.total_value, "", ...a.buckets.map((b) => a.totals[b] ?? 0)],
    ]);
  return (
    <div className="space-y-4">
      <Card>
        <div className="space-y-3 p-4">
          <div className="flex items-baseline justify-between text-[13px]">
            <span className="text-fg-muted">
              {money(a.total_value)} on hand as of {date(a.as_of)} · {VALUATION_LABEL[a.valuation] ?? a.valuation}
            </span>
          </div>
          <div className="flex h-2.5 overflow-hidden rounded-full bg-bg-subtle">
            {a.buckets.map((b, i) => (
              <div key={b} style={{ width: `${(toNumber(a.totals[b]) / total) * 100}%`, opacity: 1 - i * 0.17 }} className="bg-accent" title={`${b} days: ${money(a.totals[b])}`} />
            ))}
          </div>
          <div className="grid grid-cols-5 gap-2 text-[12px]">
            {a.buckets.map((b) => (
              <div key={b}>
                <div className="text-fg-subtle">{b} days</div>
                <div className="num text-[13px]">{money(a.totals[b])}</div>
              </div>
            ))}
          </div>
        </div>
      </Card>
      <Card title="By item, oldest first" actions={<ReportActions onCsv={csv} />}>
        {!a.items.length ? (
          <div className="px-8 py-10 text-center text-[13px] text-fg-muted">No stock on hand.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="table">
              <thead>
                <tr>
                  <th>Item</th>
                  <th className="num">On hand</th>
                  <th className="num">Value</th>
                  {a.buckets.map((b) => (
                    <th key={b} className="num">
                      {b}
                    </th>
                  ))}
                  <th className="num">Oldest</th>
                </tr>
              </thead>
              <tbody>
                {a.items.map((r) => (
                  <tr key={r.item_id}>
                    <td className="max-w-[260px]">
                      <ItemLink sku={r.sku} name={r.name} />
                    </td>
                    <td className="num">
                      {qty(r.qty)} <span className="text-[12px] text-fg-subtle">{r.uom}</span>
                    </td>
                    <td className="num">{money(r.value)}</td>
                    {a.buckets.map((b) => {
                      const v = toNumber(r.buckets[b]?.value);
                      return (
                        <td key={b} className={`num ${v ? "" : "text-fg-subtle"}`} title={v ? `${qty(r.buckets[b].qty)} ${r.uom}` : undefined}>
                          {v ? money(v) : "—"}
                        </td>
                      );
                    })}
                    <td className={`num ${r.oldest_days > 180 ? "text-danger" : r.oldest_days > 90 ? "text-warn" : "text-fg-muted"}`}>{r.oldest_days} d</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
