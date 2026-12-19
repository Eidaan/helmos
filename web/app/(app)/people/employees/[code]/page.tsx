"use client";

import { CalendarPlus, IndianRupee, LogOut } from "lucide-react";
import { useParams } from "next/navigation";
import { useState, type ReactNode } from "react";
import { ActivityTimeline } from "@/components/activity";
import { actorName } from "@/components/books";
import { Note } from "@/components/books-actions";
import { days, EmployeeLink, EmployeeStatusBadge, HrOff, hrOff, leaveDates, LeaveStatusBadge, PeopleError, RunStatusBadge, usePay } from "@/components/people";
import { AdvancesCard, CancelAdvanceSheet, CostCentreSheet, FullFinalCard, GiveAdvanceSheet, PayFullFinalSheet, SettleFullFinalSheet } from "@/components/hr-actions";
import { ExitEmployeeSheet, LeaveActions, RequestLeaveSheet, SetSalarySheet } from "@/components/people-actions";
import { Badge, Button, Card, KV, LoadingRows, PageHeader, Section } from "@/components/ui";
import { getEmployee } from "@/lib/api";
import { date, money, monthLabel, qty, stateName, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { AdvanceRow, EmployeeDetail } from "@/lib/types";

const BACK = { href: "/people/employees", label: "Employees" };

export default function EmployeePage() {
  const { code } = useParams<{ code: string }>();
  const ref = decodeURIComponent(code);
  const { can } = useSession();
  const pay = usePay();
  const emp = useApi(() => getEmployee(ref), [ref]);
  const [sheet, setSheet] = useState<"salary" | "exit" | "leave" | "cc" | "advance" | "settle" | "pay_ff" | null>(null);
  const [cancelling, setCancelling] = useState<AdvanceRow | null>(null);
  const e = emp.data;

  if (emp.loading && !e) return <LoadingRows rows={12} />;
  if (hrOff(emp.error)) {
    return (
      <div>
        <PageHeader title="Employee" back={BACK} />
        <HrOff />
      </div>
    );
  }
  if (emp.error || !e) {
    return (
      <div>
        <PageHeader title="Employee" back={BACK} />
        {emp.error ? <PeopleError error={emp.error} onRetry={emp.reload} /> : null}
      </div>
    );
  }

  const active = e.status === "active";
  const canSalary = active && pay.salaries && can("hr.set_salary");
  const canExit = active && !e.exit_date && can("hr.exit_employee");
  const canLeave = active && can("hr.request_leave");
  const seesSalary = pay.salaries && e.salary_history !== undefined;
  const canAdvance = active && seesSalary && !!e.salary_history?.length && can("hr.give_advance") && !e.advances?.some((a) => a.status === "open");
  const canSettle = e.status === "exited" && seesSalary && can("hr.settle_full_final");
  const canPayFf = seesSalary && can("hr.pay_full_final");
  const canCc = active && can("hr.update_employee");

  return (
    <div>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            {e.name}
            <EmployeeStatusBadge status={e.status} />
          </span>
        }
        subtitle={[e.designation, e.department].filter(Boolean).join(" · ") || undefined}
        actions={
          <>
            {canExit ? (
              <Button variant="danger" onClick={() => setSheet("exit")}>
                <LogOut className="size-3.5" /> Record exit
              </Button>
            ) : null}
            {canLeave ? (
              <Button onClick={() => setSheet("leave")}>
                <CalendarPlus className="size-3.5" /> Request leave
              </Button>
            ) : null}
            {canSalary ? (
              <Button variant={e.salary_history?.length ? "secondary" : "primary"} onClick={() => setSheet("salary")}>
                <IndianRupee className="size-3.5" /> Set salary
              </Button>
            ) : null}
          </>
        }
        back={BACK}
      />

      <div className="grid gap-6 px-5 py-6 md:px-8 xl:grid-cols-[1fr_320px]">
        <div className="min-w-0 space-y-6">
          {seesSalary && active && !e.salary_history?.length ? <Note>No salary is set, so {e.name} is left out of payroll until one is.</Note> : null}
          {e.exit_date && active ? <Note tone="neutral">Leaves on {date(e.exit_date)}. Their last payroll is prorated to that day.</Note> : null}

          <Card>
            <div className="p-4">
              <KV rows={facts(e, canCc ? () => setSheet("cc") : undefined)} />
            </div>
          </Card>

          {seesSalary ? <FullFinalCard employee={e} onSettle={canSettle ? () => setSheet("settle") : undefined} onPay={canPayFf ? () => setSheet("pay_ff") : undefined} /> : null}

          <BalancesCard emp={e} />
          <LeaveCard emp={e} onDone={emp.reload} />
          {seesSalary ? <SalaryCard emp={e} /> : null}
          {seesSalary && e.payslips ? <PayslipsCard emp={e} /> : null}
          {seesSalary && e.advances ? <AdvancesCard employee={e} onGive={canAdvance ? () => setSheet("advance") : undefined} onCancel={setCancelling} /> : null}
        </div>

        <aside className="min-w-0">
          <Section title="Activity" className="mt-0">
            <ActivityTimeline events={[...(e.activity ?? [])].sort((a, b) => b.seq - a.seq)} />
          </Section>
        </aside>
      </div>

      {canSalary ? <SetSalarySheet open={sheet === "salary"} onClose={() => setSheet(null)} employee={e} onDone={emp.reload} /> : null}
      <ExitEmployeeSheet open={sheet === "exit"} onClose={() => setSheet(null)} employee={e} onDone={emp.reload} />
      <RequestLeaveSheet open={sheet === "leave"} onClose={() => setSheet(null)} code={e.code} onDone={emp.reload} />
      {canCc ? <CostCentreSheet open={sheet === "cc"} onClose={() => setSheet(null)} employee={e} onDone={emp.reload} /> : null}
      {canAdvance ? <GiveAdvanceSheet open={sheet === "advance"} onClose={() => setSheet(null)} employee={e} onDone={emp.reload} /> : null}
      <CancelAdvanceSheet open={!!cancelling} onClose={() => setCancelling(null)} advance={cancelling} onDone={emp.reload} />
      {canSettle ? <SettleFullFinalSheet open={sheet === "settle"} onClose={() => setSheet(null)} employee={e} onDone={emp.reload} /> : null}
      {e.full_final ? <PayFullFinalSheet open={sheet === "pay_ff"} onClose={() => setSheet(null)} settlement={e.full_final} name={e.name} onDone={emp.reload} /> : null}
    </div>
  );
}

