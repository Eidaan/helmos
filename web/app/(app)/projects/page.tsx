"use client";

import { FolderKanban, Plus, Search } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { Note } from "@/components/books-actions";
import { billingLabel, BudgetUse, hasCost, hours, pctLabel, projectHref, ProjectsError, ProjectsOff, ProjectStatusBadge, ProjectsTabs, projOff, useProjectSections } from "@/components/projects";
import { NewProjectSheet } from "@/components/projects-actions";
import { Badge, Button, Card, EmptyState, LoadingRows, PageHeader, Skeleton, Stat, Tabs } from "@/components/ui";
import { getProjectsOverview, listProjects } from "@/lib/api";
import { date, money, moneyShort, qty, toNumber } from "@/lib/format";
import { useApi, useHotkeys } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { ProjectFilter } from "@/lib/types";

type Filter = ProjectFilter | "all";
const FILTERS: { value: Filter; label: string }[] = [
  { value: "open", label: "Open" },
  { value: "active", label: "Active" },
  { value: "on_hold", label: "On hold" },
  { value: "completed", label: "Completed" },
  { value: "cancelled", label: "Cancelled" },
  { value: "all", label: "All" },
];

const EMPTY: Record<Filter, string> = {
  open: "No open projects",
  active: "No active projects",
  on_hold: "No projects on hold",
  completed: "No completed projects",
  cancelled: "No cancelled projects",
  all: "No projects yet",
};

export default function ProjectsPage() {
  return (
    <Suspense fallback={<LoadingRows rows={10} />}>
      <Projects />
    </Suspense>
  );
}

