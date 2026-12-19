"use client";

import { Ban, Check, RefreshCw, Wallet } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState, type ReactNode } from "react";
import { ActivityTimeline } from "@/components/activity";
import { actorName } from "@/components/books";
import { Note } from "@/components/books-actions";
import { ChangePct, EmployeeLink, HrOff, hrOff, PayHidden, PeopleError, RunStatusBadge, usePay } from "@/components/people";
import { CancelPayrollSheet, PayPayrollSheet, SubmitPayrollSheet, useRecalculate } from "@/components/people-actions";
import { Button, Card, KV, LoadingRows, PageHeader, Section, Stat } from "@/components/ui";
import { getPayrollRun } from "@/lib/api";
import { date, money, moneyShort, qty, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { PayrollRunDetail } from "@/lib/types";

const BACK = { href: "/people/payroll", label: "Payroll" };

export default function PayrollRunPage() {
  const { id } = useParams<{ id: string }>();
  const pay = usePay();
  const run = useApi(pay.salaries ? () => getPayrollRun(id) : null, [id, pay.salaries]);

  if (!pay.salaries) {
    return (
      <div>
        <PageHeader title="Payroll run" back={BACK} />
        <PayHidden />
      </div>
    );
  }
  if (run.loading && !run.data) return <LoadingRows rows={12} />;
  if (hrOff(run.error)) {
    return (
      <div>
        <PageHeader title="Payroll run" back={BACK} />
        <HrOff />
      </div>
    );
  }
  if (run.error || !run.data) {
    return (
      <div>
        <PageHeader title="Payroll run" back={BACK} />
        {run.error ? <PeopleError error={run.error} onRetry={run.reload} /> : null}
      </div>
    );
  }
  return <RunView run={run.data} reload={run.reload} />;
}

function RunView({ run: r, reload }: { run: PayrollRunDetail; reload: () => void }) {
  const { can } = useSession();
  const [sheet, setSheet] = useState<"submit" | "pay" | "cancel" | null>(null);
  const { busy, recalc } = useRecalculate(r, reload);

  const canRecalc = r.status === "draft" && can("hr.create_payroll_run");
  const canSubmit = r.status === "draft" && can("hr.submit_payroll_run");
  const canPay = r.status === "submitted" && can("hr.pay_payroll_run");
  const canCancel = (r.status === "draft" || r.status === "submitted") && can("hr.cancel_payroll_run");
  const change = toNumber(r.change_pct);

  return (
    <div>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            {r.number}
            <RunStatusBadge status={r.status} />
          </span>
        }
        subtitle={`${r.month} payroll for ${r.people} ${r.people === 1 ? "person" : "people"}`}
        actions={
          <>
            {canCancel ? (
              <Button variant="danger" onClick={() => setSheet("cancel")}>
                <Ban className="size-3.5" /> Cancel
              </Button>
            ) : null}
            {canRecalc ? (
              <Button loading={busy} onClick={recalc} title="Work the month out again from today's salaries and leave">
                <RefreshCw className="size-3.5" /> Recalculate
              </Button>
            ) : null}
            {canSubmit ? (
              <Button variant="primary" onClick={() => setSheet("submit")}>
                <Check className="size-3.5" /> Submit
              </Button>
            ) : null}
            {canPay ? (
              <Button variant="primary" onClick={() => setSheet("pay")}>
                <Wallet className="size-3.5" /> Record paid
              </Button>
            ) : null}
          </>
        }
        back={BACK}
      />

      <div className="grid gap-6 px-5 py-6 md:px-8 xl:grid-cols-[1fr_320px]">
        <div className="min-w-0 space-y-6">
          {r.status === "draft" ? (
            <Note tone="neutral">This is a draft. Nothing has posted yet. Recalculate after changing a salary or leave, then submit to post it to the books.</Note>
          ) : r.status === "submitted" ? (
            <Note tone="neutral">Posted to the books. Pay {money(r.net)} to staff by {date(r.pay_by)}, then record it as paid.</Note>
          ) : null}

          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat
              label="Gross"
              value={moneyShort(r.gross)}
              hint={
                r.previous ? (
                  <span>
                    <ChangePct value={r.change_pct} /> on {r.previous.number}
                  </span>
                ) : (
                  "No earlier run to compare"
                )
              }
            />
            <Stat label="Deductions" value={moneyShort(r.deductions)} hint={toNumber(r.totals.loan_recovery ?? 0) ? "PF, ESI, PT, TDS and advance instalments" : "PF, ESI, professional tax and TDS"} />
            <Stat label="Net to staff" value={moneyShort(r.net)} hint={r.paid_on ? `Paid ${date(r.paid_on)}` : `Due by ${date(r.pay_by)}`} />
            <Stat label="Cost to company" value={moneyShort(r.total_cost)} hint={`${moneyShort(r.employer_cost)} employer contributions`} />
          </div>

          {r.previous && Math.abs(change) >= 10 ? (
            <Note>
              Gross is {change > 0 ? "up" : "down"} {Math.abs(change).toLocaleString("en-IN", { maximumFractionDigits: 1 })}% on last month ({money(r.previous.gross)} in {r.previous.number}). Check
              joiners, leavers, raises and unpaid leave before submitting.
            </Note>
          ) : null}

          <RegisterCard run={r} />
          <EmployerCard run={r} />
          <CentreCard run={r} />
        </div>

        <aside className="min-w-0 space-y-6">
          <Card>
            <div className="p-4">
              <KV rows={facts(r)} />
            </div>
          </Card>
          <Section title="Activity" className="mt-0">
            <ActivityTimeline events={[...(r.activity ?? [])].sort((a, b) => b.seq - a.seq)} />
          </Section>
        </aside>
      </div>

      <SubmitPayrollSheet open={sheet === "submit"} onClose={() => setSheet(null)} run={r} onDone={reload} />
      <PayPayrollSheet open={sheet === "pay"} onClose={() => setSheet(null)} run={r} onDone={reload} />
      <CancelPayrollSheet open={sheet === "cancel"} onClose={() => setSheet(null)} run={r} onDone={reload} />
    </div>
  );
}

