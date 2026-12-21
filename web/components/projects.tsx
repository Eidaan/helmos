"use client";

import clsx from "clsx";
import { FolderKanban } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useMemo } from "react";
import type { ApiError } from "@/lib/api";
import { humanize, qty, rate, toNumber } from "@/lib/format";
import { useSession } from "@/lib/session";
import type { ProjectBilling, ProjectStatus, ProjectSummary, TimeStatus } from "@/lib/types";
import { Badge, Button, EmptyState, ErrorState, Tabs, UsageBar, type Tone } from "./ui";

/* ------------------------------------------------------------------ permissions and sections */

export const PROJECTS_READ = "read:proj.projects";
export const TIME_READ = "read:proj.time";

type ProjectsTab = "/projects" | "/projects/time";
const SECTIONS: { value: ProjectsTab; label: string; perm: string }[] = [
  { value: "/projects", label: "Projects", perm: PROJECTS_READ },
  { value: "/projects/time", label: "Time", perm: TIME_READ },
];

export function useProjectSections() {
  const { can } = useSession();
  return useMemo(() => SECTIONS.filter((s) => can(s.perm)), [can]);
}

/** The tabs under the Projects header; each is its own page. */
export function ProjectsTabs({ className }: { className?: string }) {
  const pathname = usePathname();
  const router = useRouter();
  const sections = useProjectSections();
  const value: ProjectsTab = pathname.startsWith("/projects/time") ? "/projects/time" : "/projects";
  return <Tabs variant="line" className={className} value={value} onChange={(v) => router.push(v)} tabs={sections.map(({ value: v, label }) => ({ value: v, label }))} />;
}

/* ------------------------------------------------------------------ projects off */

/** Projects are not switched on for the company: the API answers 409 saying so. */
export function projOff(e: ApiError | null | undefined): boolean {
  return !!e && (e.status === 400 || e.status === 409) && /not switched on/i.test(e.message);
}

export function ProjectsOff() {
  const { can } = useSession();
  const router = useRouter();
  return (
    <EmptyState
      icon={<FolderKanban className="size-4" />}
      title="Projects are off for this company"
      hint="Turn them on to run client projects with a team, budget and milestones, log and approve time, and bill it on a GST invoice."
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

/** An error from a project read: the calm empty state when the module is off, the usual error otherwise. */
export function ProjectsError({ error, onRetry, compact }: { error: ApiError; onRetry?: () => void; compact?: boolean }) {
  return projOff(error) ? <ProjectsOff /> : <ErrorState error={error} onRetry={onRetry} compact={compact} />;
}

/* ------------------------------------------------------------------ labels */

export const PROJECT_STATUS: Record<ProjectStatus, { label: string; tone: Tone }> = {
  active: { label: "Active", tone: "ok" },
  on_hold: { label: "On hold", tone: "warn" },
  completed: { label: "Completed", tone: "neutral" },
  cancelled: { label: "Cancelled", tone: "danger" },
};

export function ProjectStatusBadge({ status }: { status: string }) {
  const s = PROJECT_STATUS[status as ProjectStatus] ?? { label: humanize(status), tone: "neutral" as Tone };
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

export const BILLING_LABEL: Record<ProjectBilling, string> = {
  time_material: "Time and materials",
  fixed: "Fixed price",
  internal: "Internal",
};

export const billingLabel = (b: string) => BILLING_LABEL[b as ProjectBilling] ?? humanize(b);

const TIME_STATUS: Record<TimeStatus, { label: string; tone: Tone }> = {
  submitted: { label: "To approve", tone: "warn" },
  approved: { label: "Approved", tone: "ok" },
  rejected: { label: "Rejected", tone: "danger" },
};

export function TimeStatusBadge({ status }: { status: string }) {
  const s = TIME_STATUS[status as TimeStatus] ?? { label: humanize(status), tone: "neutral" as Tone };
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

/** 1 hour, 6.5 hours. */
export function hours(v: unknown): string {
  const n = toNumber(v);
  return `${qty(v)} ${n === 1 ? "hour" : "hours"}`;
}

/** A budget-use bar for a percentage the API gives as 0 to 100; a dash without a budget. */
export function BudgetUse({ pct, wide }: { pct: unknown; wide?: boolean }) {
  const n = toNumber(pct);
  if (!Number.isFinite(n)) return <span className="text-fg-subtle">—</span>;
  return <UsageBar ratio={n / 100} wide={wide} />;
}

/** 45.5%, or a dash. */
export const pctLabel = (v: unknown) => rate(v);

/** Cost figures only arrive for pay viewers; this says whether any row carries them. */
export const hasCost = (rows: ProjectSummary[] | undefined) => (rows ?? []).some((r) => "cost" in r);

/* ------------------------------------------------------------------ links */

export const projectHref = (code: string) => `/projects/${encodeURIComponent(code)}`;
export const invoiceHref = (id: string) => `/sales/invoices/${id}`;

export function ProjectLink({ code, name, className }: { code: string; name?: string; className?: string }) {
  return (
    <Link href={projectHref(code)} onClick={(e) => e.stopPropagation()} className={clsx("group inline-flex min-w-0 items-baseline gap-2 hover:underline", className)}>
      <span className="font-mono text-[12px] text-fg-subtle">{code}</span>
      {name ? <span className="truncate">{name}</span> : null}
    </Link>
  );
}
