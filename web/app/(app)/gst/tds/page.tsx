"use client";

import { Percent } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { AccountLink, Amt } from "@/components/books";
import { GstTabs } from "@/components/gst";
import { Card, EmptyState, ErrorState, LoadingRows, PageHeader, Skeleton, Stat } from "@/components/ui";
import { getTds } from "@/lib/api";
import { date, money, moneyShort, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { TdsReport } from "@/lib/types";

const QUARTER_HINT: Record<string, string> = { Q1: "First quarter", Q2: "Second quarter", Q3: "Third quarter", Q4: "Fourth quarter" };

/** 2026-27 and the four years before it, newest first. */
function fyOptions(current: string): string[] {
  const first = Number(current.slice(0, 4));
  if (!current || !Number.isFinite(first)) return current ? [current] : [];
  return Array.from({ length: 5 }, (_, i) => first - i).map((y) => `${y}-${String((y + 1) % 100).padStart(2, "0")}`);
}

export default function TdsPage() {
  const [fy, setFy] = useState<string | undefined>(undefined);
  const report = useApi(() => getTds(fy), [fy]);
  const d = report.data;
  // The year the server calls current anchors the list, so a company's own fiscal start is respected.
  const [current, setCurrent] = useState<string | null>(null);
  useEffect(() => {
    if (d && !current) setCurrent(d.fy);
  }, [d, current]);
  const options = useMemo(() => fyOptions(current ?? d?.fy ?? ""), [current, d?.fy]);

  return (
    <div>
      <PageHeader title="GST" subtitle="TDS customers deducted from what they paid, to claim against Form 26AS when filing income tax.">
        <GstTabs className="mt-4 -mb-1" />
      </PageHeader>

      <div className="space-y-6 px-5 py-6 md:px-8">
        <div className="flex flex-wrap items-center gap-2 text-[13px] text-fg-muted">
          <span>Financial year</span>
          <div className="w-[140px]">
            <select className="input" aria-label="Financial year" value={fy ?? d?.fy ?? ""} onChange={(e) => setFy(e.target.value)} disabled={!d && !fy}>
              {options.map((o) => (
                <option key={o} value={o}>
                  FY {o}
                </option>
              ))}
            </select>
          </div>
        </div>

        {report.error ? (
          <Card>
            <ErrorState error={report.error} onRetry={report.reload} />
          </Card>
        ) : !d ? (
          <>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              {Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-[108px] rounded-xl" />
              ))}
            </div>
            <Card>
              <LoadingRows rows={6} />
            </Card>
          </>
        ) : (
          <Body d={d} />
        )}
      </div>
    </div>
  );
}

function Body({ d }: { d: TdsReport }) {
  const total = toNumber(d.total);
  const ledger = d.ledger.debits_in_year === null ? null : toNumber(d.ledger.debits_in_year);
  const gap = ledger === null ? 0 : ledger - total;

  return (
    <>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="TDS deducted" value={moneyShort(total)} hint={`On ${d.receipts.length} receipt${d.receipts.length === 1 ? "" : "s"} in FY ${d.fy}`} />
        <Stat
          label="In the books"
          value={ledger === null ? "—" : moneyShort(ledger)}
          hint={
            d.ledger.account ? (
              <>
                Movement on <AccountLink code={d.ledger.account} className="text-fg-subtle" />
                {Math.abs(gap) >= 0.005 ? <span className="text-warn">, differs by {money(Math.abs(gap))}</span> : null}
              </>
            ) : (
              "No TDS receivable account is set up"
            )
          }
        />
        <Stat label="Customers" value={d.by_customer.length} hint="Who deducted TDS this year" />
        <Stat label="Receipts with TDS" value={d.receipts.length} />
      </div>

      {!d.receipts.length ? (
        <Card>
          <EmptyState
            icon={<Percent className="size-4" />}
            title={`No TDS in FY ${d.fy}`}
            hint="When a customer pays less because they deducted TDS, record the payment with the TDS amount and section. It shows here and in the TDS receivable account."
          />
        </Card>
      ) : (
        <>
          <div className="grid gap-6 xl:grid-cols-[1fr_1.6fr]">
            <Card title="By quarter">
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Quarter</th>
                      <th className="num">TDS</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(d.by_quarter).map(([q, v]) => (
                      <tr key={q}>
                        <td>
                          <span className="font-medium">{q}</span>
                          <span className="ml-2 text-[12px] text-fg-subtle">{QUARTER_HINT[q] ?? ""}</span>
                        </td>
                        <td className="num">
                          <Amt value={v} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                  <tfoot>
                    <tr>
                      <td className="border-t border-line-strong px-3 py-2.5 font-medium">Total</td>
                      <td className="num border-t border-line-strong px-3 py-2.5 font-medium">{money(total)}</td>
                    </tr>
                  </tfoot>
                </table>
              </div>
            </Card>

            <Card title="By customer">
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Customer</th>
                      <th>PAN</th>
                      <th className="num">Receipts</th>
                      <th className="num">TDS</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.by_customer.map((c) => (
                      <tr key={c.customer}>
                        <td className="max-w-[280px] truncate">{c.customer}</td>
                        <td className="font-mono text-[12px] text-fg-muted">{c.pan ?? "—"}</td>
                        <td className="num text-fg-muted">{c.receipts}</td>
                        <td className="num">{money(c.tds)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </div>

          <Card title="Receipts">
            <div className="overflow-x-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th>Receipt</th>
                    <th>Date</th>
                    <th>Quarter</th>
                    <th>Customer</th>
                    <th>Section</th>
                    <th className="num">Received</th>
                    <th className="num">TDS</th>
                  </tr>
                </thead>
                <tbody>
                  {d.receipts.map((r) => (
                    <tr key={r.payment_id}>
                      <td className="font-medium whitespace-nowrap">{r.number}</td>
                      <td className="whitespace-nowrap text-fg-muted">{date(r.date)}</td>
                      <td className="text-fg-muted">{r.quarter}</td>
                      <td className="max-w-[280px] truncate">{r.customer}</td>
                      <td className="font-mono text-[12px]">{r.section ?? "—"}</td>
                      <td className="num">{money(r.received)}</td>
                      <td className="num">{money(r.tds)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}
    </>
  );
}
