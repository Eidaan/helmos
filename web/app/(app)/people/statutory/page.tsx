"use client";

import { Landmark, Wallet } from "lucide-react";
import { Fragment, useMemo, useState } from "react";
import { DueStatusBadge, HrOff, hrOff, PayHidden, PeopleError, PeopleTabs, usePay } from "@/components/people";
import { PayStatutorySheet } from "@/components/people-actions";
import { Button, Card, EmptyState, LoadingRows, PageHeader, Skeleton, Stat } from "@/components/ui";
import { getStatutory } from "@/lib/api";
import { date, money, moneyShort, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { StatutoryDue } from "@/lib/types";

export default function StatutoryPage() {
  const { can } = useSession();
  const pay = usePay();
  const [showPaid, setShowPaid] = useState(false);
  const [paying, setPaying] = useState<StatutoryDue | null>(null);
  const canPay = can("hr.pay_statutory");

  const report = useApi(pay.statutory ? getStatutory : null, [pay.statutory]);
  const d = report.data;
  const off = hrOff(report.error);

  /** Months newest first, each with its dues in PF, ESI, PT, TDS order. */
  const months = useMemo(() => {
    const m = new Map<string, { month: string; rows: StatutoryDue[] }>();
    for (const r of d?.rows ?? []) {
      if (!showPaid && r.status === "paid") continue;
      const g = m.get(r.period) ?? { month: r.month, rows: [] };
      g.rows.push(r);
      m.set(r.period, g);
    }
    return [...m.entries()].sort(([a], [b]) => b.localeCompare(a)).map(([period, g]) => ({ period, ...g }));
  }, [d, showPaid]);

  const next = useMemo(() => (d?.rows ?? []).filter((r) => r.status === "open").sort((a, b) => a.due_date.localeCompare(b.due_date))[0], [d]);

  if (!pay.statutory) {
    return (
      <div>
        <PageHeader title="People">
          <PeopleTabs className="mt-4 -mb-1" />
        </PageHeader>
        <PayHidden />
      </div>
    );
  }

  return (
    <div>
      <PageHeader title="People" subtitle="PF, ESI, professional tax and TDS that each posted payroll owes, and what has been paid against it.">
        {off ? null : <PeopleTabs className="mt-4 -mb-1" />}
      </PageHeader>

      {off ? (
        <HrOff />
      ) : (
        <div className="space-y-6 px-5 py-6 md:px-8">
          {report.error && !d ? (
            <Card>
              <PeopleError error={report.error} onRetry={report.reload} />
            </Card>
          ) : !d ? (
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
              {Array.from({ length: 3 }).map((_, i) => (
                <Skeleton key={i} className="h-[108px] rounded-xl" />
              ))}
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
              <Stat label="Open" value={moneyShort(d.open)} hint={toNumber(d.open) ? "Still to pay" : "Nothing owed"} />
              <Stat label="Overdue" value={moneyShort(d.overdue)} tone={toNumber(d.overdue) ? "danger" : undefined} hint={toNumber(d.overdue) ? "Past the due date" : "Nothing late"} />
              <Stat label="Next due" value={next ? moneyShort(next.left) : "—"} hint={next ? `${next.label} for ${next.month}, by ${date(next.due_date)}` : "Nothing coming up"} />
            </div>
          )}

          <Card
            title="Dues by month"
            actions={
              <label className="inline-flex items-center gap-1.5 text-[13px] text-fg-muted">
                <input type="checkbox" className="accent-[var(--accent)]" checked={showPaid} onChange={(e) => setShowPaid(e.target.checked)} />
                Show paid
              </label>
            }
          >
            {report.loading && !d ? (
              <LoadingRows rows={6} />
            ) : !d ? null : !months.length ? (
              <EmptyState
                icon={<Landmark className="size-4" />}
                title={d.rows.length ? "Everything is paid" : "No statutory dues yet"}
                hint={d.rows.length ? "Tick Show paid to see past payments." : "Dues appear once a payroll is submitted."}
              />
            ) : (
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Kind</th>
                      <th className="num">Due</th>
                      <th className="num">Paid</th>
                      <th className="num">Left</th>
                      <th>Due by</th>
                      <th>Status</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {months.map((g) => (
                      <Fragment key={g.period}>
                        <tr>
                          <td colSpan={7} className="bg-bg-subtle py-1.5 text-[12px] font-medium text-fg-muted">
                            {g.month}
                          </td>
                        </tr>
                        {g.rows.map((r) => (
                          <tr key={`${r.kind}-${r.period}`}>
                            <td className="whitespace-nowrap">
                              {r.label}
                              {r.payments.length ? (
                                <div className="text-[12px] text-fg-subtle">
                                  {r.payments.map((p, i) => (
                                    <span key={i}>
                                      {i ? "; " : ""}
                                      <span className="num">{money(p.amount)}</span> on {date(p.paid_on)}
                                      {p.reference ? <span className="font-mono"> {p.reference}</span> : null}
                                    </span>
                                  ))}
                                </div>
                              ) : null}
                            </td>
                            <td className="num">{money(r.due)}</td>
                            <td className="num text-fg-muted">{toNumber(r.paid) ? money(r.paid) : <span className="text-fg-subtle">—</span>}</td>
                            <td className="num font-medium">{toNumber(r.left) ? money(r.left) : <span className="font-normal text-fg-subtle">—</span>}</td>
                            <td className={r.status === "overdue" ? "whitespace-nowrap text-danger" : "whitespace-nowrap text-fg-muted"}>
                              {date(r.due_date)}
                              {r.status === "open" && r.days_to_due >= 0 && r.days_to_due <= 7 ? (
                                <div className="text-[12px] text-fg-subtle">{r.days_to_due === 0 ? "today" : `in ${r.days_to_due} day${r.days_to_due === 1 ? "" : "s"}`}</div>
                              ) : r.status === "overdue" ? (
                                <div className="text-[12px]">{-r.days_to_due} day{r.days_to_due === -1 ? "" : "s"} late</div>
                              ) : null}
                            </td>
                            <td>
                              <DueStatusBadge status={r.status} />
                            </td>
                            <td className="text-right">
                              {r.status !== "paid" && canPay ? (
                                <Button size="sm" variant={r.status === "overdue" ? "primary" : "secondary"} onClick={() => setPaying(r)}>
                                  <Wallet className="size-3.5" /> Record payment
                                </Button>
                              ) : null}
                            </td>
                          </tr>
                        ))}
                      </Fragment>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      )}

      <PayStatutorySheet open={!!paying} onClose={() => setPaying(null)} due={paying} onDone={report.reload} />
    </div>
  );
}