const GENDER: Record<string, string> = { female: "Female", male: "Male", other: "Other" };

function facts(e: EmployeeDetail, onCc?: () => void): [ReactNode, ReactNode][] {
  const rows: [ReactNode, ReactNode][] = [
    ["Code", <span key="c" className="font-mono text-[12px]">{e.code}</span>],
    ["Email", e.email ?? "—"],
    [
      "Cost centre",
      <span key="cc" className="inline-flex items-baseline gap-2">
        {e.cost_centre ? <span className="font-mono text-[12px]">{e.cost_centre}</span> : <span className="text-fg-muted">None</span>}
        {onCc ? (
          <button type="button" className="text-[12px] text-fg-subtle underline decoration-line-strong underline-offset-2 hover:text-fg" onClick={onCc}>
            Change
          </button>
        ) : null}
      </span>,
    ],
    ["Reports to", e.manager ? <EmployeeLink key="m" code={e.manager.code} name={e.manager.name} /> : "—"],
    ["Joined", date(e.join_date)],
  ];
  if (e.exit_date) rows.push(["Leaves", <span key="x">{date(e.exit_date)}{e.exit_reason ? <span className="text-fg-muted"> · {e.exit_reason}</span> : null}</span>]);
  rows.push(["Works in", stateName(e.state_code)]);
  if (e.gender) rows.push(["Gender", GENDER[e.gender] ?? e.gender]);
  rows.push([
    "Statutory",
    <span key="s" className="inline-flex flex-wrap gap-1">
      {e.pf_member ? <Badge>PF</Badge> : null}
      {e.esi_member ? <Badge>ESI</Badge> : null}
      {!e.pf_member && !e.esi_member ? <span className="text-fg-muted">Neither PF nor ESI</span> : null}
    </span>,
  ]);
  rows.push(["PAN", <span key="p" className="font-mono text-[12px]">{e.pan ?? "—"}</span>]);
  rows.push(["UAN", <span key="u" className="font-mono text-[12px]">{e.uan ?? "—"}</span>]);
  rows.push(["ESIC number", <span key="i" className="font-mono text-[12px]">{e.esic_no ?? "—"}</span>]);
  if (e.notes) rows.push(["Notes", <span key="n" className="whitespace-pre-line">{e.notes}</span>]);
  return rows;
}

