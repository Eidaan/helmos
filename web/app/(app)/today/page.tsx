"use client";

import clsx from "clsx";
import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Legend, PairedBars, RankBars, SignedBars, TrendLine } from "@/components/charts";
import { Card, ErrorState, PageHeader, Skeleton, Stat, Tabs } from "@/components/ui";
import { getAgeing, getDashboard, getToday } from "@/lib/api";
import { date, humanize, lakhs, money, moneyShort, monthLong, monthShort, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { AgeingBucket, AgeingReport, Dashboard } from "@/lib/types";

const BUCKET_TONE: Record<AgeingBucket, string> = {
  current: "bg-fg-subtle/40",
  "1-30": "bg-warn/50",
  "31-60": "bg-warn",
  "61-90": "bg-danger/70",
  "90+": "bg-danger",
};

export default function TodayPage() {
  const router = useRouter();
  const [span, setSpan] = useState<"6" | "12">("6");
  const { can } = useSession();
  // Each part needs the same right as the report it comes from; the rest of the page still works.
  const seesBooks = can("read:reports.dashboard");
  const seesAgeing = can("read:reports.ageing");
  const today = useApi(getToday, []);
  const dash = useApi(() => (seesBooks ? getDashboard(Number(span)) : Promise.resolve(undefined)), [span, seesBooks]);
  const ageing = useApi(() => (seesAgeing ? getAgeing() : Promise.resolve(undefined)), [seesAgeing]);

  const t = today.data;
  const d = dash.data;

  return (
    <div>
      <PageHeader title="Today" subtitle={t ? date(t.date) : " "} />
      <div className="space-y-6 px-5 py-6 md:px-8">
        {!seesBooks ? null : dash.error ? (
          <Card>
            <ErrorState error={dash.error} onRetry={dash.reload} />
          </Card>
        ) : (
          <Headline d={d} overdue={t?.overdue ?? undefined} />
        )}

        {seesBooks ? (
          <>
            <Card
              title="Billed and collected"
              actions={
                <Tabs
                  value={span}
                  onChange={setSpan}
                  tabs={[
                    { value: "6", label: "6 months" },
                    { value: "12", label: "12 months" },
                  ]}
                />
              }
            >
              <div className="px-4 pb-4 pt-3">
                {!d ? (
                  <Skeleton className="h-[240px] w-full" />
                ) : (
                  <>
                    <div className="mb-3 flex flex-wrap items-baseline justify-between gap-3">
                      <Legend
                        items={[
                          { label: "Billed, with GST", tone: "muted" },
                          { label: "Collected", tone: "accent" },
                        ]}
                      />
                      <CollectionRate d={d} />
                    </div>
                    <PairedBars
                      names={["Billed", "Collected"]}
                      data={d.months.map((m) => ({ key: m.month, label: monthShort(m.month), long: monthLong(m.month), a: m.invoiced, b: m.collected }))}
                      onPick={(key) => router.push(`/books?tab=statements&month=${key}`)}
                    />
                  </>
                )}
              </div>
            </Card>

            <div className="grid gap-6 lg:grid-cols-3">
              <Card title="Cash at month end">
                <div className="px-4 pb-3 pt-3">{!d ? <Skeleton className="h-[140px] w-full" /> : <TrendLine name="Cash and bank" data={d.months.map((m) => ({ key: m.month, label: monthShort(m.month), long: `End of ${monthLong(m.month)}`, v: m.cash }))} />}</div>
              </Card>
              <Card title="Profit by month">
                <div className="px-4 pb-3 pt-3">{!d ? <Skeleton className="h-[140px] w-full" /> : <SignedBars name="Net profit" data={d.months.map((m) => ({ key: m.month, label: monthShort(m.month), long: monthLong(m.month), v: m.net_profit }))} />}</div>
              </Card>
              <Card title="Where the money went" actions={d ? <span className="text-[12px] text-fg-subtle">since {date(d.fy_start)}</span> : null}>
                <div className="px-4 py-4">
                  {!d ? (
                    <Skeleton className="h-[140px] w-full" />
                  ) : d.expense_mix.length ? (
                    <RankBars rows={d.expense_mix} />
                  ) : (
                    <div className="py-8 text-center text-[13px] text-fg-muted">No spending booked this year yet.</div>
                  )}
                </div>
              </Card>
            </div>

          </>
        ) : null}

        {t && !seesBooks && !seesAgeing && !t.top_overdue ? (
          <Card>
            <div className="px-4 py-10 text-center text-[13px] text-fg-muted">
              {t.inbox_open ? `${t.inbox_open} waiting in your Inbox.` : "Nothing is waiting for you."} Company figures are shown to people in accounts and management.
            </div>
          </Card>
        ) : null}

        <div className="grid gap-6 lg:grid-cols-[1.3fr_1fr]">
          {seesAgeing ? (
            <Card title="Who owes you, by age" actions={ageing.data ? <span className="text-[12px] text-fg-subtle">as of {date(ageing.data.as_of)}</span> : null}>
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
          ) : null}

          {t && !t.top_overdue ? null : (
            <Card title="Late invoices" actions={<Link href="/sales?tab=invoices" className="text-[12px] text-fg-muted hover:text-fg">All invoices</Link>}>
              {!t ? (
                <div className="space-y-2 p-4">
                  {Array.from({ length: 5 }).map((_, i) => (
                    <Skeleton key={i} className="h-7 w-full" />
                  ))}
                </div>
              ) : !t.top_overdue?.length ? (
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
                        <span className={clsx("font-mono text-[12px] tabular-nums", o.overdue_days > 60 ? "text-danger" : "text-warn")}>{o.overdue_days}d late</span>
                        <span className="w-28 text-right font-mono text-[13px] tabular-nums">{money(o.outstanding)}</span>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          )}
        </div>

        {t && (t.orders_today || t.agents_today) ? (
          <div className="flex flex-wrap items-center gap-x-6 gap-y-2 rounded-xl border border-line px-4 py-3 text-[13px]">
            {t.orders_today ? (
              <>
                <span className="text-fg-subtle">Orders today</span>
                <span className="tabular-nums">
                  {t.orders_today.count} · {money(t.orders_today.value)}
                </span>
              </>
            ) : null}
            {t.agents_today ? (
              <>
                <span className="text-fg-subtle">Agents today</span>
                <span>{agentsLine(t.agents_today) || "No agent activity yet"}</span>
              </>
            ) : null}
            <Link href="/agents" className="ml-auto inline-flex items-center gap-1 text-[13px] text-fg-muted hover:text-fg">
              Agents <ArrowRight className="size-3" />
            </Link>
          </div>
        ) : null}
      </div>
    </div>
  );
}

function Headline({ d, overdue }: { d: Dashboard | undefined; overdue?: { amount: string; invoices: number } }) {
  if (!d) {
    return (
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {Array.from({ length: 4 }).map((_, i) => (
          <Skeleton key={i} className="h-[108px] rounded-xl" />
        ))}
      </div>
    );
  }
  const months = d.months;
  const cur = months[months.length - 1];
  const prev = months[months.length - 2];
  const net = toNumber(cur?.net_profit);
  const cover = d.cover_months === null ? null : toNumber(d.cover_months);
  const late = toNumber(overdue?.amount);
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      <Link href="/books/accounts/1200" className="block rounded-xl transition-shadow duration-150 hover:ring-1 hover:ring-line-strong">
        <Stat
          label="Cash and bank"
          value={moneyShort(d.cash_now)}
          tone={cover !== null && cover < 2 ? "danger" : undefined}
          hint={
            toNumber(d.cash_now) < 0
              ? "Overdrawn: more has gone out than came in"
              : cover === null
                ? "No spending yet to compare"
                : `Covers ${cover} month${cover === 1 ? "" : "s"} of spending at ${lakhs(d.monthly_spend)} a month`
          }
        />
      </Link>
      <Link href="/sales?tab=invoices" className="block rounded-xl transition-shadow duration-150 hover:ring-1 hover:ring-line-strong">
        <Stat label="Customers owe you" value={moneyShort(d.receivables_now)} tone={late > 0 ? "danger" : undefined} hint={late > 0 ? `${moneyShort(late)} of it is past due` : "Nothing past due"} />
      </Link>
      <Link href="/buy" className="block rounded-xl transition-shadow duration-150 hover:ring-1 hover:ring-line-strong">
        <Stat label="You owe suppliers" value={moneyShort(d.payables_now)} hint="Open purchase bills" />
      </Link>
      <Link href="/books?tab=statements" className="block rounded-xl transition-shadow duration-150 hover:ring-1 hover:ring-line-strong">
        <Stat
          label={net < 0 ? `Loss in ${monthShort(cur.month)}` : `Profit in ${monthShort(cur.month)}`}
          value={moneyShort(cur?.net_profit)}
          tone={net < 0 ? "danger" : undefined}
          hint={prev ? `${moneyShort(prev.net_profit)} in ${monthShort(prev.month)}` : undefined}
        />
      </Link>
    </div>
  );
}

function CollectionRate({ d }: { d: Dashboard }) {
  const billed = d.months.reduce((s, m) => s + (toNumber(m.invoiced) || 0), 0);
  const got = d.months.reduce((s, m) => s + (toNumber(m.collected) || 0), 0);
  if (!billed) return null;
  return (
    <span className="text-[12px] text-fg-muted">
      Collected <span className="font-mono tabular-nums text-fg">{Math.round((got / billed) * 100)}%</span> of what was billed over {d.months.length} months
    </span>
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
        <div className="flex h-3 gap-0.5 overflow-hidden rounded-full">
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
