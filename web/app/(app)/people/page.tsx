"use client";

import { ArrowRight, CalendarCheck, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Note } from "@/components/books-actions";
import { DueStatusBadge, EmployeeLink, HrOff, hrOff, leaveDates, PayrollCheckLine, PeopleError, PeopleTabs, RunStatusBadge, runHref, usePay, usePeopleSections, days } from "@/components/people";
import { LeaveActions, NewEmployeeSheet, PreparePayrollSheet, dueMonth } from "@/components/people-actions";
import { Badge, Button, Card, EmptyState, LoadingRows, PageHeader, Skeleton, Stat } from "@/components/ui";
import { getHrOverview, listLeave } from "@/lib/api";
import { date, money, moneyShort, toNumber } from "@/lib/format";
import { useApi, useHotkeys } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { HrOverview } from "@/lib/types";

export default function PeopleOverviewPage() {
  const router = useRouter();
  const { can } = useSession();
  const sections = usePeopleSections();
  const pay = usePay();
  const allowed = can("read:hr.employees");
  const seeLeave = can("read:hr.leave");
  const canAdd = can("hr.create_employee");
  const [adding, setAdding] = useState(false);
  const [preparing, setPreparing] = useState(false);

  const overview = useApi(allowed ? getHrOverview : null, [allowed]);
  const pending = useApi(allowed && seeLeave ? () => listLeave({ status: "requested" }) : null, [allowed, seeLeave]);
  const d = overview.data;
  const off = hrOff(overview.error);

  // Without employee access the overview can't load: open the first tab this person may see.
  useEffect(() => {
    if (!allowed && sections.length) router.replace(sections[0].value);
  }, [allowed, sections, router]);

  useHotkeys({
    n: (e) => {
      if (!canAdd || off || !allowed) return;
      e.preventDefault();
      setAdding(true);
    },
  });

  if (!allowed) {
    return sections.length ? (
      <LoadingRows rows={8} />
    ) : (
      <div>
        <PageHeader title="People" />
        <EmptyState title="You don't have access to people records" hint="Ask an admin for a role that can see employees, leave or payroll." />
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title="People"
        subtitle={pay.salaries ? "Who works here, who is away, and this month's payroll." : "Who works here and who is away."}
        actions={
          off ? null : (
            <Button variant="primary" onClick={() => setAdding(true)} disabled={!canAdd} kbd="N" title={canAdd ? undefined : "Your role can't add employees"}>
              <Plus className="size-3.5" /> Add employee
            </Button>
          )
        }
      >
        {off ? null : <PeopleTabs className="mt-4 -mb-1" />}
      </PageHeader>

      {off ? (
        <HrOff />
      ) : (
        <div className="space-y-6 px-5 py-6 md:px-8">
          {overview.error && !d ? (
            <Card>
              <PeopleError error={overview.error} onRetry={overview.reload} />
            </Card>
          ) : !d ? (
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              {Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-[108px] rounded-xl" />
              ))}
            </div>
          ) : (
            <>
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                <Stat
                  label="Headcount"
                  value={d.headcount}
                  hint={
                    d.joining_this_month || d.leaving_this_month
                      ? `${d.joining_this_month} joining · ${d.leaving_this_month} leaving this month`
                      : `${Object.keys(d.departments).length} department${Object.keys(d.departments).length === 1 ? "" : "s"}`
                  }
                />
                <Stat label="On leave today" value={d.on_leave_today} hint={d.on_leave_today ? "Approved leave covering today" : "Everyone is in"} />
                <Stat label="Leave to decide" value={d.leave_pending} tone={d.leave_pending ? "accent" : undefined} hint={d.leave_pending ? "Requests waiting for a decision" : "Nothing waiting"} />
                {pay.salaries && d.latest_run !== undefined ? (
                  <Stat
                    label="Last payroll"
                    value={d.latest_run ? moneyShort(d.latest_run.net) : "—"}
                    hint={d.latest_run ? `Net for ${d.latest_run.month}, ${d.latest_run.people} ${d.latest_run.people === 1 ? "person" : "people"}` : "No payroll run yet"}
                  />
                ) : (
                  <Stat label="Without a salary" value={d.no_salary.length} tone={d.no_salary.length ? "danger" : undefined} hint={d.no_salary.length ? "Left out of payroll" : "Everyone has one"} />
                )}
              </div>

              {d.no_salary.length ? (
                <Note>
                  {d.no_salary.length === 1 ? "One person has" : `${d.no_salary.length} people have`} no salary and will be left out of payroll:{" "}
                  {d.no_salary.map((p, i) => (
                    <span key={p.code}>
                      {i ? ", " : ""}
                      <Link href={`/people/employees/${encodeURIComponent(p.code)}`} className="underline decoration-line-strong underline-offset-2 hover:decoration-accent">
                        {p.name}
                      </Link>
                    </span>
                  ))}
                  .
                </Note>
              ) : null}

              {pay.salaries ? <PayrollCards overview={d} onPrepare={() => setPreparing(true)} /> : null}
            </>
          )}

          <div className="grid gap-6 xl:grid-cols-[1fr_320px]">
            {seeLeave ? (
              <Card
                title="Leave to decide"
                actions={
                  <Link href="/people/leave" className="inline-flex items-center gap-1 text-[13px] text-fg-muted hover:text-fg">
                    All leave <ArrowRight className="size-3.5" />
                  </Link>
                }
              >
                {pending.loading && !pending.data ? (
                  <LoadingRows rows={3} />
                ) : pending.error ? (
                  <PeopleError error={pending.error} onRetry={pending.reload} compact />
                ) : !pending.data?.length ? (
                  <EmptyState icon={<CalendarCheck className="size-4" />} title="No leave waiting" hint="New requests show here until someone approves or rejects them." />
                ) : (
                  <div className="overflow-x-auto">
                    <table className="table">
                      <thead>
                        <tr>
                          <th>Person</th>
                          <th>Leave</th>
                          <th>Dates</th>
                          <th className="num">Days</th>
                          <th />
                        </tr>
                      </thead>
                      <tbody>
                        {pending.data.map((l) => (
                          <tr key={l.id}>
                            <td className="max-w-[220px]">
                              <EmployeeLink code={l.employee.code} name={l.employee.name} />
                            </td>
                            <td className="whitespace-nowrap">
                              {l.label}
                              {l.paid ? null : <Badge className="ml-1.5">unpaid</Badge>}
                            </td>
                            <td className="whitespace-nowrap text-fg-muted">{leaveDates(l.from_date, l.to_date, l.half_day)}</td>
                            <td className="num">{days(l.days)}</td>
                            <td className="text-right">
                              <LeaveActions
                                leave={l}
                                onDone={() => {
                                  pending.reload();
                                  overview.reload();
                                }}
                              />
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </Card>
            ) : (
              <div />
            )}

            <Card title="Departments">
              {!d ? (
                <LoadingRows rows={3} />
              ) : !Object.keys(d.departments).length ? (
                <div className="px-4 py-6 text-center text-[13px] text-fg-muted">Nobody on the rolls yet.</div>
              ) : (
                <ul className="divide-y divide-line text-[13px]">
                  {Object.entries(d.departments).map(([name, n]) => (
                    <li key={name} className="flex items-baseline justify-between gap-4 px-4 py-2">
                      <span className={name === "Unassigned" ? "text-fg-muted" : undefined}>{name}</span>
                      <span className="num text-fg-muted">{n}</span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
        </div>
      )}

      <NewEmployeeSheet open={adding} onClose={() => setAdding(false)} />
      <PreparePayrollSheet
        open={preparing}
        onClose={() => {
          setPreparing(false);
          overview.reload();
        }}
        month={dueMonth(d?.as_of)}
      />
    </div>
  );
}

/* ------------------------------------------------------------------ payroll (pay viewers only) */

function PayrollCards({ overview: d, onPrepare }: { overview: HrOverview; onPrepare: () => void }) {
  const { can } = useSession();
  const router = useRouter();
  const due = d.due_run;
  const latest = d.latest_run;
  const st = d.statutory;
  const canPrepare = can("hr.create_payroll_run");
  const openDues = (st?.rows ?? []).filter((r) => r.status !== "paid");
  const overdue = toNumber(st?.overdue);
  return (
    <div className="space-y-3">
      <div className="grid gap-6 xl:grid-cols-2">
        <Card
          title={due ? `${due.month} payroll` : "Payroll"}
          actions={
            <Link href="/people/payroll" className="inline-flex items-center gap-1 text-[13px] text-fg-muted hover:text-fg">
              All runs <ArrowRight className="size-3.5" />
            </Link>
          }
        >
          <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-4">
            <div className="text-[13px]">
              {!due ? (
                <span className="text-fg-muted">Nothing to prepare.</span>
              ) : due.status === "not started" ? (
                <span className="text-fg-muted">Not prepared yet.</span>
              ) : (
                <span className="inline-flex items-center gap-2">
                  <span className="font-medium">{due.number}</span>
                  <RunStatusBadge status={due.status} />
                </span>
              )}
              {d.latest_run ? (
                <div className="mt-1 text-fg-subtle">
                  Last: {d.latest_run.number} for {d.latest_run.month}, <span className="num">{money(d.latest_run.net)}</span> net
                  {d.latest_run.paid_on ? `, paid ${date(d.latest_run.paid_on)}` : ""}
                </div>
              ) : null}
            </div>
            {due && due.status === "not started" && canPrepare ? (
              <Button size="sm" variant="primary" onClick={onPrepare}>
                Prepare payroll
              </Button>
            ) : due && latest && due.number === latest.number ? (
              <Button size="sm" variant={due.status === "draft" ? "primary" : "secondary"} onClick={() => router.push(runHref(latest.id))}>
                {due.status === "draft" ? "Review draft" : "Open run"}
              </Button>
            ) : null}
          </div>
        </Card>

        <Card
          title="Statutory dues"
          actions={
            <Link href="/people/statutory" className="inline-flex items-center gap-1 text-[13px] text-fg-muted hover:text-fg">
              All dues <ArrowRight className="size-3.5" />
            </Link>
          }
        >
          {!st ? (
            <div className="px-4 py-6 text-center text-[13px] text-fg-muted">No statutory dues yet.</div>
          ) : !openDues.length ? (
            <div className="px-4 py-6 text-center text-[13px] text-fg-muted">PF, ESI, professional tax and TDS are all paid.</div>
          ) : (
            <div className="overflow-x-auto">
              <table className="table">
                <tbody>
                  {openDues.slice(0, 4).map((r) => (
                    <tr key={`${r.kind}-${r.period}`}>
                      <td className="whitespace-nowrap">{r.label}</td>
                      <td className="whitespace-nowrap text-fg-muted">{r.month}</td>
                      <td className={r.status === "overdue" ? "whitespace-nowrap text-danger" : "whitespace-nowrap text-fg-muted"}>by {date(r.due_date)}</td>
                      <td className="num">{money(r.left)}</td>
                      <td className="text-right">
                        <DueStatusBadge status={r.status} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="border-t border-line px-4 py-2.5 text-[12px] text-fg-subtle">
                <span className="num">{money(st.open)}</span> open{overdue ? <>, <span className="num text-danger">{money(overdue)}</span> overdue</> : null}
              </div>
            </div>
          )}
        </Card>
      </div>
      <PayrollCheckLine check={d.check} />
    </div>
  );
}
