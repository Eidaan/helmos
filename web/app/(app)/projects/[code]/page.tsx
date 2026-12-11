"use client";

import { Clock, FileText, Receipt, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState, type ReactNode } from "react";
import { ActivityTimeline } from "@/components/activity";
import { FigureRow } from "@/components/books";
import { Note } from "@/components/books-actions";
import { EmployeeLink } from "@/components/people";
import { billingLabel, BudgetUse, hours, invoiceHref, pctLabel, ProjectsError, ProjectsOff, ProjectStatusBadge, projOff, TimeStatusBadge } from "@/components/projects";
import { CompleteMilestoneButton, DraftInvoiceSheet, LogTimeSheet, RecordExpenseSheet, SetStatusSheet, TimeActions } from "@/components/projects-actions";
import { Badge, Button, Card, KV, LoadingRows, PageHeader, Section, Stat, StatusBadge } from "@/components/ui";
import { getProject } from "@/lib/api";
import { date, money, moneyShort, qty, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { ProjectDetail } from "@/lib/types";

const BACK = { href: "/projects", label: "Projects" };
const OPEN = ["active", "on_hold"];

export default function ProjectPage() {
  const { code } = useParams<{ code: string }>();
  const ref = decodeURIComponent(code);
  const { can } = useSession();
  const proj = useApi(() => getProject(ref), [ref]);
  const [sheet, setSheet] = useState<"time" | "expense" | "status" | "invoice" | null>(null);
  const p = proj.data;

  if (proj.loading && !p) return <LoadingRows rows={12} />;
  if (projOff(proj.error)) {
    return (
      <div>
        <PageHeader title="Project" back={BACK} />
        <ProjectsOff />
      </div>
    );
  }
  if (proj.error || !p) {
    return (
      <div>
        <PageHeader title="Project" back={BACK} />
        {proj.error ? <ProjectsError error={proj.error} onRetry={proj.reload} /> : null}
      </div>
    );
  }

  const open = OPEN.includes(p.status);
  const ready = toNumber(p.ready_to_bill.total) > 0;
  const canTime = p.status === "active" && can("proj.log_time");
  const canExpense = open && can("proj.record_expense");
  const canStatus = can("proj.set_status");
  const canInvoice = p.billing !== "internal" && p.status !== "cancelled" && ready && can("proj.create_invoice");
  const seesCost = p.cost !== undefined;
  const waiting = p.time.filter((t) => t.status === "submitted");

  return (
    <div>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            {p.name}
            <ProjectStatusBadge status={p.status} />
          </span>
        }
        subtitle={[p.code, p.customer?.name, billingLabel(p.billing)].filter(Boolean).join(" · ")}
        actions={
          <>
            {canStatus ? (
              <Button onClick={() => setSheet("status")}>
                <RefreshCw className="size-3.5" /> Change status
              </Button>
            ) : null}
            {canExpense ? (
              <Button onClick={() => setSheet("expense")}>
                <Receipt className="size-3.5" /> Record expense
              </Button>
            ) : null}
            {canTime ? (
              <Button variant={canInvoice ? "secondary" : "primary"} onClick={() => setSheet("time")}>
                <Clock className="size-3.5" /> Log time
              </Button>
            ) : null}
            {canInvoice ? (
              <Button variant="primary" onClick={() => setSheet("invoice")}>
                <FileText className="size-3.5" /> Draft invoice
              </Button>
            ) : null}
          </>
        }
        back={BACK}
      />

      <div className="grid gap-6 px-5 py-6 md:px-8 xl:grid-cols-[1fr_320px]">
        <div className="min-w-0 space-y-6">
          {p.overdue ? <Note>The end date, {date(p.end_date)}, has passed and the project is still active.</Note> : null}
          {p.late_milestones ? <Note>{p.late_milestones === 1 ? "One milestone is" : `${p.late_milestones} milestones are`} past due.</Note> : null}
          {seesCost && toNumber(p.no_cost_hours) ? <Note tone="neutral">{hours(p.no_cost_hours)} carry no cost because no salary was on file when they were approved.</Note> : null}

          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Hours" value={qty(p.hours)} hint={toNumber(p.budget_hours) ? `of ${qty(p.budget_hours)} budgeted, ${pctLabel(p.budget_hours_used_pct)}` : "No hour budget"} />
            <Stat label="Billed" value={moneyShort(p.billed)} hint={p.contract_left !== null ? `${moneyShort(p.contract_left)} of the contract left` : `${p.invoices.length} invoice${p.invoices.length === 1 ? "" : "s"}`} />
            <Stat label="Ready to bill" value={moneyShort(p.ready_to_bill.total)} tone={ready ? "accent" : undefined} hint={ready ? "Not on an invoice yet" : "Nothing waiting"} />
            {seesCost ? (
              <Stat label="Margin" value={moneyShort(p.margin)} tone={toNumber(p.margin) < 0 ? "danger" : undefined} hint={p.margin_pct !== null && p.margin_pct !== undefined ? `${pctLabel(p.margin_pct)} on ${moneyShort(p.cost)} cost` : `${moneyShort(p.cost)} cost`} />
            ) : (
              <Stat label="To approve" value={qty(p.hours_waiting)} hint={waiting.length ? `${waiting.length} ${waiting.length === 1 ? "entry" : "entries"} waiting` : "Nothing waiting"} />
            )}
          </div>

          <Card>
            <div className="p-4">
              <KV rows={facts(p)} />
            </div>
          </Card>

          <ReadyCard project={p} onInvoice={canInvoice ? () => setSheet("invoice") : undefined} />
          <MembersCard project={p} />
          <MilestonesCard project={p} onDone={proj.reload} />
          <TimeCard project={p} onDone={proj.reload} />
          <ExpensesCard project={p} />
          {p.invoices.length ? <InvoicesCard project={p} /> : null}
        </div>

        <aside className="min-w-0">
          <Section title="Activity" className="mt-0">
            <ActivityTimeline events={[...(p.activity ?? [])].sort((a, b) => b.seq - a.seq)} />
          </Section>
        </aside>
      </div>

      <LogTimeSheet open={sheet === "time"} onClose={() => setSheet(null)} project={p} onDone={proj.reload} />
      <RecordExpenseSheet open={sheet === "expense"} onClose={() => setSheet(null)} project={p} onDone={proj.reload} />
      <SetStatusSheet open={sheet === "status"} onClose={() => setSheet(null)} project={p} onDone={proj.reload} />
      <DraftInvoiceSheet open={sheet === "invoice"} onClose={() => setSheet(null)} project={p} onDone={proj.reload} />
    </div>
  );
}

