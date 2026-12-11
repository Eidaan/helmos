"use client";

import { Check, Plus, Trash2, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import {
  ApiError,
  completeMilestone,
  createProject,
  createProjectInvoice,
  decideTime,
  getProject,
  listCustomers,
  listEmployees,
  listItems,
  listProjects,
  logTime,
  recordProjectExpense,
  setProjectStatus,
  type MilestoneIn,
  type ProjectMemberIn,
} from "@/lib/api";
import { date, isoDay, money } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { ProjectBilling, ProjectDetail, ProjectMilestone, ProjectStatus, TimeEntry } from "@/lib/types";
import { FigureRow, reportOutcome } from "./books";
import { Footer, isNum, NumInput, positive, useSubmit } from "./make-actions";
import { usePay } from "./people";
import { BILLING_LABEL, hours, invoiceHref, PROJECT_STATUS, projectHref, projOff, ProjectsOff } from "./projects";
import { useToast } from "./toast";
import { Button, Field, InlineError, Sheet, Spinner } from "./ui";

/* ------------------------------------------------------------------ small helpers */

const CODE_RE = /^[A-Za-z0-9][A-Za-z0-9_-]{0,19}$/;
const OPEN: ProjectStatus[] = ["active", "on_hold"];
const sum = (vals: string[]) => vals.reduce((t, v) => t + (isNum(v) ? Number(v) : 0), 0);

/** Active employees as a select when HR can be read, a code box otherwise. */
function EmployeePicker({ value, onChange, label, empty = "Choose" }: { value: string; onChange: (v: string) => void; label: string; empty?: string }) {
  const { can } = useSession();
  const people = useApi(can("read:hr.employees") ? () => listEmployees({ status: "active" }) : null, []);
  if (people.data?.length) {
    return (
      <select className="input" aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{empty}</option>
        {people.data.map((p) => (
          <option key={p.code} value={p.code}>
            {p.code} {p.name}
          </option>
        ))}
      </select>
    );
  }
  return <input className="input font-mono" aria-label={label} maxLength={20} placeholder="Employee code" value={value} onChange={(e) => onChange(e.target.value.replace(/\s+/g, ""))} />;
}

/* ------------------------------------------------------------------ new project */

interface MemberRow {
  employee: string;
  bill_rate: string;
}
interface MilestoneRow {
  name: string;
  due_date: string;
  amount: string;
}

export function NewProjectSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const toast = useToast();
  const router = useRouter();
  const pay = usePay();
  const s = useSubmit();
  const customers = useApi(open ? () => listCustomers() : null, [open]);
  const items = useApi(open ? () => listItems() : null, [open]);

  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [billing, setBilling] = useState<ProjectBilling>("time_material");
  const [customer, setCustomer] = useState("");
  const [item, setItem] = useState("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [manager, setManager] = useState("");
  const [contract, setContract] = useState("");
  const [budgetHours, setBudgetHours] = useState("");
  const [budgetCost, setBudgetCost] = useState("");
  const [members, setMembers] = useState<MemberRow[]>([]);
  const [milestones, setMilestones] = useState<MilestoneRow[]>([]);

  useEffect(() => {
    if (!open) return;
    setName("");
    setCode("");
    setBilling("time_material");
    setCustomer("");
    setItem("");
    setStart(isoDay());
    setEnd("");
    setManager("");
    setContract("");
    setBudgetHours("");
    setBudgetCost("");
    setMembers([{ employee: "", bill_rate: "" }]);
    setMilestones([]);
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const internal = billing === "internal";
  const fixed = billing === "fixed";
  const team = members.filter((m) => m.employee.trim());
  const steps = milestones.filter((m) => m.name.trim() || m.due_date || m.amount);
  const stepTotal = sum(steps.map((m) => m.amount));

  const why = useMemo((): string | null => {
    if (name.trim().length < 2) return "Enter the project name";
    if (code && !CODE_RE.test(code)) return "Codes use letters, digits, _ and - only";
    if (!internal && !customer) return "Choose the customer";
    if (!start) return "Enter the start date";
    if (end && end < start) return "The end date is before the start date";
    if (fixed && !positive(contract)) return "Enter the contract value";
    if (budgetHours && !isNum(budgetHours)) return "Budget hours are a number";
    const seen = new Set<string>();
    for (const m of team) {
      const k = m.employee.trim().toUpperCase();
      if (seen.has(k)) return `${m.employee} is listed twice`;
      seen.add(k);
      if (m.bill_rate && !isNum(m.bill_rate)) return "Bill rates are in rupees an hour";
    }
    for (const m of steps) if (m.name.trim().length < 2) return "Name each milestone";
    if (fixed && stepTotal > Number(contract)) return "Milestones add up to more than the contract value";
    return null;
  }, [name, code, internal, customer, start, end, fixed, contract, budgetHours, team, steps, stepTotal]);

  const submit = () =>
    s.run(async () => {
      const memberOut: ProjectMemberIn[] = team.map((m) => ({ employee: m.employee.trim(), ...(m.bill_rate && !internal ? { bill_rate: m.bill_rate } : {}) }));
      const stepOut: MilestoneIn[] = steps.map((m) => ({
        name: m.name.trim(),
        ...(m.due_date ? { due_date: m.due_date } : {}),
        ...(fixed && m.amount ? { amount: m.amount } : {}),
      }));
      const out = await createProject({
        ...(code ? { code } : {}),
        name: name.trim(),
        billing,
        ...(!internal && customer ? { customer } : {}),
        ...(!internal && item ? { item } : {}),
        start_date: start,
        ...(end ? { end_date: end } : {}),
        ...(manager ? { manager } : {}),
        ...(fixed ? { contract_value: contract } : {}),
        ...(budgetHours ? { budget_hours: budgetHours } : {}),
        ...(budgetCost && pay.salaries ? { budget_cost: budgetCost } : {}),
        members: memberOut,
        milestones: stepOut,
      });
      const r = out.result;
      const ran = reportOutcome(toast, out, { title: r?.code ? `Project ${r.code} opened` : "Project opened", body: r?.note ? `Note: ${r.note}.` : undefined });
      onClose();
      if (ran && r?.code) router.push(projectHref(r.code));
    });

  const loading = customers.loading || items.loading;
  const off = projOff(customers.error);
  const setMember = (i: number, patch: Partial<MemberRow>) => setMembers((rows) => rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const setStep = (i: number, patch: Partial<MilestoneRow>) => setMilestones((rows) => rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="New project"
      width="max-w-2xl"
      footer={<Footer why={loading ? null : why} onClose={onClose} busy={s.busy} disabled={loading || off} onSubmit={submit} label="Open project" />}
    >
      {loading ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : off ? (
        <ProjectsOff />
      ) : (
        <div className="space-y-5">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Name" required error={s.errors.name}>
              <input className="input" maxLength={200} value={name} onChange={(e) => setName(e.target.value)} aria-invalid={!!s.errors.name} />
            </Field>
            <Field label="Code" hint="Numbered for you if left empty" error={s.errors.code}>
              <input className="input font-mono" maxLength={20} value={code} onChange={(e) => setCode(e.target.value.replace(/\s+/g, ""))} aria-invalid={!!s.errors.code} />
            </Field>
            <Field label="Billing" required error={s.errors.billing}>
              <select className="input" value={billing} onChange={(e) => setBilling(e.target.value as ProjectBilling)}>
                {(Object.keys(BILLING_LABEL) as ProjectBilling[]).map((b) => (
                  <option key={b} value={b}>
                    {BILLING_LABEL[b]}
                  </option>
                ))}
              </select>
            </Field>
            {internal ? (
              <div className="self-end pb-2 text-[12px] text-fg-subtle">An internal project has no customer and bills nothing.</div>
            ) : (
              <Field label="Customer" required error={s.errors.customer}>
                <select className="input" value={customer} onChange={(e) => setCustomer(e.target.value)} aria-invalid={!!s.errors.customer}>
                  <option value="">Choose</option>
                  {(customers.data ?? [])
                    .filter((c) => c.is_active)
                    .map((c) => (
                      <option key={c.id} value={c.code}>
                        {c.code} {c.name}
                      </option>
                    ))}
                </select>
              </Field>
            )}
            <Field label="Starts on" required error={s.errors.start_date}>
              <input className="input" type="date" value={start} onChange={(e) => setStart(e.target.value)} aria-invalid={!!s.errors.start_date} />
            </Field>
            <Field label="Ends on" error={s.errors.end_date}>
              <input className="input" type="date" min={start || undefined} value={end} onChange={(e) => setEnd(e.target.value)} aria-invalid={!!s.errors.end_date} />
            </Field>
            <Field label="Manager" error={s.errors.manager}>
              <EmployeePicker value={manager} onChange={setManager} label="Manager" empty="Nobody" />
            </Field>
            {internal ? null : (
              <Field label="Bill with" hint="The company's billing item if left empty" error={s.errors.item}>
                <select className="input" value={item} onChange={(e) => setItem(e.target.value)}>
                  <option value="">Default service item</option>
                  {(items.data ?? [])
                    .filter((i) => i.is_active)
                    .map((i) => (
                      <option key={i.id} value={i.sku}>
                        {i.sku} {i.name}
                      </option>
                    ))}
                </select>
              </Field>
            )}
          </div>

          <div className="grid gap-4 sm:grid-cols-3">
            {fixed ? (
              <Field label="Contract value" required error={s.errors.contract_value}>
                <NumInput value={contract} onChange={setContract} places={2} label="Contract value" placeholder="0.00" invalid={!!s.errors.contract_value} />
              </Field>
            ) : null}
            <Field label="Budget hours" error={s.errors.budget_hours}>
              <NumInput value={budgetHours} onChange={setBudgetHours} places={2} label="Budget hours" placeholder="0" invalid={!!s.errors.budget_hours} />
            </Field>
            {pay.salaries ? (
              <Field label="Budget cost" error={s.errors.budget_cost}>
                <NumInput value={budgetCost} onChange={setBudgetCost} places={2} label="Budget cost" placeholder="0.00" invalid={!!s.errors.budget_cost} />
              </Field>
            ) : null}
          </div>

          <div className="space-y-2 border-t border-line pt-4">
            <div className="flex items-baseline justify-between">
              <span className="text-[13px] font-medium text-fg-muted">Team</span>
              {internal ? null : <span className="text-[12px] text-fg-subtle">Bill rates are per hour, before GST</span>}
            </div>
            {members.map((m, i) => (
              <div key={i} className="flex items-center gap-2">
                <div className="min-w-0 flex-1">
                  <EmployeePicker value={m.employee} onChange={(v) => setMember(i, { employee: v })} label={`Team member ${i + 1}`} />
                </div>
                {internal ? null : (
                  <div className="w-32">
                    <NumInput value={m.bill_rate} onChange={(v) => setMember(i, { bill_rate: v })} places={2} label={`Bill rate ${i + 1}`} placeholder="Rate" />
                  </div>
                )}
                <Button variant="ghost" size="sm" onClick={() => setMembers((rows) => rows.filter((_, j) => j !== i))} aria-label="Remove">
                  <Trash2 className="size-3.5" />
                </Button>
              </div>
            ))}
            <Button variant="ghost" size="sm" onClick={() => setMembers((rows) => [...rows, { employee: "", bill_rate: "" }])}>
              <Plus className="size-3.5" /> Add person
            </Button>
          </div>

          <div className="space-y-2 border-t border-line pt-4">
            <div className="flex items-baseline justify-between">
              <span className="text-[13px] font-medium text-fg-muted">Milestones</span>
              {fixed ? (
                <span className="text-[12px] text-fg-subtle">
                  <span className="num">{money(stepTotal)}</span> of <span className="num">{money(contract || 0)}</span>
                </span>
              ) : null}
            </div>
            {milestones.map((m, i) => (
              <div key={i} className="flex items-center gap-2">
                <input className="input min-w-0 flex-1" maxLength={200} aria-label={`Milestone ${i + 1}`} placeholder="Name" value={m.name} onChange={(e) => setStep(i, { name: e.target.value })} />
                <input className="input w-40" type="date" aria-label={`Due date ${i + 1}`} value={m.due_date} onChange={(e) => setStep(i, { due_date: e.target.value })} />
                {fixed ? (
                  <div className="w-32">
                    <NumInput value={m.amount} onChange={(v) => setStep(i, { amount: v })} places={2} label={`Amount ${i + 1}`} placeholder="Amount" />
                  </div>
                ) : null}
                <Button variant="ghost" size="sm" onClick={() => setMilestones((rows) => rows.filter((_, j) => j !== i))} aria-label="Remove">
                  <Trash2 className="size-3.5" />
                </Button>
              </div>
            ))}
            <Button variant="ghost" size="sm" onClick={() => setMilestones((rows) => [...rows, { name: "", due_date: "", amount: "" }])}>
              <Plus className="size-3.5" /> Add milestone
            </Button>
            {fixed ? <p className="text-[12px] text-fg-subtle">Each milestone&apos;s amount becomes ready to bill when it is marked done.</p> : null}
          </div>
          <InlineError>{s.formError}</InlineError>
        </div>
      )}
    </Sheet>
  );
}

/* ------------------------------------------------------------------ log time */

type BillableChoice = "default" | "yes" | "no";

export function LogTimeSheet({ open, onClose, project: preset, onDone }: { open: boolean; onClose: () => void; project?: ProjectDetail; onDone?: () => void }) {
  const toast = useToast();
  const { can } = useSession();
  const s = useSubmit();
  const forOthers = can("proj.decide_time");
  const [code, setCode] = useState("");
  const [employee, setEmployee] = useState("");
  const [day, setDay] = useState("");
  const [hrs, setHrs] = useState("");
  const [task, setTask] = useState("");
  const [billable, setBillable] = useState<BillableChoice>("default");

  const projects = useApi(open && !preset ? () => listProjects({ status: "active" }) : null, [open, preset]);
  const chosen = useApi(open && !preset && forOthers && code ? () => getProject(code) : null, [open, preset, forOthers, code]);
  const project = preset ?? chosen.data;
  const billing = preset?.billing ?? projects.data?.find((p) => p.code === code)?.billing;

  useEffect(() => {
    if (!open) return;
    setCode(preset?.code ?? "");
    setEmployee("");
    setDay(isoDay());
    setHrs("");
    setTask("");
    setBillable("default");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, preset?.code]);

  const today = isoDay();
  const why = !code ? "Choose the project" : !day ? "Enter the day" : day > today ? "Time can't be logged for a future day" : !positive(hrs) ? "Enter the hours" : Number(hrs) > 24 ? "A day has 24 hours" : null;

  const submit = () =>
    s.run(async () => {
      const out = await logTime({
        code,
        date: day,
        hours: hrs,
        ...(task.trim() ? { task: task.trim() } : {}),
        ...(billable === "default" ? {} : { billable: billable === "yes" }),
        ...(employee ? { employee } : {}),
      });
      onDone?.();
      reportOutcome(toast, out, { title: `${hours(hrs)} logged on ${code}`, body: "It waits for someone to approve it." });
      onClose();
    });

  const team = (project?.members ?? []).filter((m) => m.active);
  const loading = !preset && projects.loading;

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={preset ? `Log time: ${preset.code}` : "Log time"}
      footer={<Footer why={loading ? null : why} onClose={onClose} busy={s.busy} disabled={loading || projOff(projects.error)} onSubmit={submit} label="Log time" />}
    >
      {loading ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : projOff(projects.error) ? (
        <ProjectsOff />
      ) : (
        <div className="space-y-4">
          {preset ? null : (
            <Field label="Project" required error={s.errors.code}>
              <select className="input" value={code} onChange={(e) => setCode(e.target.value)}>
                <option value="">Choose</option>
                {(projects.data ?? []).map((p) => (
                  <option key={p.code} value={p.code}>
                    {p.code} {p.name}
                  </option>
                ))}
              </select>
            </Field>
          )}
          {forOthers ? (
            <Field label="Whose time" error={s.errors.employee}>
              <select className="input" value={employee} onChange={(e) => setEmployee(e.target.value)} disabled={!code}>
                <option value="">Mine</option>
                {team.map((m) => (
                  <option key={m.code} value={m.code}>
                    {m.code} {m.name}
                  </option>
                ))}
              </select>
            </Field>
          ) : null}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Day" required error={s.errors.date}>
              <input className="input" type="date" max={today} value={day} onChange={(e) => setDay(e.target.value)} aria-invalid={!!s.errors.date} />
            </Field>
            <Field label="Hours" required error={s.errors.hours}>
              <NumInput value={hrs} onChange={setHrs} places={2} label="Hours" placeholder="0" invalid={!!s.errors.hours} />
            </Field>
          </div>
          <Field label="Task" error={s.errors.task}>
            <input className="input" maxLength={200} value={task} onChange={(e) => setTask(e.target.value)} />
          </Field>
          {billing === "internal" ? null : (
            <Field label="Billable" error={s.errors.billable}>
              <select className="input" value={billable} onChange={(e) => setBillable(e.target.value as BillableChoice)}>
                <option value="default">{billing === "time_material" ? "Billable, as the project bills time" : billing === "fixed" ? "Not billable, as the project bills milestones" : "As the project bills"}</option>
                <option value="yes">Billable</option>
                <option value="no">Not billable</option>
              </select>
            </Field>
          )}
          <p className="text-[12px] text-fg-subtle">Logged time waits for someone else to approve it before it can be billed.</p>
          <InlineError>{s.formError}</InlineError>
        </div>
      )}
    </Sheet>
  );
}

/* ------------------------------------------------------------------ approve and reject time */

/** Approve or reject submitted entries; a rejection asks for a note. */
export function TimeActions({ entries, onDone, size = "sm", label }: { entries: TimeEntry[]; onDone?: () => void; size?: "sm" | "md"; label?: string }) {
  const toast = useToast();
  const { can } = useSession();
  const [busy, setBusy] = useState(false);
  const [rejecting, setRejecting] = useState(false);
  const waiting = entries.filter((e) => e.status === "submitted");
  if (!waiting.length || !can("proj.decide_time")) return null;
  const total = waiting.reduce((t, e) => t + Number(e.hours), 0);

  const approve = async () => {
    setBusy(true);
    try {
      const out = await decideTime({ entry_ids: waiting.map((e) => e.id), approve: true, note: "" });
      reportOutcome(toast, out, {
        title: waiting.length === 1 ? `${hours(total)} approved` : `${waiting.length} entries approved`,
        body: out.result?.note ? `Note: ${out.result.note}.` : waiting.length === 1 ? undefined : `${hours(total)} in all.`,
      });
      onDone?.();
    } catch (e) {
      toast.error("Couldn't approve the time", e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <span className="inline-flex items-center justify-end gap-1">
      <Button size={size} variant="ghost" onClick={() => setRejecting(true)} disabled={busy}>
        <X className="size-3.5" /> Reject{label ? ` ${label}` : ""}
      </Button>
      <Button size={size} loading={busy} disabled={busy} onClick={approve}>
        <Check className="size-3.5" /> Approve{label ? ` ${label}` : ""}
      </Button>
      <RejectTimeSheet open={rejecting} onClose={() => setRejecting(false)} entries={waiting} onDone={onDone} />
    </span>
  );
}

export function RejectTimeSheet({ open, onClose, entries, onDone }: { open: boolean; onClose: () => void; entries: TimeEntry[]; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [note, setNote] = useState("");

  useEffect(() => {
    if (!open) return;
    setNote("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const total = entries.reduce((t, e) => t + Number(e.hours), 0);
  const one = entries.length === 1 ? entries[0] : null;
  const submit = () =>
    s.run(async () => {
      const out = await decideTime({ entry_ids: entries.map((e) => e.id), approve: false, note: note.trim() });
      onDone?.();
      reportOutcome(toast, out, { title: one ? `${hours(total)} rejected` : `${entries.length} entries rejected` });
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={one ? `Reject time: ${one.employee?.name ?? "entry"}` : `Reject ${entries.length} entries`}
      footer={<Footer why={note.trim() ? null : "Say why"} onClose={onClose} busy={s.busy} onSubmit={submit} label="Reject" variant="danger" />}
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          {one ? (
            <>
              {hours(one.hours)} on {date(one.date)}
              {one.project ? ` for ${one.project.code}` : ""}
              {one.task ? `, ${one.task}` : ""}.
            </>
          ) : (
            <>{hours(total)} in all.</>
          )}
        </p>
        <Field label="Note" required hint="Shown with the decision" error={s.errors.note}>
          <input className="input" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} aria-invalid={!!s.errors.note} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ milestones */

export function CompleteMilestoneButton({ project, milestone: m, onDone }: { project: ProjectDetail; milestone: ProjectMilestone; onDone?: () => void }) {
  const toast = useToast();
  const { can } = useSession();
  const [busy, setBusy] = useState(false);
  if (m.status !== "open" || !OPEN.includes(project.status) || !can("proj.complete_milestone")) return null;

  const run = async () => {
    setBusy(true);
    try {
      const out = await completeMilestone({ milestone_id: m.id });
      reportOutcome(toast, out, {
        title: `${m.name} done`,
        body: out.result?.ready_to_bill ? `${money(m.amount)} is ready to bill.` : undefined,
      });
      onDone?.();
    } catch (e) {
      toast.error(`Couldn't mark ${m.name} done`, e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Button size="sm" loading={busy} onClick={run}>
      <Check className="size-3.5" /> Mark done
    </Button>
  );
}

/* ------------------------------------------------------------------ record expense */

export function RecordExpenseSheet({ open, onClose, project: p, onDone }: { open: boolean; onClose: () => void; project: ProjectDetail; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const internal = p.billing === "internal";
  const [day, setDay] = useState("");
  const [description, setDescription] = useState("");
  const [amount, setAmount] = useState("");
  const [billable, setBillable] = useState(true);
  const [paidFrom, setPaidFrom] = useState<"bank" | "cash">("bank");
  const [reference, setReference] = useState("");

  useEffect(() => {
    if (!open) return;
    setDay(isoDay());
    setDescription("");
    setAmount("");
    setBillable(!internal);
    setPaidFrom("bank");
    setReference("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const today = isoDay();
  const why = !day ? "Enter the date" : day > today ? "An expense can't be dated in the future" : description.trim().length < 2 ? "Say what it was for" : !positive(amount) ? "Enter the amount" : null;

  const submit = () =>
    s.run(async () => {
      const out = await recordProjectExpense({
        code: p.code,
        date: day,
        description: description.trim(),
        amount,
        billable: internal ? false : billable,
        paid_from: paidFrom,
        ...(reference.trim() ? { reference: reference.trim() } : {}),
      });
      onDone?.();
      const r = out.result;
      reportOutcome(toast, out, {
        title: `${money(amount)} recorded on ${p.code}`,
        body: r?.journal_entry ? `Posted as ${r.journal_entry}.` : undefined,
      });
      onClose();
    });

  return (
    <Sheet open={open} onClose={onClose} title={`Record expense: ${p.code}`} footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Record expense" />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">Money already paid for the project. It posts to project expenses against the bank or cash account.</p>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Date" required error={s.errors.date}>
            <input className="input" type="date" max={today} value={day} onChange={(e) => setDay(e.target.value)} aria-invalid={!!s.errors.date} />
          </Field>
          <Field label="Amount" required error={s.errors.amount}>
            <NumInput value={amount} onChange={setAmount} places={2} label="Amount" placeholder="0.00" invalid={!!s.errors.amount} />
          </Field>
        </div>
        <Field label="Description" required error={s.errors.description}>
          <input className="input" maxLength={300} placeholder="Travel to site" value={description} onChange={(e) => setDescription(e.target.value)} aria-invalid={!!s.errors.description} />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Paid from" error={s.errors.paid_from}>
            <select className="input" value={paidFrom} onChange={(e) => setPaidFrom(e.target.value as "bank" | "cash")}>
              <option value="bank">Bank</option>
              <option value="cash">Cash</option>
            </select>
          </Field>
          <Field label="Reference" error={s.errors.reference}>
            <input className="input" maxLength={80} value={reference} onChange={(e) => setReference(e.target.value)} />
          </Field>
        </div>
        {internal ? null : (
          <label className="flex items-start gap-2 text-[13px]">
            <input type="checkbox" className="mt-0.5 accent-[var(--accent)]" checked={billable} onChange={(e) => setBillable(e.target.checked)} />
            <span>
              Bill it to the customer
              <span className="block text-[12px] text-fg-subtle">Billed at cost on the next project invoice.</span>
            </span>
          </label>
        )}
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ set status */

const NEXT: Record<ProjectStatus, ProjectStatus[]> = {
  active: ["on_hold", "completed", "cancelled"],
  on_hold: ["active", "completed", "cancelled"],
  completed: ["active"],
  cancelled: ["active"],
};

const STATUS_HINT: Record<ProjectStatus, string> = {
  active: "Time can be logged and billed again.",
  on_hold: "Nobody can log time until it is resumed.",
  completed: "Needs every hour approved and everything billed or written off.",
  cancelled: "Only when nothing has been billed yet.",
};

export function SetStatusSheet({ open, onClose, project: p, onDone }: { open: boolean; onClose: () => void; project: ProjectDetail; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const choices = NEXT[p.status] ?? [];
  const [status, setStatus] = useState<ProjectStatus | "">("");
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (!open) return;
    setStatus(choices[0] ?? "");
    setReason("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, p.status]);

  const why = !status ? "Choose the new status" : null;
  const submit = () =>
    s.run(async () => {
      if (!status) return;
      const out = await setProjectStatus({ code: p.code, status, reason: reason.trim() });
      onDone?.();
      reportOutcome(toast, out, { title: `${p.code} is now ${PROJECT_STATUS[status].label.toLowerCase()}` });
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Change status: ${p.code}`}
      footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Change status" variant={status === "cancelled" ? "danger" : "primary"} />}
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          {p.name} is {PROJECT_STATUS[p.status]?.label.toLowerCase() ?? p.status}.
        </p>
        <Field label="New status" required error={s.errors.status} hint={status ? STATUS_HINT[status] : undefined}>
          <select className="input" value={status} onChange={(e) => setStatus(e.target.value as ProjectStatus)}>
            {choices.map((c) => (
              <option key={c} value={c}>
                {PROJECT_STATUS[c].label}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Reason" error={s.errors.reason}>
          <input className="input" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ draft invoice */

export function DraftInvoiceSheet({ open, onClose, project: p, onDone }: { open: boolean; onClose: () => void; project: ProjectDetail; onDone?: () => void }) {
  const toast = useToast();
  const router = useRouter();
  const s = useSubmit();
  const [upto, setUpto] = useState("");
  const r = p.ready_to_bill;

  useEffect(() => {
    if (!open) return;
    setUpto("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const submit = () =>
    s.run(async () => {
      const out = await createProjectInvoice({ code: p.code, ...(upto ? { upto } : {}) });
      onDone?.();
      const inv = out.result;
      const ran = reportOutcome(toast, out, {
        title: inv?.number ? `Draft invoice ${inv.number} for ${p.code}` : `Draft invoice for ${p.code}`,
        body: inv?.before_gst ? `${money(inv.before_gst)} before GST. Nothing posts until it is submitted.` : undefined,
      });
      onClose();
      if (ran && inv?.id) router.push(invoiceHref(inv.id));
    });

  return (
    <Sheet open={open} onClose={onClose} title={`Draft invoice: ${p.code}`} footer={<Footer onClose={onClose} busy={s.busy} onSubmit={submit} label="Draft invoice" />}>
      <div className="space-y-4">
        <div className="space-y-1.5 text-[13px]">
          <FigureRow label="Approved time" hint={hours(r.hours)} value={money(r.time)} muted />
          <FigureRow label="Finished milestones" value={money(r.milestones)} muted />
          <FigureRow label="Billable expenses" value={money(r.expenses)} muted />
          <div className="border-t border-line pt-1.5">
            <FigureRow label="Ready to bill" value={money(r.total)} strong />
          </div>
        </div>
        <Field label="Time up to" hint="Leave empty to bill all approved time" error={s.errors.upto}>
          <input className="input sm:w-[180px]" type="date" value={upto} onChange={(e) => setUpto(e.target.value)} />
        </Field>
        <p className="text-[12px] text-fg-subtle">This saves a draft GST invoice. Nothing is posted or sent until it is submitted.</p>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}
