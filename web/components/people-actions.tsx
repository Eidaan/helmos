"use client";

import { Ban, Check, X } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import {
  ApiError,
  cancelLeave,
  cancelPayrollRun,
  createEmployee,
  createPayrollRun,
  decideLeave,
  exitEmployee,
  getCostCentres,
  getEmployee,
  listEmployees,
  listLeave,
  payPayrollRun,
  payStatutory,
  requestLeave,
  setSalary,
  submitPayrollRun,
} from "@/lib/api";
import { addDays, date, GST_STATES, isoDay, money, monthEnd, monthLabel, monthStart, previousMonthEnd, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { EmployeeDetail, LeaveEntry, PayrollRunSummary, SalaryIn, StatutoryDue } from "@/lib/types";
import { reportOutcome } from "./books";
import { Note } from "./books-actions";
import { Footer, isNum, NumInput, positive, useSubmit } from "./make-actions";
import { ChangePct, days, employeeHref, hrOff, HrOff, leaveDates, runHref, usePay } from "./people";
import { useToast } from "./toast";
import { CostCentreSelect } from "./hr-actions";
import { MoreDetails } from "./master-actions";
import { Button, Field, InlineError, Sheet, Spinner } from "./ui";

/* ------------------------------------------------------------------ small helpers */

const EMP_CODE = /^[A-Za-z0-9][A-Za-z0-9_-]{0,19}$/;
const PAN_RE = /^[A-Z]{5}[0-9]{4}[A-Z]$/;
const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

/** The month whose payroll is the one to work on now: last month until the 20th, this month after. */
export function dueMonth(today: string = isoDay()): string {
  return Number(today.slice(8, 10)) < 20 ? monthStart(previousMonthEnd(today)) : monthStart(today);
}

const emptySalary = (): SalaryIn => ({ basic: "", hra: "", special: "", other: "" });
const salaryTotal = (s: SalaryIn) => ["basic", "hra", "special", "other"].reduce((t, k) => t + (isNum(s[k as keyof SalaryIn]) ? Number(s[k as keyof SalaryIn]) : 0), 0);
const salaryOut = (s: SalaryIn): SalaryIn => ({
  basic: s.basic.trim(),
  hra: s.hra.trim() || "0",
  special: s.special.trim() || "0",
  other: s.other.trim() || "0",
});

function salaryWhy(s: SalaryIn): string | null {
  if (!positive(s.basic)) return "Enter the monthly basic";
  for (const k of ["hra", "special", "other"] as const) if (s[k] && !isNum(s[k])) return "Amounts are in rupees";
  return null;
}

function SalaryFields({ value, onChange, errors, prefix }: { value: SalaryIn; onChange: (v: SalaryIn) => void; errors: Record<string, string>; prefix?: string }) {
  const err = (k: string) => errors[prefix ? `${prefix}.${k}` : k];
  const set = (k: keyof SalaryIn) => (v: string) => onChange({ ...value, [k]: v });
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Field label="Basic" required error={err("basic")}>
          <NumInput value={value.basic} onChange={set("basic")} places={2} label="Basic" placeholder="0.00" invalid={!!err("basic")} />
        </Field>
        <Field label="HRA" error={err("hra")}>
          <NumInput value={value.hra} onChange={set("hra")} places={2} label="House rent allowance" placeholder="0.00" invalid={!!err("hra")} />
        </Field>
        <Field label="Special" error={err("special")}>
          <NumInput value={value.special} onChange={set("special")} places={2} label="Special allowance" placeholder="0.00" invalid={!!err("special")} />
        </Field>
        <Field label="Other" error={err("other")}>
          <NumInput value={value.other} onChange={set("other")} places={2} label="Other allowances" placeholder="0.00" invalid={!!err("other")} />
        </Field>
      </div>
      <div className="flex items-baseline justify-between text-[13px]">
        <span className="text-fg-muted">Monthly gross</span>
        <span className="num font-medium">{money(salaryTotal(value))}</span>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ add employee */

export function NewEmployeeSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const toast = useToast();
  const router = useRouter();
  const pay = usePay();
  const s = useSubmit();
  const people = useApi(open ? () => listEmployees({ status: "active" }) : null, [open]);
  const centres = useApi(open ? () => getCostCentres() : null, [open]);

  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [email, setEmail] = useState("");
  const [department, setDepartment] = useState("");
  const [costCentre, setCostCentre] = useState("");
  const [designation, setDesignation] = useState("");
  const [manager, setManager] = useState("");
  const [joined, setJoined] = useState("");
  const [state, setState] = useState("");
  const [gender, setGender] = useState("");
  const [pan, setPan] = useState("");
  const [uan, setUan] = useState("");
  const [esic, setEsic] = useState("");
  const [pf, setPf] = useState(true);
  const [esi, setEsi] = useState(true);
  const [withSalary, setWithSalary] = useState(false);
  const [salary, setSalaryIn] = useState<SalaryIn>(emptySalary());

  useEffect(() => {
    if (!open) return;
    setName("");
    setCode("");
    setEmail("");
    setDepartment("");
    setCostCentre("");
    setDesignation("");
    setManager("");
    setJoined(isoDay());
    setState("");
    setGender("");
    setPan("");
    setUan("");
    setEsic("");
    setPf(true);
    setEsi(true);
    setWithSalary(false);
    setSalaryIn(emptySalary());
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const departments = useMemo(() => [...new Set((people.data ?? []).map((p) => p.department).filter(Boolean))].sort(), [people.data]);

  const why = useMemo((): string | null => {
    if (name.trim().length < 2) return "Enter their name";
    if (code && !EMP_CODE.test(code)) return "Codes use letters, digits, _ and - only";
    if (email && !EMAIL_RE.test(email.trim())) return "Check the email address";
    if (!joined) return "Enter the joining date";
    if (pan && !PAN_RE.test(pan)) return "A PAN looks like ABCDE1234F";
    if (uan && !/^\d{12}$/.test(uan)) return "A UAN has 12 digits";
    if (esic && !/^\d{10,17}$/.test(esic)) return "An ESIC number has 10 to 17 digits";
    if (withSalary) return salaryWhy(salary);
    return null;
  }, [name, code, email, joined, pan, uan, esic, withSalary, salary]);

  const submit = () =>
    s.run(async () => {
      const out = await createEmployee({
        name: name.trim(),
        ...(code ? { code } : {}),
        ...(email.trim() ? { email: email.trim() } : {}),
        department: department.trim(),
        ...(costCentre ? { cost_centre: costCentre } : {}),
        designation: designation.trim(),
        ...(manager ? { manager_code: manager } : {}),
        join_date: joined,
        ...(state ? { state_code: state } : {}),
        ...(gender ? { gender: gender as "female" | "male" | "other" } : {}),
        ...(pan ? { pan } : {}),
        ...(uan ? { uan } : {}),
        ...(esic ? { esic_no: esic } : {}),
        pf_member: pf,
        esi_member: esi,
        ...(withSalary ? { salary: salaryOut(salary) } : {}),
      });
      const r = out.result;
      const ran = reportOutcome(toast, out, {
        title: r?.code ? `${r.name} added as ${r.code}` : "Employee added",
        body: withSalary ? undefined : "Set a salary before their first payroll.",
      });
      onClose();
      if (ran && r?.code) router.push(employeeHref(r.code));
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="Add employee"
      width="max-w-2xl"
      footer={<Footer why={people.loading ? null : why} onClose={onClose} busy={s.busy} disabled={people.loading || hrOff(people.error)} onSubmit={submit} label="Add employee" />}
    >
      {people.loading ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : hrOff(people.error) ? (
        <HrOff />
      ) : (
        <div className="space-y-5">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Name" required error={s.errors.name}>
              <input className="input" maxLength={120} value={name} onChange={(e) => setName(e.target.value)} aria-invalid={!!s.errors.name} />
            </Field>
            <Field label="Joined on" required error={s.errors.join_date}>
              <input className="input" type="date" value={joined} onChange={(e) => setJoined(e.target.value)} aria-invalid={!!s.errors.join_date} />
            </Field>
            <Field label="Designation" error={s.errors.designation}>
              <input className="input" maxLength={80} value={designation} onChange={(e) => setDesignation(e.target.value)} />
            </Field>
            <Field label="Department" error={s.errors.department}>
              <input className="input" maxLength={80} list="hr-departments" value={department} onChange={(e) => setDepartment(e.target.value)} />
              <datalist id="hr-departments">
                {departments.map((d) => (
                  <option key={d} value={d} />
                ))}
              </datalist>
            </Field>
            <Field label="Work email" error={s.errors.email}>
              <input className="input" type="email" maxLength={200} value={email} onChange={(e) => setEmail(e.target.value)} aria-invalid={!!s.errors.email} />
            </Field>
            <Field label="Works in" hint="Sets professional tax" error={s.errors.state_code}>
              <select className="input" value={state} onChange={(e) => setState(e.target.value)}>
                <option value="">The company&apos;s state</option>
                {Object.entries(GST_STATES).map(([c, n]) => (
                  <option key={c} value={c}>
                    {n}
                  </option>
                ))}
              </select>
            </Field>
          </div>

          <MoreDetails label="Reporting and code" open={!!(s.errors.code || s.errors.manager_code || s.errors.cost_centre)}>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Reports to" error={s.errors.manager_code}>
                <select className="input" value={manager} onChange={(e) => setManager(e.target.value)}>
                  <option value="">Nobody</option>
                  {(people.data ?? []).map((p) => (
                    <option key={p.code} value={p.code}>
                      {p.code} {p.name}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Code" hint="Numbered for you if left empty" error={s.errors.code}>
                <input className="input font-mono" maxLength={20} value={code} onChange={(e) => setCode(e.target.value.replace(/\s+/g, ""))} aria-invalid={!!s.errors.code} />
              </Field>
              {centres.data?.enabled ? (
                <Field label="Cost centre" hint="Where their pay is charged" error={s.errors.cost_centre}>
                  <CostCentreSelect centres={centres.data.rows} value={costCentre} onChange={setCostCentre} />
                </Field>
              ) : null}
            </div>
          </MoreDetails>

          <MoreDetails label="PF, ESI and ID numbers" open={!!(s.errors.pan || s.errors.uan || s.errors.esic_no)}>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Gender" error={s.errors.gender}>
                <select className="input" value={gender} onChange={(e) => setGender(e.target.value)}>
                  <option value="">Not given</option>
                  <option value="female">Female</option>
                  <option value="male">Male</option>
                  <option value="other">Other</option>
                </select>
              </Field>
              <Field label="PAN" error={s.errors.pan}>
                <input className="input font-mono" maxLength={10} value={pan} onChange={(e) => setPan(e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, ""))} aria-invalid={!!s.errors.pan} />
              </Field>
              <Field label="UAN" error={s.errors.uan}>
                <input className="input font-mono" inputMode="numeric" maxLength={12} value={uan} onChange={(e) => setUan(e.target.value.replace(/\D/g, ""))} aria-invalid={!!s.errors.uan} />
              </Field>
              <Field label="ESIC number" error={s.errors.esic_no}>
                <input className="input font-mono" inputMode="numeric" maxLength={17} value={esic} onChange={(e) => setEsic(e.target.value.replace(/\D/g, ""))} aria-invalid={!!s.errors.esic_no} />
              </Field>
            </div>
            <div className="flex flex-wrap gap-x-5 gap-y-1 text-[13px]">
              <label className="inline-flex items-center gap-1.5">
                <input type="checkbox" className="accent-[var(--accent)]" checked={pf} onChange={(e) => setPf(e.target.checked)} />
                PF member
              </label>
              <label className="inline-flex items-center gap-1.5">
                <input type="checkbox" className="accent-[var(--accent)]" checked={esi} onChange={(e) => setEsi(e.target.checked)} />
                ESI member
                <span className="text-[12px] text-fg-subtle">when their pay is within the ESI limit</span>
              </label>
            </div>
          </MoreDetails>

          {pay.salaries ? (
            <div className="space-y-3 border-t border-line pt-4">
              <label className="flex items-start gap-2 text-[13px]">
                <input type="checkbox" className="mt-0.5 accent-[var(--accent)]" checked={withSalary} onChange={(e) => setWithSalary(e.target.checked)} />
                <span>
                  Set a starting salary
                  <span className="block text-[12px] text-fg-subtle">Monthly amounts from the joining date. You can set it later from their page.</span>
                </span>
              </label>
              {withSalary ? <SalaryFields value={salary} onChange={setSalaryIn} errors={s.errors} prefix="salary" /> : null}
            </div>
          ) : null}
          <InlineError>{s.formError}</InlineError>
        </div>
      )}
    </Sheet>
  );
}

/* ------------------------------------------------------------------ set salary */

export function SetSalarySheet({ open, onClose, employee: e, onDone }: { open: boolean; onClose: () => void; employee: EmployeeDetail; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const current = e.salary_history?.[0] ?? null;
  const [month, setMonth] = useState("");
  const [salary, setSalaryIn] = useState<SalaryIn>(emptySalary());
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (!open) return;
    setMonth((current ? monthStart(isoDay()) : monthStart(e.join_date)).slice(0, 7));
    setSalaryIn(current ? { basic: String(toNumber(current.basic)), hra: String(toNumber(current.hra)), special: String(toNumber(current.special)), other: String(toNumber(current.other)) } : emptySalary());
    setReason(current ? "" : "Starting salary");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const gross = salaryTotal(salary);
  const prev = current ? toNumber(current.gross) : 0;
  const change = prev ? ((gross - prev) / prev) * 100 : null;
  const why = (!month ? "Choose the month it starts" : null) ?? salaryWhy(salary) ?? (reason.trim().length < 3 ? "Say why" : null);

  const submit = () =>
    s.run(async () => {
      const out = await setSalary({ code: e.code, effective_from: `${month}-01`, reason: reason.trim(), ...salaryOut(salary) });
      onDone?.();
      reportOutcome(toast, out, {
        title: `Salary set for ${e.name}`,
        body: `${money(gross)} a month from ${monthLabel(month)}.`,
      });
      onClose();
    });

  return (
    <Sheet open={open} onClose={onClose} title={`Set salary: ${e.name}`} footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Set salary" />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          {current ? (
            <>
              Today it is <span className="num text-fg">{money(current.gross)}</span> a month, from {monthLabel(current.effective_from)}. A new salary starts on the first of a month; payrolls already posted keep the old one.
            </>
          ) : (
            "Monthly amounts. Basic drives PF; the total is the monthly gross."
          )}
        </p>
        <Field label="Starts from" required error={s.errors.effective_from}>
          <input className="input sm:w-[180px]" type="month" min={e.join_date.slice(0, 7)} value={month} onChange={(ev) => setMonth(ev.target.value)} aria-invalid={!!s.errors.effective_from} />
        </Field>
        <SalaryFields value={salary} onChange={setSalaryIn} errors={s.errors} />
        {change !== null && Number.isFinite(change) && gross > 0 ? (
          <div className="flex items-baseline justify-between text-[13px]">
            <span className="text-fg-muted">Change</span>
            <ChangePct value={change.toFixed(1)} />
          </div>
        ) : null}
        <Field label="Reason" required error={s.errors.reason}>
          <input className="input" maxLength={500} placeholder={current ? "Annual revision" : "Starting salary"} value={reason} onChange={(ev) => setReason(ev.target.value)} aria-invalid={!!s.errors.reason} />
        </Field>
        <p className="text-[12px] text-fg-subtle">A large raise may wait for approval.</p>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ record exit */

export function ExitEmployeeSheet({ open, onClose, employee: e, onDone }: { open: boolean; onClose: () => void; employee: EmployeeDetail; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [day, setDay] = useState("");
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (!open) return;
    setDay(isoDay());
    setReason("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const why = !day ? "Enter the last working day" : day < e.join_date ? "They can't leave before they joined" : reason.trim().length < 3 ? "Say why they are leaving" : null;

  const submit = () =>
    s.run(async () => {
      const out = await exitEmployee({ code: e.code, exit_date: day, reason: reason.trim() });
      onDone?.();
      reportOutcome(toast, out, { title: `${e.name} leaves on ${date(day)}`, body: "Their last payroll is prorated to that day." });
      onClose();
    });

  return (
    <Sheet open={open} onClose={onClose} title={`Record exit: ${e.name}`} footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Record exit" variant="danger" />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">They stay on record. Their last payroll is prorated to the leaving date, and leave after it is no longer allowed.</p>
        <Field label="Last working day" required error={s.errors.exit_date}>
          <input className="input sm:w-[180px]" type="date" min={e.join_date} value={day} onChange={(ev) => setDay(ev.target.value)} aria-invalid={!!s.errors.exit_date} />
        </Field>
        <Field label="Reason" required error={s.errors.reason}>
          <input className="input" maxLength={500} placeholder="Resigned" value={reason} onChange={(ev) => setReason(ev.target.value)} aria-invalid={!!s.errors.reason} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ request leave */

export function RequestLeaveSheet({ open, onClose, code: preset, onDone }: { open: boolean; onClose: () => void; code?: string; onDone?: () => void }) {
  const toast = useToast();
  const { can } = useSession();
  const s = useSubmit();
  const [code, setCode] = useState("");
  const [kind, setKind] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [half, setHalf] = useState(false);
  const [reason, setReason] = useState("");

  const people = useApi(open && !preset ? () => listEmployees({ status: "active" }) : null, [open, preset]);
  const person = useApi(open && code ? () => getEmployee(code) : null, [open, code]);
  // Unpaid kinds have no balance, so they only show up on past requests.
  const seen = useApi(open && can("read:hr.leave") ? () => listLeave() : null, [open]);

  useEffect(() => {
    if (!open) return;
    setCode(preset ?? "");
    setKind("");
    setFrom("");
    setTo("");
    setHalf(false);
    setReason("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, preset]);

  const kinds = useMemo(() => {
    const m = new Map<string, { label: string; paid: boolean; left?: number }>();
    for (const [k, b] of Object.entries(person.data?.leave_balances ?? {})) m.set(k, { label: b.label, paid: b.paid, left: toNumber(b.left) - toNumber(b.pending) });
    for (const l of seen.data ?? []) if (!m.has(l.kind)) m.set(l.kind, { label: l.label, paid: l.paid });
    return [...m.entries()].map(([k, v]) => ({ kind: k, ...v }));
  }, [person.data, seen.data]);
  const chosen = kinds.find((k) => k.kind === kind);

  useEffect(() => {
    if (from && (!to || to < from)) setTo(from);
    if (from !== to) setHalf(false);
  }, [from, to]);

  const why = !code ? "Choose who is taking leave" : !kind ? "Choose the kind of leave" : !from || !to ? "Enter the dates" : to < from ? "The leave ends before it starts" : null;

  const submit = () =>
    s.run(async () => {
      const out = await requestLeave({ code, kind, from_date: from, to_date: to, half_day: half, reason: reason.trim() });
      onDone?.();
      const who = person.data?.name ?? code;
      reportOutcome(toast, out, {
        title: `Leave requested for ${who}`,
        body: out.result?.days ? `${days(out.result.days)} of ${chosen?.label.toLowerCase() ?? kind}, waiting for a decision.` : undefined,
      });
      onClose();
    });

  const loading = people.loading;

  return (
    <Sheet open={open} onClose={onClose} title="Request leave" footer={<Footer why={loading ? null : why} onClose={onClose} busy={s.busy} disabled={loading} onSubmit={submit} label="Request leave" />}>
      {loading ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : hrOff(people.error) ? (
        <HrOff />
      ) : (
        <div className="space-y-4">
          {preset ? null : (
            <Field label="Employee" required error={s.errors.code}>
              <select
                className="input"
                value={code}
                onChange={(e) => {
                  setCode(e.target.value);
                  setKind("");
                }}
              >
                <option value="">Choose a person</option>
                {(people.data ?? []).map((p) => (
                  <option key={p.code} value={p.code}>
                    {p.code} {p.name}
                  </option>
                ))}
              </select>
            </Field>
          )}
          <Field
            label="Kind"
            required
            error={s.errors.kind}
            hint={chosen?.paid && chosen.left !== undefined ? `${days(chosen.left)} left after pending requests` : chosen && !chosen.paid ? "Unpaid: it reduces pay for the month" : undefined}
          >
            <select className="input" value={kind} onChange={(e) => setKind(e.target.value)} disabled={!code || person.loading}>
              <option value="">{person.loading ? "Loading" : "Choose a kind"}</option>
              {kinds.map((k) => (
                <option key={k.kind} value={k.kind}>
                  {k.label}
                </option>
              ))}
            </select>
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="From" required error={s.errors.from_date}>
              <input className="input" type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
            </Field>
            <Field label="To" required error={s.errors.to_date}>
              <input className="input" type="date" min={from || undefined} value={to} onChange={(e) => setTo(e.target.value)} />
            </Field>
          </div>
          {from && from === to ? (
            <label className="inline-flex items-center gap-1.5 text-[13px]">
              <input type="checkbox" className="accent-[var(--accent)]" checked={half} onChange={(e) => setHalf(e.target.checked)} />
              Half day
            </label>
          ) : null}
          <Field label="Reason" error={s.errors.reason}>
            <input className="input" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
          </Field>
          <InlineError>{person.error && !hrOff(person.error) ? person.error.friendly : null}</InlineError>
          <InlineError>{s.formError}</InlineError>
        </div>
      )}
    </Sheet>
  );
}

/* ------------------------------------------------------------------ decide and cancel leave */

export function RejectLeaveSheet({ open, onClose, leave, onDone }: { open: boolean; onClose: () => void; leave: LeaveEntry | null; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [note, setNote] = useState("");

  useEffect(() => {
    if (!open) return;
    setNote("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, leave?.id]);

  if (!leave) return null;
  const submit = () =>
    s.run(async () => {
      const out = await decideLeave({ leave_id: leave.id, approve: false, note: note.trim() });
      onDone?.();
      reportOutcome(toast, out, { title: `Leave for ${leave.employee.name} rejected` });
      onClose();
    });

  return (
    <Sheet open={open} onClose={onClose} title={`Reject leave: ${leave.employee.name}`} footer={<Footer onClose={onClose} busy={s.busy} onSubmit={submit} label="Reject" variant="danger" />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          {days(leave.days)} of {leave.label.toLowerCase()}, {leaveDates(leave.from_date, leave.to_date, leave.half_day)}.{leave.reason ? ` ${leave.reason}` : ""}
        </p>
        <Field label="Note" hint="Shown with the decision" error={s.errors.note}>
          <input className="input" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/** Approve, reject or withdraw a leave request, as the person's role allows. */
export function LeaveActions({ leave: l, onDone }: { leave: LeaveEntry; onDone?: () => void }) {
  const toast = useToast();
  const { can } = useSession();
  const [busy, setBusy] = useState<"approve" | "cancel" | null>(null);
  const [rejecting, setRejecting] = useState(false);
  const canDecide = l.status === "requested" && can("hr.decide_leave");
  const canCancel = (l.status === "requested" || l.status === "approved") && can("hr.cancel_leave");

  const approve = async () => {
    setBusy("approve");
    try {
      const out = await decideLeave({ leave_id: l.id, approve: true, note: "" });
      reportOutcome(toast, out, { title: `Leave for ${l.employee.name} approved`, body: `${days(l.days)} of ${l.label.toLowerCase()}.` });
      onDone?.();
    } catch (e) {
      toast.error(`Couldn't approve leave for ${l.employee.name}`, e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setBusy(null);
    }
  };

  const cancel = async () => {
    setBusy("cancel");
    try {
      const out = await cancelLeave(l.id);
      reportOutcome(toast, out, { title: `Leave for ${l.employee.name} withdrawn` });
      onDone?.();
    } catch (e) {
      toast.error(`Couldn't withdraw leave for ${l.employee.name}`, e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setBusy(null);
    }
  };

  if (!canDecide && !canCancel) return null;
  return (
    <span className="inline-flex items-center justify-end gap-1">
      {canDecide ? (
        <>
          <Button size="sm" variant="ghost" onClick={() => setRejecting(true)} disabled={!!busy}>
            <X className="size-3.5" /> Reject
          </Button>
          <Button size="sm" loading={busy === "approve"} disabled={!!busy} onClick={approve}>
            <Check className="size-3.5" /> Approve
          </Button>
        </>
      ) : canCancel ? (
        <Button size="sm" variant="ghost" loading={busy === "cancel"} onClick={cancel} title="Withdraw this leave">
          <Ban className="size-3.5" /> Withdraw
        </Button>
      ) : null}
      <RejectLeaveSheet open={rejecting} onClose={() => setRejecting(false)} leave={l} onDone={onDone} />
    </span>
  );
}

/* ------------------------------------------------------------------ prepare payroll */

export function PreparePayrollSheet({ open, onClose, month: preset }: { open: boolean; onClose: () => void; month?: string }) {
  const toast = useToast();
  const router = useRouter();
  const s = useSubmit();
  const [month, setMonth] = useState("");
  const [notes, setNotes] = useState("");

  useEffect(() => {
    if (!open) return;
    setMonth((preset ?? dueMonth()).slice(0, 7));
    setNotes("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, preset]);

  const thisMonth = isoDay().slice(0, 7);
  const why = !month ? "Choose a month" : month > thisMonth ? "Payroll can't be prepared for a future month" : null;

  const submit = () =>
    s.run(async () => {
      const out = await createPayrollRun({ period: `${month}-01`, ...(notes.trim() ? { notes: notes.trim() } : {}) });
      const r = out.result;
      const skipped = r?.skipped ?? [];
      const ran = reportOutcome(toast, out, {
        title: r?.number ? `${r.number} prepared for ${monthLabel(month)}` : `Payroll prepared for ${monthLabel(month)}`,
        body:
          [r?.people !== undefined && r.net !== undefined ? `${r.people} ${r.people === 1 ? "person" : "people"}, ${money(r.net)} net.` : "", skipped.length ? `Left out for no salary: ${skipped.map((p) => p.name).join(", ")}.` : ""]
            .filter(Boolean)
            .join(" ") || undefined,
      });
      onClose();
      if (ran && r?.id) router.push(runHref(r.id));
    });

  return (
    <Sheet open={open} onClose={onClose} title="Prepare payroll" footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Prepare draft" />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          Helmos works out each person&apos;s pay for the month from their salary, joining and leaving dates and unpaid leave, with PF, ESI, professional tax and TDS. Running it again on a draft recalculates it.
        </p>
        <Field label="Month" required error={s.errors.period}>
          <input className="input sm:w-[180px]" type="month" max={thisMonth} value={month} onChange={(e) => setMonth(e.target.value)} aria-invalid={!!s.errors.period} />
        </Field>
        <Field label="Notes" error={s.errors.notes}>
          <textarea className="input" rows={2} maxLength={1000} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
        <p className="text-[12px] text-fg-subtle">This saves a draft. Nothing posts to the books until it is submitted.</p>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/** Recalculate a draft in place. */
export function useRecalculate(run: PayrollRunSummary, onDone?: () => void) {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const recalc = async () => {
    setBusy(true);
    try {
      const out = await createPayrollRun({ period: run.period });
      const skipped = out.result?.skipped ?? [];
      reportOutcome(toast, out, {
        title: `${run.number} recalculated`,
        body: out.result?.net !== undefined ? `${money(out.result.net)} net.${skipped.length ? ` Left out for no salary: ${skipped.map((p) => p.name).join(", ")}.` : ""}` : undefined,
      });
      onDone?.();
    } catch (e) {
      toast.error(`Couldn't recalculate ${run.number}`, e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setBusy(false);
    }
  };
  return { busy, recalc };
}

/* ------------------------------------------------------------------ submit, pay, cancel */

export function SubmitPayrollSheet({ open, onClose, run, onDone }: { open: boolean; onClose: () => void; run: PayrollRunSummary; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();

  useEffect(() => {
    if (open) s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const submit = () =>
    s.run(async () => {
      const out = await submitPayrollRun(run.id);
      onDone?.();
      reportOutcome(toast, out, {
        title: `${run.number} posted`,
        body: out.result?.pay_by ? `Pay ${money(run.net)} to staff by ${date(out.result.pay_by)}.` : undefined,
      });
      onClose();
    });

  return (
    <Sheet open={open} onClose={onClose} title={`Submit ${run.number}`} footer={<Footer onClose={onClose} busy={s.busy} onSubmit={submit} label="Post to the books" />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          Posts the {run.month} payroll for {run.people} {run.people === 1 ? "person" : "people"}: the salary cost, and what is owed to staff and to the PF, ESI, professional tax and income tax authorities. It may wait for a finance head to
          approve.
        </p>
        <div className="space-y-1.5 rounded-md border border-line p-3 text-[13px]">
          <div className="flex items-baseline justify-between gap-4">
            <span className="text-fg-muted">Gross</span>
            <span className="num">{money(run.gross)}</span>
          </div>
          <div className="flex items-baseline justify-between gap-4">
            <span className="text-fg-muted">Deductions</span>
            <span className="num">{money(run.deductions)}</span>
          </div>
          <div className="flex items-baseline justify-between gap-4 border-t border-line pt-1.5 font-medium">
            <span>Net to staff</span>
            <span className="num">{money(run.net)}</span>
          </div>
          <div className="flex items-baseline justify-between gap-4 pt-1.5">
            <span className="text-fg-muted">Employer contributions</span>
            <span className="num">{money(run.employer_cost)}</span>
          </div>
        </div>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

export function PayPayrollSheet({ open, onClose, run, onDone }: { open: boolean; onClose: () => void; run: PayrollRunSummary; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [day, setDay] = useState("");
  const earliest = monthEnd(run.period);

  useEffect(() => {
    if (!open) return;
    setDay(isoDay());
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const why = !day ? "Enter the payment date" : day < earliest ? `Salaries for ${run.month} are paid after the month ends` : day > isoDay() ? "The payment date can't be in the future" : null;

  const submit = () =>
    s.run(async () => {
      const out = await payPayrollRun({ run_id: run.id, paid_on: day });
      onDone?.();
      reportOutcome(toast, out, { title: `${run.number} paid`, body: `${money(run.net)} went out to ${run.people} ${run.people === 1 ? "person" : "people"}.` });
      onClose();
    });

  return (
    <Sheet open={open} onClose={onClose} title={`Record paid: ${run.number}`} footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Record paid" />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          Books <span className="num text-fg">{money(run.net)}</span> of net salaries as paid from the bank. Statutory dues are recorded separately, under Statutory.
        </p>
        <Field label="Paid on" required error={s.errors.paid_on}>
          <input className="input sm:w-[180px]" type="date" min={earliest} max={isoDay()} value={day} onChange={(e) => setDay(e.target.value)} aria-invalid={!!s.errors.paid_on} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

export function CancelPayrollSheet({ open, onClose, run, onDone }: { open: boolean; onClose: () => void; run: PayrollRunSummary; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (!open) return;
    setReason("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const submit = () =>
    s.run(async () => {
      const out = await cancelPayrollRun({ run_id: run.id, reason: reason.trim() });
      onDone?.();
      reportOutcome(toast, out, { title: `${run.number} cancelled` });
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Cancel ${run.number}`}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Keep it
          </Button>
          <Button variant="danger" loading={s.busy} disabled={reason.trim().length < 3} onClick={submit}>
            Cancel payroll
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          {run.status === "submitted" ? "Its journal is reversed today. It stays on record, marked as cancelled, and the month can be prepared again." : "Nothing has posted yet. It stays on record, marked as cancelled."}
        </p>
        <Field label="Reason" required error={s.errors.reason}>
          <input className="input" maxLength={500} placeholder="Wrong attendance for the month" value={reason} onChange={(e) => setReason(e.target.value)} aria-invalid={!!s.errors.reason} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ statutory payment */

export function PayStatutorySheet({ open, onClose, due, onDone }: { open: boolean; onClose: () => void; due: StatutoryDue | null; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [amount, setAmount] = useState("");
  const [day, setDay] = useState("");
  const [reference, setReference] = useState("");

  useEffect(() => {
    if (!open || !due) return;
    setAmount(String(toNumber(due.left)));
    setDay(isoDay());
    setReference("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, due?.kind, due?.period]);

  if (!due) return null;
  const left = toNumber(due.left);
  const earliest = monthEnd(due.period);
  const why = !positive(amount)
    ? "Enter the amount paid"
    : Number(amount) > left
      ? `Only ${money(left)} is left to pay`
      : !day
        ? "Enter the payment date"
        : day <= earliest
          ? `Dues for ${due.month} are paid after that month ends`
          : day > isoDay()
            ? "The payment date can't be in the future"
            : null;

  const submit = () =>
    s.run(async () => {
      const out = await payStatutory({ kind: due.kind, period: due.period, amount: amount.trim(), paid_on: day, reference: reference.trim() });
      onDone?.();
      const rest = toNumber(out.result?.left);
      reportOutcome(toast, out, {
        title: `${due.label} for ${due.month} recorded`,
        body: `${money(amount)} paid.${Number.isFinite(rest) && rest > 0 ? ` ${money(rest)} is still due.` : ""}`,
      });
      onClose();
    });

  return (
    <Sheet open={open} onClose={onClose} title={`Record payment: ${due.label}, ${due.month}`} footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Record payment" />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          <span className="num text-fg">{money(due.left)}</span> of <span className="num">{money(due.due)}</span> is left, due by {date(due.due_date)}. The payment is booked from the bank against the payable account.
        </p>
        {due.status === "overdue" ? <Note>This is past its due date. Interest or a late fee may apply; book it as a separate journal.</Note> : null}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Amount" required error={s.errors.amount}>
            <NumInput value={amount} onChange={setAmount} places={2} label="Amount paid" invalid={!!s.errors.amount} />
          </Field>
          <Field label="Paid on" required error={s.errors.paid_on}>
            <input className="input" type="date" min={addDays(earliest, 1)} max={isoDay()} value={day} onChange={(e) => setDay(e.target.value)} aria-invalid={!!s.errors.paid_on} />
          </Field>
        </div>
        <Field label="Reference" hint="Challan or transaction number" error={s.errors.reference}>
          <input className="input font-mono" maxLength={60} value={reference} onChange={(e) => setReference(e.target.value)} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}
