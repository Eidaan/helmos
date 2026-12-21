"use client";

import clsx from "clsx";
import { CheckCircle2, CircleAlert, Lock, Users } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useMemo } from "react";
import type { ApiError } from "@/lib/api";
import { date, humanize, money, qty, toNumber } from "@/lib/format";
import { useSession } from "@/lib/session";
import type { LeaveStatus, PayrollCheck, PayrollRunStatus, StatutoryStatus } from "@/lib/types";
import { Badge, Button, Card, EmptyState, ErrorState, Tabs, type Tone } from "./ui";

/* ------------------------------------------------------------------ permissions */

export const PAY_READ = "read:pay.salaries";
export const STATUTORY_READ = "read:pay.statutory";

/** Whether this person may see salaries and statutory dues. Pay never shows without it. */
export function usePay() {
  const { can } = useSession();
  return { salaries: can(PAY_READ), statutory: can(STATUTORY_READ) };
}

/* ------------------------------------------------------------------ sections */

type PeopleTab = "/people" | "/people/employees" | "/people/leave" | "/people/payroll" | "/people/advances" | "/people/statutory";
const SECTIONS: { value: PeopleTab; label: string; perm: string; group?: string }[] = [
  { value: "/people", label: "Overview", perm: "read:hr.employees" },
  { value: "/people/employees", label: "Employees", perm: "read:hr.employees" },
  { value: "/people/leave", label: "Leave", perm: "read:hr.leave" },
  { value: "/people/payroll", label: "Payroll", perm: PAY_READ, group: "Pay" },
  { value: "/people/advances", label: "Advances and exits", perm: PAY_READ, group: "Pay" },
  { value: "/people/statutory", label: "PF, ESI and tax", perm: STATUTORY_READ, group: "Pay" },
];

export function usePeopleSections() {
  const { can } = useSession();
  return useMemo(() => SECTIONS.filter((s) => can(s.perm)), [can]);
}

/** The tabs under the People header; each is its own page. */
export function PeopleTabs({ className }: { className?: string }) {
  const pathname = usePathname();
  const router = useRouter();
  const sections = usePeopleSections();
  const value: PeopleTab =
    [...SECTIONS]
      .reverse()
      .find((s) => s.value !== "/people" && pathname.startsWith(s.value))?.value ?? "/people";
  return <Tabs variant="line" className={className} value={value} onChange={(v) => router.push(v)} tabs={sections.map(({ value: v, label, group }) => ({ value: v, label, group }))} />;
}

/* ------------------------------------------------------------------ HR off */

/** HR is not switched on for the company: the API answers 409 saying so. */
export function hrOff(e: ApiError | null | undefined): boolean {
  return !!e && (e.status === 400 || e.status === 409) && /not switched on/i.test(e.message);
}

export function HrOff() {
  const { can } = useSession();
  const router = useRouter();
  return (
    <EmptyState
      icon={<Users className="size-4" />}
      title="HR and payroll are off for this company"
      hint="Turn them on to keep people records, salaries and leave, and to run monthly payroll with PF, ESI, professional tax and TDS."
      action={
        can("read:settings.config") ? (
          <Button size="sm" onClick={() => router.push("/setup")}>
            Open Setup
          </Button>
        ) : (
          <span className="text-[13px] text-fg-subtle">Ask an admin to switch them on in Setup.</span>
        )
      }
    />
  );
}

/** An error from an HR read: the calm empty state when the module is off, the usual error otherwise. */
export function PeopleError({ error, onRetry, compact }: { error: ApiError; onRetry?: () => void; compact?: boolean }) {
  return hrOff(error) ? <HrOff /> : <ErrorState error={error} onRetry={onRetry} compact={compact} />;
}

/** Shown in place of a pay page to someone who can't see pay. */
export function PayHidden() {
  return <EmptyState icon={<Lock className="size-4" />} title="Pay data is only shown to people who can see pay" hint="Ask an admin if your role should include it." />;
}

/* ------------------------------------------------------------------ labels */

export function EmployeeStatusBadge({ status }: { status: string }) {
  return status === "active" ? <Badge tone="ok">Active</Badge> : status === "exited" ? <Badge>Left</Badge> : <Badge>{humanize(status)}</Badge>;
}