function facts(p: ProjectDetail): [ReactNode, ReactNode][] {
  const rows: [ReactNode, ReactNode][] = [
    ["Code", <span key="c" className="font-mono text-[12px]">{p.code}</span>],
    ["Customer", p.customer ? <Link key="cu" href={`/sales/customers/${p.customer.id}`} className="hover:underline">{p.customer.name}</Link> : "—"],
    ["Billing", billingLabel(p.billing)],
    ["Manager", p.manager ? <EmployeeLink key="m" code={p.manager.code} name={p.manager.name} /> : "—"],
    ["Runs", p.end_date ? `${date(p.start_date)} to ${date(p.end_date)}` : `From ${date(p.start_date)}`],
  ];
  if (p.closed_on) rows.push(["Closed", date(p.closed_on)]);
  if (p.contract_value !== null) rows.push(["Contract value", <span key="cv" className="num">{money(p.contract_value)}</span>]);
  rows.push([
    "Hour budget",
    toNumber(p.budget_hours) ? (
      <span key="bh" className="inline-flex items-center gap-2">
        <span className="num">{qty(p.budget_hours)}</span>
        <BudgetUse pct={p.budget_hours_used_pct} wide />
      </span>
    ) : (
      "None"
    ),
  ]);
  if (p.budget_cost !== undefined) {
    rows.push([
      "Cost budget",
      toNumber(p.budget_cost) ? (
        <span key="bc" className="inline-flex items-center gap-2">
          <span className="num">{money(p.budget_cost)}</span>
          <BudgetUse pct={p.budget_cost_used_pct} wide />
        </span>
      ) : (
        "None"
      ),
    ]);
  }
  if (p.item) rows.push(["Bills with", <span key="i"><span className="font-mono text-[12px] text-fg-subtle">{p.item.sku}</span> {p.item.name}</span>]);
  if (p.notes) rows.push(["Notes", <span key="n" className="whitespace-pre-line">{p.notes}</span>]);
  return rows;
}