function BalancesCard({ emp: e }: { emp: EmployeeDetail }) {
  const rows = Object.entries(e.leave_balances);
  if (!rows.length) return null;
  return (
    <Card title="Leave this year">
      <div className="overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th>Kind</th>
              <th className="num">Entitled</th>
              <th className="num">Taken</th>
              <th className="num">Pending</th>
              <th className="num">Left</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(([k, b]) => (
              <tr key={k}>
                <td>{b.label}</td>
                <td className="num text-fg-muted">{qty(b.entitled)}</td>
                <td className="num text-fg-muted">{toNumber(b.taken) ? qty(b.taken) : "—"}</td>
                <td className="num text-fg-muted">{toNumber(b.pending) ? qty(b.pending) : "—"}</td>
                <td className={toNumber(b.left) <= 0 ? "num text-fg-subtle" : "num"}>{qty(b.left)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function LeaveCard({ emp: e, onDone }: { emp: EmployeeDetail; onDone: () => void }) {
  return (
    <Card title="Leave">
      {!e.leave.length ? (
        <div className="px-4 py-6 text-center text-[13px] text-fg-muted">No leave recorded.</div>
      ) : (
        <div className="overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th>Dates</th>
                <th>Kind</th>
                <th className="num">Days</th>
                <th>Status</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {e.leave.map((l) => (
                <tr key={l.id}>
                  <td className="whitespace-nowrap">
                    {leaveDates(l.from_date, l.to_date, l.half_day)}
                    {l.reason ? <div className="max-w-[260px] truncate text-[12px] text-fg-subtle">{l.reason}</div> : null}
                  </td>
                  <td className="whitespace-nowrap text-fg-muted">
                    {l.label}
                    {l.paid ? null : <Badge className="ml-1.5">unpaid</Badge>}
                  </td>
                  <td className="num">{days(l.days)}</td>
                  <td>
                    <LeaveStatusBadge status={l.status} />
                    {l.decided_by && l.status !== "requested" ? <div className="mt-0.5 text-[12px] text-fg-subtle">{actorName(l.decided_by)}</div> : null}
                  </td>
                  <td className="text-right">
                    <LeaveActions leave={l} onDone={onDone} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function SalaryCard({ emp: e }: { emp: EmployeeDetail }) {
  const hist = e.salary_history ?? [];
  return (
    <Card title="Salary">
      {!hist.length ? (
        <div className="px-4 py-6 text-center text-[13px] text-fg-muted">No salary set yet.</div>
      ) : (
        <div className="overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th>From</th>
                <th className="num">Basic</th>
                <th className="num">HRA</th>
                <th className="num">Special</th>
                <th className="num">Other</th>
                <th className="num">Gross</th>
                <th>Reason</th>
              </tr>
            </thead>
            <tbody>
              {hist.map((s, i) => (
                <tr key={s.effective_from}>
                  <td className="whitespace-nowrap">
                    {monthLabel(s.effective_from)}
                    {i === 0 ? <Badge tone="accent" className="ml-1.5">Current</Badge> : null}
                  </td>
                  <td className="num text-fg-muted">{money(s.basic)}</td>
                  <td className="num text-fg-muted">{money(s.hra)}</td>
                  <td className="num text-fg-muted">{money(s.special)}</td>
                  <td className="num text-fg-muted">{money(s.other)}</td>
                  <td className="num font-medium">{money(s.gross)}</td>
                  <td className="max-w-[220px] truncate text-[13px] text-fg-muted">{s.reason || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function PayslipsCard({ emp: e }: { emp: EmployeeDetail }) {
  const slips = e.payslips ?? [];
  return (
    <Card title="Payslips">
      {!slips.length ? (
        <div className="px-4 py-6 text-center text-[13px] text-fg-muted">No payroll has included {e.name} yet.</div>
      ) : (
        <div className="overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th>Month</th>
                <th className="num">Days</th>
                <th className="num">Gross</th>
                <th className="num">Deductions</th>
                <th className="num">Net</th>
                <th>Run</th>
              </tr>
            </thead>
            <tbody>
              {slips.map((p) => (
                <tr key={p.run}>
                  <td className="whitespace-nowrap">{p.month}</td>
                  <td className="num text-fg-muted" title={toNumber(p.lop_days) ? `${qty(p.lop_days)} without pay` : undefined}>
                    {qty(p.payable_days)}
                    <span className="font-sans text-[12px] text-fg-subtle"> of {p.days_in_month}</span>
                  </td>
                  <td className="num">{money(p.gross)}</td>
                  <td className="num text-fg-muted">{money(p.deductions)}</td>
                  <td className="num font-medium">{money(p.net)}</td>
                  <td className="whitespace-nowrap">
                    <span className="mr-1.5 text-[13px] text-fg-muted">{p.run}</span>
                    <RunStatusBadge status={p.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