const LEAVE_STATUS: Record<LeaveStatus, { label: string; tone: Tone }> = {
  requested: { label: "Requested", tone: "warn" },
  approved: { label: "Approved", tone: "ok" },
  rejected: { label: "Rejected", tone: "danger" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};

export function LeaveStatusBadge({ status }: { status: string }) {
  const s = LEAVE_STATUS[status as LeaveStatus] ?? { label: humanize(status), tone: "neutral" as Tone };
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

export const RUN_STATUS: Record<PayrollRunStatus, { label: string; tone: Tone }> = {
  draft: { label: "Draft", tone: "neutral" },
  submitted: { label: "Posted", tone: "info" },
  paid: { label: "Paid", tone: "ok" },
  cancelled: { label: "Cancelled", tone: "danger" },
};

export function RunStatusBadge({ status }: { status: string }) {
  const s = RUN_STATUS[status as PayrollRunStatus] ?? { label: humanize(status), tone: "neutral" as Tone };
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

const DUE_STATUS: Record<StatutoryStatus, { label: string; tone: Tone }> = {
  open: { label: "Open", tone: "info" },
  overdue: { label: "Overdue", tone: "danger" },
  paid: { label: "Paid", tone: "ok" },
};

export function DueStatusBadge({ status }: { status: string }) {
  const s = DUE_STATUS[status as StatutoryStatus] ?? { label: humanize(status), tone: "neutral" as Tone };
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

/** 1 day, 2.5 days. */
export function days(v: unknown): string {
  const n = toNumber(v);
  return `${qty(v)} ${n === 1 ? "day" : "days"}`;
}

/** 12 Dec 2026, or 12 Dec 2026 to 14 Dec 2026, with a half-day note. */
export function leaveDates(from: string, to: string, halfDay?: boolean): string {
  const span = from === to ? date(from) : `${date(from)} to ${date(to)}`;
  return halfDay ? `${span}, half day` : span;
}

/** +4.2% against a previous figure; nothing when there is no previous figure. */
export function ChangePct({ value, className }: { value: unknown; className?: string }) {
  const n = toNumber(value);
  if (!Number.isFinite(n)) return null;
  return (
    <span className={clsx("num", n > 0 ? "text-fg" : n < 0 ? "text-fg-muted" : "text-fg-subtle", className)}>
      {n > 0 ? "+" : n < 0 ? "−" : ""}
      {Math.abs(n).toLocaleString("en-IN", { maximumFractionDigits: 1 })}%
    </span>
  );
}

/* ------------------------------------------------------------------ links */

export const employeeHref = (code: string) => `/people/employees/${encodeURIComponent(code)}`;
export const runHref = (id: string) => `/people/payroll/${id}`;

export function EmployeeLink({ code, name, className }: { code: string; name?: string; className?: string }) {
  return (
    <Link href={employeeHref(code)} onClick={(e) => e.stopPropagation()} className={clsx("group inline-flex min-w-0 items-baseline gap-2 hover:underline", className)}>
      <span className="font-mono text-[12px] text-fg-subtle">{code}</span>
      {name ? <span className="truncate">{name}</span> : null}
    </Link>
  );
}

/* ------------------------------------------------------------------ payroll check */

const CHECK_LABEL: Record<string, string> = {
  salary_payable: "Salaries payable",
  pf_payable: "PF payable",
  esi_payable: "ESI payable",
  pt_payable: "Professional tax payable",
  tds_salary_payable: "TDS on salaries payable",
};

/** A quiet line when the payroll accounts agree with what runs still owe, a warning when they don't. */
export function PayrollCheckLine({ check }: { check: PayrollCheck | undefined }) {
  if (!check || !check.enabled) return null;
  const off = check.rows.filter((r) => toNumber(r.difference) !== 0);
  if (check.ok || !off.length) {
    return (
      <div className="flex items-center gap-1.5 text-[13px] text-fg-muted">
        <CheckCircle2 className="size-3.5 text-ok" />
        <span>Payroll runs agree with the salary and statutory accounts</span>
      </div>
    );
  }
  return (
    <Card className="border-warn/30 bg-warn-soft">
      <div className="flex items-start gap-2 px-4 py-3 text-[13px]">
        <CircleAlert className="mt-0.5 size-3.5 shrink-0 text-warn" />
        <div className="min-w-0">
          <div className="font-medium">
            {off.length === 1 ? "One payroll account differs" : `${off.length} payroll accounts differ`} from what posted runs still owe
          </div>
          <ul className="mt-1 space-y-0.5 text-fg-muted">
            {off.map((r) => (
              <li key={r.key}>
                <Link href={`/books/accounts/${encodeURIComponent(r.account)}`} className="underline decoration-line-strong underline-offset-2 hover:decoration-accent">
                  {CHECK_LABEL[r.key] ?? humanize(r.key)} ({r.account})
                </Link>{" "}
                shows <span className="num">{money(r.ledger)}</span> against <span className="num">{money(r.owed)}</span> owed
              </li>
            ))}
          </ul>
          <div className="mt-1 text-fg-muted">A manual journal to one of these accounts is the usual cause.</div>
        </div>
      </div>
    </Card>
  );
}
