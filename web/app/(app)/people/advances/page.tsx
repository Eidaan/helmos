"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { AdvanceStatusBadge } from "@/components/hr-actions";
import { EmployeeLink, employeeHref, HrOff, hrOff, PayHidden, PeopleError, PeopleTabs, usePay } from "@/components/people";
import { Badge, Card, EmptyState, LoadingRows, PageHeader, Skeleton, Stat, Tabs } from "@/components/ui";
import { getAdvances } from "@/lib/api";
import { date, money, moneyShort, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { AdvanceStatus } from "@/lib/types";

type Filter = "all" | AdvanceStatus;

export default function AdvancesPage() {
  const pay = usePay();
  const report = useApi(pay.salaries ? () => getAdvances() : null, [pay.salaries]);
  const [filter, setFilter] = useState<Filter>("open");
  const d = report.data;
  const off = hrOff(report.error);
  const rows = useMemo(() => (d?.rows ?? []).filter((r) => filter === "all" || r.status === filter), [d, filter]);
  const count = (f: Filter) => (d?.rows ?? []).filter((r) => f === "all" || r.status === f).length;

  if (!pay.salaries) {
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
      <PageHeader title="People" subtitle="Salary advances being recovered from payroll, and settlements for people who have left.">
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
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              {Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-[108px] rounded-xl" />
              ))}
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Stat label="To recover" value={moneyShort(d.outstanding)} hint={`${d.open} open ${d.open === 1 ? "advance" : "advances"}`} />
              <Stat label="Next payroll" value={moneyShort(d.due_this_month)} hint="Instalments it takes back" />
              <Stat label="To settle" value={String(d.to_settle.length)} tone={d.to_settle.length ? "warn" : undefined} hint={d.to_settle.length ? "People who left, not settled" : "Nobody waiting"} />
              <Stat
                label="Settlements to pay"
                value={moneyShort(d.settlements.filter((s) => s.status === "settled").reduce((a, s) => a + toNumber(s.net), 0))}
                hint={`${d.settlements.filter((s) => s.status === "settled").length} posted, not paid`}
              />
            </div>
          )}

          {d && d.to_settle.length ? (
            <Card title="Left, not settled yet">
              <div className="divide-y divide-line">
                {d.to_settle.map((p) => (
                  <Link key={p.code} href={employeeHref(p.code)} className="flex items-baseline justify-between gap-4 px-4 py-2.5 text-[13px] hover:bg-bg-subtle">
                    <span>
                      <span className="font-medium">{p.name}</span> <span className="font-mono text-[12px] text-fg-subtle">{p.code}</span>
                    </span>
                    <span className="text-fg-muted">left {date(p.exit_date)}</span>
                  </Link>
                ))}
              </div>
            </Card>
          ) : null}

          <Card title="Advances and loans">
            <div className="border-b border-line px-4 py-2">
              <Tabs
                value={filter}
                onChange={(v) => setFilter(v as Filter)}
                tabs={(["open", "closed", "cancelled", "all"] as const).map((f) => ({
                  value: f,
                  label: (
                    <>
                      {f === "open" ? "Recovering" : f === "closed" ? "Recovered" : f === "cancelled" ? "Cancelled" : "All"}
                      <span className="ml-1.5 text-fg-subtle">{count(f)}</span>
                    </>
                  ),
                }))}
              />
            </div>
            {!d ? (
              <LoadingRows rows={4} />
            ) : !rows.length ? (
              <EmptyState title="Nothing here" hint="Give a salary advance from the person's page." />
            ) : (
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Advance</th>
                      <th>Person</th>
                      <th className="num">Paid</th>
                      <th className="num">Instalment</th>
                      <th className="num">Recovered</th>
                      <th className="num">Left</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((a) => (
                      <tr key={a.id}>
                        <td className="whitespace-nowrap">
                          <span className="font-medium">{a.number}</span>
                          <div className="text-[12px] text-fg-subtle">
                            {a.kind === "loan" ? "Loan" : "Advance"}, {date(a.given_on)}
                          </div>
                        </td>
                        <td>{a.employee ? <EmployeeLink code={a.employee.code} name={a.employee.name} /> : "—"}</td>
                        <td className="num">{money(a.amount)}</td>
                        <td className="num text-fg-muted">
                          {money(a.emi)}
                          <div className="font-sans text-[12px] text-fg-subtle">from {a.start_month}</div>
                        </td>
                        <td className="num text-fg-muted">{money(a.recovered)}</td>
                        <td className="num font-medium">
                          {money(a.balance)}
                          {a.months_left ? <div className="font-sans text-[12px] font-normal text-fg-subtle">{a.months_left} {a.months_left === 1 ? "month" : "months"}</div> : null}
                        </td>
                        <td>
                          <AdvanceStatusBadge status={a.status} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          <Card title="Full and final settlements">
            {!d ? (
              <LoadingRows rows={2} />
            ) : !d.settlements.length ? (
              <EmptyState title="No settlements yet" hint="Once someone leaves and their last payroll is posted, settle them from their page." />
            ) : (
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Settlement</th>
                      <th>Person</th>
                      <th className="num">Leave</th>
                      <th className="num">Gratuity</th>
                      <th className="num">Recovered</th>
                      <th className="num">Net</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.settlements.map((f) => (
                      <tr key={f.id}>
                        <td className="whitespace-nowrap">
                          <span className="font-medium">{f.number}</span>
                          <div className="text-[12px] text-fg-subtle">{date(f.date)}</div>
                        </td>
                        <td>{f.employee ? <EmployeeLink code={f.employee.code} name={f.employee.name} /> : "—"}</td>
                        <td className="num text-fg-muted">{money(f.leave_encashment)}</td>
                        <td className="num text-fg-muted">{money(f.gratuity)}</td>
                        <td className="num text-fg-muted">{money(toNumber(f.notice_recovery) + toNumber(f.loan_recovery))}</td>
                        <td className="num font-medium">{money(f.net)}</td>
                        <td>
                          <Badge tone={f.status === "paid" ? "ok" : "warn"}>{f.status === "paid" ? `Paid ${f.paid_on ? date(f.paid_on) : ""}` : "To pay"}</Badge>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      )}
    </div>
  );
}