function facts(r: PayrollRunDetail): [ReactNode, ReactNode][] {
  const rows: [ReactNode, ReactNode][] = [
    ["Month", r.month],
    ["Pay by", date(r.pay_by)],
  ];
  if (r.paid_on) rows.push(["Paid on", date(r.paid_on)]);
  if (r.previous) rows.push(["Last month", <span key="p">{r.previous.number}, <span className="num">{money(r.previous.gross)}</span> gross</span>]);
  if (r.journal_entry_id) {
    rows.push([
      "Journals",
      <span key="j" className="inline-flex gap-2">
        <Link href={`/books/journals/${r.journal_entry_id}`} className="hover:underline">
          payroll
        </Link>
        {r.paid_journal_id ? (
          <Link href={`/books/journals/${r.paid_journal_id}`} className="hover:underline">
            payment
          </Link>
        ) : null}
      </span>,
    ]);
  }
  if (r.notes) rows.push(["Notes", <span key="n" className="whitespace-pre-line">{r.notes}</span>]);
  rows.push(["Prepared by", actorName(r.created_by)]);
  return rows;
}

/** The register: one row a person, with the deductions that make up their net pay. */
function RegisterCard({ run: r }: { run: PayrollRunDetail }) {
  const t = r.totals;
  const dash = <span className="text-fg-subtle">—</span>;
  const amt = (v: unknown) => (toNumber(v) ? money(v) : dash);
  const advances = toNumber(t.loan_recovery ?? 0) > 0;
  return (
    <Card title={`Register (${r.lines.length})`}>
      <div className="overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th>Person</th>
              <th className="num">Payable days</th>
              <th className="num">Gross</th>
              <th className="num">PF</th>
              <th className="num">ESI</th>
              <th className="num">PT</th>
              <th className="num">TDS</th>
              {advances ? <th className="num">Advance</th> : null}
              <th className="num">Net</th>
            </tr>
          </thead>
          <tbody>
            {r.lines.map((l) => {
              const prev = l.previous_gross !== null ? toNumber(l.previous_gross) : null;
              const moved = prev !== null && Number.isFinite(prev) && prev !== toNumber(l.gross);
              return (
                <tr key={l.line_no}>
                  <td className="max-w-[260px]">
                    <EmployeeLink code={l.employee.code} name={l.employee.name} />
                    {l.employee.department || l.notes ? (
                      <div className="truncate text-[12px] text-fg-subtle">{[l.employee.department, l.notes].filter(Boolean).join(" · ")}</div>
                    ) : null}
                  </td>
                  <td className="num" title={toNumber(l.lop_days) ? `${qty(l.lop_days)} without pay` : undefined}>
                    <span className={toNumber(l.payable_days) < l.days_in_month ? "text-fg" : "text-fg-muted"}>{qty(l.payable_days)}</span>
                    <span className="font-sans text-[12px] text-fg-subtle"> of {l.days_in_month}</span>
                  </td>
                  <td className="num">
                    {money(l.gross)}
                    {moved ? (
                      <div className="text-[12px] text-fg-subtle" title="Gross last month">
                        was {money(prev)}
                      </div>
                    ) : prev === null && r.previous ? (
                      <div className="font-sans text-[12px] text-fg-subtle">new this month</div>
                    ) : null}
                  </td>
                  <td className="num text-fg-muted">{amt(l.pf_employee)}</td>
                  <td className="num text-fg-muted">{amt(l.esi_employee)}</td>
                  <td className="num text-fg-muted">{amt(l.pt)}</td>
                  <td className="num text-fg-muted">{amt(l.tds)}</td>
                  {advances ? <td className="num text-fg-muted">{amt(l.loan_recovery)}</td> : null}
                  <td className="num font-medium">{money(l.net)}</td>
                </tr>
              );
            })}
            <tr>
              <td className="border-t border-line-strong font-medium">Total</td>
              <td className="border-t border-line-strong" />
              <td className="num border-t border-line-strong font-medium">{money(t.gross)}</td>
              <td className="num border-t border-line-strong">{money(t.pf_employee)}</td>
              <td className="num border-t border-line-strong">{money(t.esi_employee)}</td>
              <td className="num border-t border-line-strong">{money(t.pt)}</td>
              <td className="num border-t border-line-strong">{money(t.tds)}</td>
              {advances ? <td className="num border-t border-line-strong">{money(t.loan_recovery)}</td> : null}
              <td className="num border-t border-line-strong font-medium">{money(t.net)}</td>
            </tr>
          </tbody>
        </table>
      </div>
      {r.previous ? (
        <div className="flex flex-wrap items-baseline justify-between gap-2 border-t border-line px-4 py-3 text-[13px]">
          <span className="text-fg-muted">
            Against {r.previous.number} last month, <span className="num">{money(r.previous.gross)}</span> gross
          </span>
          <span className="inline-flex items-baseline gap-2">
            <span className="num">{money(toNumber(r.gross) - toNumber(r.previous.gross))}</span>
            <ChangePct value={r.change_pct} />
          </span>
        </div>
      ) : null}
    </Card>
  );
}