function ReadyCard({ project: p, onInvoice }: { project: ProjectDetail; onInvoice?: () => void }) {
  if (p.billing === "internal") return null;
  const r = p.ready_to_bill;
  return (
    <Card
      title="Ready to bill"
      actions={
        onInvoice ? (
          <Button size="sm" variant="primary" onClick={onInvoice}>
            Draft invoice
          </Button>
        ) : null
      }
    >
      <div className="space-y-1.5 px-4 py-3 text-[13px]">
        <FigureRow label="Approved time" hint={hours(r.hours)} value={money(r.time)} muted />
        <FigureRow label="Finished milestones" value={money(r.milestones)} muted />
        <FigureRow label="Billable expenses" value={money(r.expenses)} muted />
        <div className="border-t border-line pt-1.5">
          <FigureRow label="Total before GST" value={money(r.total)} strong />
        </div>
        {toNumber(p.written_off_hours) ? <div className="pt-1 text-[12px] text-fg-subtle">{hours(p.written_off_hours)} written off and not billed.</div> : null}
      </div>
    </Card>
  );
}

function MembersCard({ project: p }: { project: ProjectDetail }) {
  const showCost = p.members.some((m) => "cost_rate" in m);
  const billed = p.billing !== "internal";
  return (
    <Card title="Team">
      {!p.members.length ? (
        <div className="px-4 py-6 text-center text-[13px] text-fg-muted">Nobody is on the team yet.</div>
      ) : (
        <div className="overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th>Person</th>
                <th>Role</th>
                <th className="num">Approved hours</th>
                {billed ? <th className="num">Bill rate</th> : null}
                {showCost ? <th className="num">Cost rate</th> : null}
              </tr>
            </thead>
            <tbody>
              {p.members.map((m) => (
                <tr key={m.code}>
                  <td className="max-w-[240px]">
                    <EmployeeLink code={m.code} name={m.name} className={m.active ? undefined : "text-fg-muted"} />
                    {m.active ? null : <Badge className="ml-1.5">off the team</Badge>}
                  </td>
                  <td className="text-fg-muted">{m.role || "—"}</td>
                  <td className="num">{qty(m.hours)}</td>
                  {billed ? <td className="num text-fg-muted">{money(m.bill_rate)}</td> : null}
                  {showCost ? <td className="num text-fg-muted">{m.cost_rate ? money(m.cost_rate) : <span className="font-sans text-[12px] text-warn">No salary</span>}</td> : null}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function MilestonesCard({ project: p, onDone }: { project: ProjectDetail; onDone: () => void }) {
  if (!p.milestones.length) return null;
  const fixed = p.billing === "fixed";
  return (
    <Card title="Milestones">
      <div className="overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th>Milestone</th>
              <th>Due</th>
              {fixed ? <th className="num">Amount</th> : null}
              <th>Status</th>
              <th>Invoice</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {p.milestones.map((m) => (
              <tr key={m.id}>
                <td className="max-w-[260px]">
                  <span className="mr-1.5 font-mono text-[12px] text-fg-subtle">{m.line_no}</span>
                  {m.name}
                </td>
                <td className="whitespace-nowrap">
                  <span className={m.late ? "text-danger" : "text-fg-muted"}>{date(m.due_date)}</span>
                  {m.late ? (
                    <Badge tone="danger" className="ml-1.5">
                      late
                    </Badge>
                  ) : null}
                </td>
                {fixed ? <td className="num">{money(m.amount)}</td> : null}
                <td className="whitespace-nowrap">
                  {m.status === "done" ? <Badge tone="ok">Done</Badge> : <Badge tone="info">Open</Badge>}
                  {m.done_on ? <div className="mt-0.5 text-[12px] text-fg-subtle">{date(m.done_on)}</div> : null}
                </td>
                <td className="whitespace-nowrap">
                  {m.invoice ? (
                    <Link href={invoiceHref(m.invoice.id)} className="hover:underline">
                      {m.invoice.number}
                    </Link>
                  ) : (
                    <span className="text-fg-subtle">—</span>
                  )}
                </td>
                <td className="text-right">
                  <CompleteMilestoneButton project={p} milestone={m} onDone={onDone} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function TimeCard({ project: p, onDone }: { project: ProjectDetail; onDone: () => void }) {
  const waiting = p.time.filter((t) => t.status === "submitted");
  return (
    <Card
      title="Time"
      actions={
        waiting.length > 1 ? (
          <TimeActions entries={waiting} onDone={onDone} label="all" />
        ) : (
          <Link href={`/projects/time?project=${encodeURIComponent(p.code)}`} className="text-[13px] text-fg-muted hover:text-fg">
            All time
          </Link>
        )
      }
    >
      {!p.time.length ? (
        <div className="px-4 py-6 text-center text-[13px] text-fg-muted">No time logged yet.</div>
      ) : (
        <div className="overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Person</th>
                <th className="num">Hours</th>
                <th>Task</th>
                <th>Billable</th>
                <th>Status</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {p.time.map((t) => (
                <tr key={t.id}>
                  <td className="whitespace-nowrap">{date(t.date)}</td>
                  <td className="max-w-[200px]">{t.employee ? <EmployeeLink code={t.employee.code} name={t.employee.name} /> : "—"}</td>
                  <td className="num">{qty(t.hours)}</td>
                  <td className="max-w-[240px] text-[13px] text-fg-muted">
                    <div className="truncate">{t.task || "—"}</div>
                    {t.decision_note ? <div className="truncate text-[12px] text-fg-subtle">Note: {t.decision_note}</div> : null}
                  </td>
                  <td className="whitespace-nowrap text-fg-muted">
                    {t.billable ? (t.written_off ? "Written off" : <span className="num">{money(t.value)}</span>) : "No"}
                  </td>
                  <td className="whitespace-nowrap">
                    <TimeStatusBadge status={t.status} />
                    {t.invoice ? (
                      <Link href={invoiceHref(t.invoice.id)} className="ml-1.5 text-[12px] text-fg-muted hover:underline">
                        {t.invoice.number}
                      </Link>
                    ) : null}
                  </td>
                  <td className="text-right">
                    <TimeActions entries={[t]} onDone={onDone} />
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

function ExpensesCard({ project: p }: { project: ProjectDetail }) {
  return (
    <Card title="Expenses">
      {!p.expenses.length ? (
        <div className="px-4 py-6 text-center text-[13px] text-fg-muted">No expenses recorded.</div>
      ) : (
        <div className="overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th>Number</th>
                <th>Date</th>
                <th>Description</th>
                <th className="num">Amount</th>
                <th>Billing</th>
              </tr>
            </thead>
            <tbody>
              {p.expenses.map((x) => (
                <tr key={x.id}>
                  <td className="font-mono text-[13px] whitespace-nowrap">{x.number}</td>
                  <td className="whitespace-nowrap text-fg-muted">{date(x.date)}</td>
                  <td className="max-w-[260px]">
                    <div className="truncate">{x.description}</div>
                    {x.reference || x.employee ? <div className="truncate text-[12px] text-fg-subtle">{[x.employee?.name, x.reference].filter(Boolean).join(" · ")}</div> : null}
                  </td>
                  <td className="num">{money(x.amount)}</td>
                  <td className="whitespace-nowrap text-fg-muted">
                    {x.invoice ? (
                      <Link href={invoiceHref(x.invoice.id)} className="hover:underline">
                        {x.invoice.number}
                      </Link>
                    ) : x.billable ? (
                      "Not billed yet"
                    ) : (
                      "Not billable"
                    )}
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

function InvoicesCard({ project: p }: { project: ProjectDetail }) {
  return (
    <Card title="Invoices">
      <div className="overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th>Number</th>
              <th>Date</th>
              <th>Status</th>
              <th className="num">Total</th>
            </tr>
          </thead>
          <tbody>
            {p.invoices.map((i) => (
              <tr key={i.id}>
                <td className="whitespace-nowrap">
                  <Link href={invoiceHref(i.id)} className="hover:underline">
                    {i.number}
                  </Link>
                </td>
                <td className="whitespace-nowrap text-fg-muted">{date(i.date)}</td>
                <td>
                  <StatusBadge status={i.status} />
                </td>
                <td className="num">{money(i.total)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