function Projects() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const { can } = useSession();
  const sections = useProjectSections();
  const allowed = can("read:proj.projects");
  const canCreate = can("proj.create_project");
  const status = (FILTERS.some((f) => f.value === params.get("status")) ? params.get("status") : "open") as Filter;
  const [query, setQuery] = useState("");
  const [creating, setCreating] = useState(params.get("new") === "1");

  useEffect(() => {
    if (params.get("new") === "1") setCreating(true);
  }, [params]);

  // Without project access this page can't load: open the first tab this person may see.
  useEffect(() => {
    if (!allowed && sections.length) router.replace(sections[0].value);
  }, [allowed, sections, router]);

  const overview = useApi(allowed ? getProjectsOverview : null, [allowed]);
  const list = useApi(allowed ? () => listProjects(status === "all" ? {} : { status }) : null, [allowed, status]);
  const d = overview.data;
  const off = (d && !d.enabled) || projOff(list.error) || projOff(overview.error);

  useHotkeys({
    n: (e) => {
      if (!canCreate || off || !allowed) return;
      e.preventDefault();
      setCreating(true);
    },
  });

  const setStatus = (s: Filter) => router.replace(s === "open" ? pathname : `${pathname}?status=${s}`, { scroll: false });

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (list.data ?? []).filter((p) => !q || `${p.code} ${p.name} ${p.customer?.name ?? ""} ${p.customer?.code ?? ""} ${p.manager?.name ?? ""}`.toLowerCase().includes(q));
  }, [list.data, query]);

  // Costs and margins come only to pay viewers; the columns exist only when the API sends them.
  const showCost = hasCost(list.data);

  const closeSheet = () => {
    setCreating(false);
    if (params.get("new")) router.replace(status === "open" ? pathname : `${pathname}?status=${status}`, { scroll: false });
  };

  if (!allowed) {
    return sections.length ? (
      <LoadingRows rows={8} />
    ) : (
      <div>
        <PageHeader title="Projects" />
        <EmptyState title="You don't have access to projects" hint="Ask an admin for a role that can see projects or time." />
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title="Projects"
        subtitle="Client work with its team, budget and milestones, and what is ready to bill."
        actions={
          off ? null : (
            <Button variant="primary" onClick={() => setCreating(true)} disabled={!canCreate} kbd="N" title={canCreate ? undefined : "Your role can't open projects"}>
              <Plus className="size-3.5" /> New project
            </Button>
          )
        }
      >
        {off ? null : <ProjectsTabs className="mt-4 -mb-1" />}
      </PageHeader>

      {off ? (
        <ProjectsOff />
      ) : (
        <>
          <div className="space-y-4 px-5 pt-6 md:px-8">
            {overview.error && !d ? (
              <Card>
                <ProjectsError error={overview.error} onRetry={overview.reload} compact />
              </Card>
            ) : !d || !d.enabled ? (
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                {Array.from({ length: 4 }).map((_, i) => (
                  <Skeleton key={i} className="h-[108px] rounded-xl" />
                ))}
              </div>
            ) : (
              <>
                <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                  <Stat label="Active projects" value={d.active} hint={d.on_hold ? `${d.on_hold} on hold` : "None on hold"} />
                  <Stat label="Hours this month" value={qty(d.hours_this_month)} hint="Logged, not counting rejected time" />
                  <Stat
                    label="Time to approve"
                    value={d.waiting_entries}
                    tone={d.waiting_entries ? "accent" : undefined}
                    hint={
                      d.waiting_entries ? (
                        <Link href="/projects/time" className="hover:text-fg">
                          {hours(d.waiting_hours)} waiting
                        </Link>
                      ) : (
                        "Nothing waiting"
                      )
                    }
                  />
                  <Stat
                    label="Ready to bill"
                    value={moneyShort(d.unbilled)}
                    hint={d.margin !== undefined ? `Margin ${moneyShort(d.margin)} on open projects` : "Approved time, finished milestones, expenses"}
                  />
                </div>

                {d.over_budget.length ? (
                  <Note>
                    {d.over_budget.length === 1 ? "One project has" : `${d.over_budget.length} projects have`} used their budget hours:{" "}
                    {d.over_budget.map((p, i) => (
                      <span key={p.code}>
                        {i ? ", " : ""}
                        <Link href={projectHref(p.code)} className="underline decoration-line-strong underline-offset-2 hover:decoration-accent">
                          {p.code} {p.name}
                        </Link>{" "}
                        <span className="num">{pctLabel(p.used_pct)}</span>
                      </span>
                    ))}
                    .
                  </Note>
                ) : null}
                {d.late_milestones.length ? (
                  <Note>
                    {d.late_milestones.length === 1 ? "One milestone is" : `${d.late_milestones.length} milestones are`} past due:{" "}
                    {d.late_milestones.map((m, i) => (
                      <span key={`${m.project}-${m.name}`}>
                        {i ? ", " : ""}
                        <Link href={projectHref(m.project)} className="underline decoration-line-strong underline-offset-2 hover:decoration-accent">
                          {m.project} {m.name}
                        </Link>{" "}
                        <span className="text-fg-muted">due {date(m.due_date)}</span>
                      </span>
                    ))}
                    .
                  </Note>
                ) : null}
              </>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2 px-5 py-3 md:px-8">
            <Tabs value={status} onChange={setStatus} tabs={FILTERS} />
            <div className="relative ml-auto w-full sm:w-64">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-subtle" />
              <input className="input pl-8" placeholder="Filter by code, name or customer" value={query} onChange={(e) => setQuery(e.target.value)} />
            </div>
          </div>

          {list.loading && !list.data ? (
            <LoadingRows rows={10} />
          ) : list.error ? (
            <Card className="mx-5 md:mx-8">
              <ProjectsError error={list.error} onRetry={list.reload} />
            </Card>
          ) : !list.data?.length ? (
            <EmptyState
              icon={<FolderKanban className="size-4" />}
              title={EMPTY[status]}
              hint={status === "open" || status === "all" ? "Open a project to log time against it and bill it." : "Try another status."}
              action={
                (status === "open" || status === "all") && canCreate ? (
                  <Button variant="primary" onClick={() => setCreating(true)}>
                    <Plus className="size-3.5" /> New project
                  </Button>
                ) : undefined
              }
            />
          ) : (
            <div className="overflow-x-auto border-t border-line">
              <table className="table">
                <thead>
                  <tr>
                    <th className="pl-5 md:pl-8">Code</th>
                    <th>Name</th>
                    <th>Customer</th>
                    <th>Billing</th>
                    <th>Status</th>
                    <th className="num">Hours</th>
                    <th>Budget</th>
                    <th className="num">Billed</th>
                    <th className={showCost ? "num" : "num pr-5 md:pr-8"}>Ready to bill</th>
                    {showCost ? <th className="num">Cost</th> : null}
                    {showCost ? <th className="num pr-5 md:pr-8">Margin</th> : null}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((p) => (
                    <tr key={p.code} className="row-link" onClick={() => router.push(projectHref(p.code))}>
                      <td className="pl-5 font-mono text-[13px] whitespace-nowrap md:pl-8">{p.code}</td>
                      <td className="max-w-[260px]">
                        <div className="truncate font-medium">{p.name}</div>
                        {p.manager ? <div className="truncate text-[12px] text-fg-subtle">{p.manager.name}</div> : null}
                      </td>
                      <td className="max-w-[200px] truncate text-fg-muted">{p.customer?.name ?? "—"}</td>
                      <td className="whitespace-nowrap text-fg-muted">{billingLabel(p.billing)}</td>
                      <td className="whitespace-nowrap">
                        <ProjectStatusBadge status={p.status} />
                        {p.overdue ? (
                          <Badge tone="danger" className="ml-1.5">
                            past end date
                          </Badge>
                        ) : null}
                        {p.late_milestones ? (
                          <Badge tone="warn" className="ml-1.5">
                            {p.late_milestones} late
                          </Badge>
                        ) : null}
                      </td>
                      <td className="num">
                        {qty(p.hours)}
                        {toNumber(p.hours_waiting) ? <div className="font-sans text-[12px] text-fg-subtle">{qty(p.hours_waiting)} waiting</div> : null}
                      </td>
                      <td className="whitespace-nowrap">
                        <BudgetUse pct={p.budget_hours_used_pct} />
                      </td>
                      <td className="num text-fg-muted">{money(p.billed)}</td>
                      <td className={showCost ? "num" : "num pr-5 md:pr-8"}>{toNumber(p.unbilled) ? money(p.unbilled) : <span className="text-fg-subtle">—</span>}</td>
                      {showCost ? <td className="num text-fg-muted">{p.cost !== undefined ? money(p.cost) : "—"}</td> : null}
                      {showCost ? (
                        <td className="num pr-5 md:pr-8">
                          {p.margin !== undefined ? money(p.margin) : "—"}
                          {p.margin_pct !== undefined && p.margin_pct !== null ? <div className="text-[12px] text-fg-subtle">{pctLabel(p.margin_pct)}</div> : null}
                        </td>
                      ) : null}
                    </tr>
                  ))}
                </tbody>
              </table>
              {rows.length === 0 ? <div className="px-8 py-10 text-center text-[13px] text-fg-muted">Nothing matches this filter.</div> : null}
            </div>
          )}
        </>
      )}

      <NewProjectSheet open={creating} onClose={closeSheet} />
    </div>
  );
}