function EmployerCard({ run: r }: { run: PayrollRunDetail }) {
  const t = r.totals;
  const rows: [string, string][] = [
    ["PF pension (EPS)", t.pf_employer_eps],
    ["PF provident fund (EPF)", t.pf_employer_epf],
    ["PF admin and EDLI", t.pf_admin],
    ["ESI", t.esi_employer],
  ];
  return (
    <Card title="Employer contributions">
      <div className="space-y-1.5 px-4 py-3 text-[13px]">
        {rows
          .filter(([, v]) => toNumber(v))
          .map(([label, v]) => (
            <div key={label} className="flex items-baseline justify-between gap-4">
              <span className="text-fg-muted">{label}</span>
              <span className="num">{money(v)}</span>
            </div>
          ))}
        <div className="flex items-baseline justify-between gap-4 border-t border-line pt-1.5 font-medium">
          <span>Total</span>
          <span className="num">{money(r.employer_cost)}</span>
        </div>
      </div>
    </Card>
  );
}

function CentreCard({ run: r }: { run: PayrollRunDetail }) {
  const rows = r.by_cost_centre ?? [];
  if (!rows.length || (rows.length === 1 && !rows[0].code)) return null;
  const total = rows.reduce((a, c) => a + toNumber(c.cost), 0);
  return (
    <Card title="Cost by centre">
      <div className="space-y-2 px-4 py-3 text-[13px]">
        {rows.map((c) => {
          const share = total ? (toNumber(c.cost) / total) * 100 : 0;
          return (
            <div key={c.code ?? "none"} className="space-y-1">
              <div className="flex items-baseline justify-between gap-4">
                <span className={c.code ? "" : "text-fg-muted"}>
                  {c.code ? <span className="mr-1.5 font-mono text-[12px]">{c.code}</span> : null}
                  {c.name}
                  <span className="ml-1.5 text-[12px] text-fg-subtle">
                    {c.people} {c.people === 1 ? "person" : "people"}
                  </span>
                </span>
                <span className="num">{money(c.cost)}</span>
              </div>
              <div className="h-1 overflow-hidden rounded-full bg-bg-subtle">
                <div className="h-full rounded-full bg-accent" style={{ width: `${share}%` }} />
              </div>
            </div>
          );
        })}
        <p className="pt-1 text-[12px] text-fg-subtle">Gross pay plus the employer&apos;s PF and ESI, as posted to each centre.</p>
      </div>
    </Card>
  );
}
