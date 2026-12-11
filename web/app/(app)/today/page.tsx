"use client";

import clsx from "clsx";
import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Card, ErrorState, PageHeader, Skeleton, Stat } from "@/components/ui";
import { getAgeing, getSalesReport, getToday } from "@/lib/api";
import { date, humanize, money, moneyShort, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { AgeingBucket, AgeingReport } from "@/lib/types";

const BUCKET_TONE: Record<AgeingBucket, string> = {
  current: "bg-fg-subtle/40",
  "1-30": "bg-warn/50",
  "31-60": "bg-warn",
  "61-90": "bg-danger/70",
  "90+": "bg-danger",
};

export default function TodayPage() {
  const router = useRouter();
  const today = useApi(getToday, []);
  const sales = useApi(() => getSalesReport(), []);
  const ageing = useApi(getAgeing, []);

  const t = today.data;
  const s = sales.data ?? t?.month;

  return (
    <div>
      <PageHeader title="Today" subtitle={t ? date(t.date) : " "} />
      <div className="space-y-6 px-5 py-6 md:px-8">
        {today.error ? (
          <Card>
            <ErrorState error={today.error} onRetry={today.reload} />
          </Card>
        ) : (
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {!t ? (
              Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-[92px] rounded-lg" />)
            ) : (
              <>
                <Link href="/" className="block rounded-lg hover:ring-1 hover:ring-line-strong">
                  <Stat label="Waiting in the inbox" value={t.inbox_open} hint={agentsLine(t.agents_today)} tone={t.inbox_open ? "accent" : undefined} />
                </Link>
                <Stat label="Overdue receivables" value={moneyShort(t.overdue.amount)} hint={`${t.overdue.invoices} invoice${t.overdue.invoices === 1 ? "" : "s"} past due`} tone={toNumber(t.overdue.amount) > 0 ? "danger" : undefined} />
                <Stat label="Sales this month" value={moneyShort(s?.gross)} hint={s ? `${s.invoices} invoice${s.invoices === 1 ? "" : "s"} · ${money(s.gst)} GST` : undefined} />
                <Stat label="Collected this month" value={moneyShort(s?.collected)} hint={s ? `${date(s.start)} to ${date(s.end)}` : undefined} tone={toNumber(s?.collected) > 0 ? "ok" : undefined} />
              </>
            )}
          </div>
        )}

        <div className="grid gap-6 lg:grid-cols-[1.3fr_1fr]">
          <Card title="Receivables ageing" actions={ageing.data ? <span className="text-[12px] text-fg-subtle">as of {date(ageing.data.as_of)}</span> : null}>
            {ageing.error ? (
              <ErrorState error={ageing.error} onRetry={ageing.reload} compact />
            ) : !ageing.data ? (
              <div className="space-y-2 p-4">
                <Skeleton className="h-3 w-full" />
                {Array.from({ length: 5 }).map((_, i) => (
                  <Skeleton key={i} className="h-7 w-full" />
                ))}
              </div>
            ) : (
              <AgeingView report={ageing.data} onOpen={(id) => router.push(`/sales/customers/${id}`)} />
            )}
          </Card>

          <Card title="Oldest overdue invoices" actions={<Link href="/sales?tab=invoices" className="text-[12px] text-fg-muted hover:text-fg">All invoices</Link>}>
            {!t ? (
              <div className="space-y-2 p-4">
                {Array.from({ length: 5 }).map((_, i) => (
                  <Skeleton key={i} className="h-7 w-full" />
                ))}
              </div>
            ) : t.top_overdue.length === 0 ? (
              <div className="px-4 py-10 text-center text-[13px] text-fg-muted">Nothing is overdue.</div>
            ) : (
              <ul className="divide-y divide-line">
                {t.top_overdue.map((o) => (
                  <li key={o.id}>
                    <Link href={`/sales/invoices/${o.id}`} className="flex items-center gap-3 px-4 py-2.5 hover:bg-bg-hover">
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-[13px] font-medium">{o.customer_name}</div>
                        <div className="text-[12px] text-fg-subtle">{o.number}</div>
                      </div>
                      <span className={clsx("text-[12px] tabular-nums", o.overdue_days > 60 ? "text-danger" : "text-warn")}>{o.overdue_days}d late</span>
                      <span className="w-28 text-right text-[13px] tabular-nums">{money(o.outstanding)}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>

        {t ? (
          <div className="flex flex-wrap items-center gap-x-6 gap-y-2 rounded-lg border border-line px-4 py-3 text-[13px]">
            <span className="text-fg-subtle">Orders today</span>
            <span className="tabular-nums">
              {t.orders_today.count} · {money(t.orders_today.value)}
            </span>
            <span className="text-fg-subtle">Agents today</span>
            <span>{agentsLine(t.agents_today) || "No agent activity yet"}</span>
            <Link href="/agents" className="ml-auto inline-flex items-center gap-1 text-[12.5px] text-fg-muted hover:text-fg">
              Agents <ArrowRight className="size-3" />
            </Link>
          </div>
        ) : null}
      </div>
    </div>
  );
}

function agentsLine(a: Record<string, number> | undefined): string {
  if (!a) return "";
  return Object.entries(a)
    .filter(([, n]) => n > 0)
    .map(([k, n]) => `${n} ${k === "inbox" ? "sent to inbox" : humanize(k).toLowerCase()}`)
    .join(" · ");
}

function AgeingView({ report, onOpen }: { report: AgeingReport; onOpen: (customerId: string) => void }) {
  const total = toNumber(report.total) || 1;
  const rows = [...report.rows]
    .map((r) => ({ ...r, overdue: toNumber(r.total) - toNumber(r.current) }))
    .sort((a, b) => b.overdue - a.overdue);
  return (
    <div>
      <div className="px-4 pt-4">
        <div className="flex h-2.5 overflow-hidden rounded-full bg-bg-muted">
          {report.buckets.map((b) => (
            <div key={b} className={BUCKET_TONE[b]} style={{ width: `${(toNumber(report.totals[b]) / total) * 100}%` }} title={`${b}: ${money(report.totals[b])}`} />
          ))}
        </div>
        <div className="mt-2.5 flex flex-wrap gap-x-4 gap-y-1 text-[12px]">
          {report.buckets.map((b) => (
            <span key={b} className="inline-flex items-center gap-1.5 text-fg-muted">
              <span className={clsx("size-2 rounded-full", BUCKET_TONE[b])} />
              {b === "current" ? "Not due" : `${b} days`}
              <span className="text-fg tabular-nums">{moneyShort(report.totals[b])}</span>
            </span>
          ))}
        </div>
      </div>
      <div className="mt-3 overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th>Customer</th>
              <th className="num">Overdue</th>
              <th className="num">90+</th>
              <th className="num">Total</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.customer_id} className="row-link" onClick={() => onOpen(r.customer_id)}>
                <td className="font-medium">{r.customer_name}</td>
                <td className={clsx("num", r.overdue > 0 && "text-danger")}>{r.overdue > 0 ? money(r.overdue) : "—"}</td>
                <td className="num">{toNumber(r["90+"]) > 0 ? money(r["90+"]) : "—"}</td>
                <td className="num">{money(r.total)}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <td className="px-3 py-2 font-medium">Total</td>
              <td className="num px-3 py-2 font-medium text-danger">{money(total - toNumber(report.totals.current))}</td>
              <td className="num px-3 py-2">{money(report.totals["90+"])}</td>
              <td className="num px-3 py-2 font-medium">{money(report.total)}</td>
            </tr>
          </tfoot>
        </table>
      </div>
    </div>
  );
}
