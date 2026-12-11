"use client";

import { Clock, Plus, Search } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { EmployeeLink } from "@/components/people";
import { hours, invoiceHref, ProjectLink, ProjectsError, ProjectsOff, ProjectsTabs, projOff, TimeStatusBadge } from "@/components/projects";
import { LogTimeSheet, TimeActions } from "@/components/projects-actions";
import { Button, Card, EmptyState, LoadingRows, PageHeader, Tabs } from "@/components/ui";
import { listTime } from "@/lib/api";
import { date, money, qty } from "@/lib/format";
import { useApi, useHotkeys } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { TimeStatus } from "@/lib/types";

type Filter = "all" | TimeStatus;
const FILTERS: { value: Filter; label: string }[] = [
  { value: "submitted", label: "To approve" },
  { value: "approved", label: "Approved" },
  { value: "rejected", label: "Rejected" },
  { value: "all", label: "All" },
];

const EMPTY: Record<Filter, string> = {
  submitted: "No time waiting for approval",
  approved: "No approved time",
  rejected: "No rejected time",
  all: "No time logged yet",
};

export default function TimePage() {
  return (
    <Suspense fallback={<LoadingRows rows={10} />}>
      <Time />
    </Suspense>
  );
}

function Time() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const { can } = useSession();
  const allowed = can("read:proj.time");
  const canLog = can("proj.log_time");
  const canDecide = can("proj.decide_time");
  const status = (FILTERS.some((f) => f.value === params.get("status")) ? params.get("status") : "submitted") as Filter;
  const project = params.get("project") ?? "";
  const [query, setQuery] = useState("");
  const [logging, setLogging] = useState(params.get("new") === "1");
  const [picked, setPicked] = useState<Set<string>>(new Set());

  useEffect(() => {
    if (params.get("new") === "1") setLogging(true);
  }, [params]);

  const href = (s: Filter) => {
    const q = new URLSearchParams();
    if (s !== "submitted") q.set("status", s);
    if (project) q.set("project", project);
    const str = q.toString();
    return str ? `${pathname}?${str}` : pathname;
  };
  const setStatus = (s: Filter) => router.replace(href(s), { scroll: false });

  const time = useApi(allowed ? () => listTime({ ...(status === "all" ? {} : { status }), ...(project ? { project } : {}) }) : null, [allowed, status, project]);
  const off = projOff(time.error);

  useEffect(() => setPicked(new Set()), [time.data]);

  useHotkeys({
    n: (e) => {
      if (!canLog || off) return;
      e.preventDefault();
      setLogging(true);
    },
  });

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (time.data ?? []).filter((t) => !q || `${t.employee?.code ?? ""} ${t.employee?.name ?? ""} ${t.project?.code ?? ""} ${t.project?.name ?? ""} ${t.task}`.toLowerCase().includes(q));
  }, [time.data, query]);

  const waiting = rows.filter((t) => t.status === "submitted");
  const chosen = waiting.filter((t) => picked.has(t.id));
  const selectable = canDecide && waiting.length > 0;
  const total = rows.reduce((s, t) => s + Number(t.hours), 0);
  const toggle = (id: string) =>
    setPicked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  if (!allowed) {
    return (
      <div>
        <PageHeader title="Projects">
          <ProjectsTabs className="mt-4 -mb-1" />
        </PageHeader>
        <EmptyState title="You don't have access to time" hint="Ask an admin for a role that can see project time." />
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title="Projects"
        subtitle="Hours logged on projects. Someone other than the person who logged them approves them before they are billed."
        actions={
          off ? null : (
            <Button variant="primary" onClick={() => setLogging(true)} disabled={!canLog} kbd="N" title={canLog ? undefined : "Your role can't log time"}>
              <Plus className="size-3.5" /> Log time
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
          <div className="flex flex-wrap items-center gap-2 px-5 py-3 md:px-8">
            <Tabs value={status} onChange={setStatus} tabs={FILTERS} />
            {project ? (
              <span className="inline-flex items-center gap-1.5 text-[13px] text-fg-muted">
                on <span className="font-mono text-[12px] text-fg">{project}</span>
                <Link href={status === "submitted" ? pathname : `${pathname}?status=${status}`} className="text-fg-subtle hover:text-fg">
                  show all projects
                </Link>
              </span>
            ) : null}
            <div className="relative ml-auto w-full sm:w-64">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-subtle" />
              <input className="input pl-8" placeholder="Filter by person, project or task" value={query} onChange={(e) => setQuery(e.target.value)} />
            </div>
          </div>

          {chosen.length ? (
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line bg-bg-subtle px-5 py-2 md:px-8">
              <span className="text-[13px] text-fg-muted">
                {chosen.length} selected, {hours(chosen.reduce((s, t) => s + Number(t.hours), 0))}
              </span>
              <TimeActions entries={chosen} onDone={time.reload} label="selected" />
            </div>
          ) : null}

          {time.loading && !time.data ? (
            <LoadingRows rows={10} />
          ) : time.error ? (
            <Card className="mx-5 md:mx-8">
              <ProjectsError error={time.error} onRetry={time.reload} />
            </Card>
          ) : !time.data?.length ? (
            <EmptyState icon={<Clock className="size-4" />} title={EMPTY[status]} hint={status === "submitted" ? "Logged hours show here until someone approves or rejects them." : "Try another status."} />
          ) : (
            <div className="overflow-x-auto border-t border-line">
              <table className="table">
                <thead>
                  <tr>
                    {selectable ? (
                      <th className="w-8 pl-5 md:pl-8">
                        <input
                          type="checkbox"
                          aria-label="Select all waiting entries"
                          className="accent-[var(--accent)]"
                          checked={chosen.length === waiting.length}
                          onChange={(e) => setPicked(e.target.checked ? new Set(waiting.map((t) => t.id)) : new Set())}
                        />
                      </th>
                    ) : null}
                    <th className={selectable ? undefined : "pl-5 md:pl-8"}>Date</th>
                    <th>Person</th>
                    <th>Project</th>
                    <th className="num">Hours</th>
                    <th>Task</th>
                    <th>Billable</th>
                    <th>Status</th>
                    <th className="pr-5 md:pr-8" />
                  </tr>
                </thead>
                <tbody>
                  {rows.map((t) => (
                    <tr key={t.id}>
                      {selectable ? (
                        <td className="pl-5 md:pl-8">
                          {t.status === "submitted" ? (
                            <input type="checkbox" aria-label={`Select ${date(t.date)} ${t.employee?.name ?? ""}`} className="accent-[var(--accent)]" checked={picked.has(t.id)} onChange={() => toggle(t.id)} />
                          ) : null}
                        </td>
                      ) : null}
                      <td className={selectable ? "whitespace-nowrap" : "pl-5 whitespace-nowrap md:pl-8"}>{date(t.date)}</td>
                      <td className="max-w-[200px]">{t.employee ? <EmployeeLink code={t.employee.code} name={t.employee.name} /> : "—"}</td>
                      <td className="max-w-[220px]">{t.project ? <ProjectLink code={t.project.code} name={t.project.name} /> : "—"}</td>
                      <td className="num">{qty(t.hours)}</td>
                      <td className="max-w-[240px] text-[13px] text-fg-muted">
                        <div className="truncate">{t.task || "—"}</div>
                        {t.decision_note ? <div className="truncate text-[12px] text-fg-subtle">Note: {t.decision_note}</div> : null}
                      </td>
                      <td className="whitespace-nowrap text-fg-muted">{t.billable ? (t.written_off ? "Written off" : <span className="num">{money(t.value)}</span>) : "No"}</td>
                      <td className="whitespace-nowrap">
                        <TimeStatusBadge status={t.status} />
                        {t.invoice ? (
                          <Link href={invoiceHref(t.invoice.id)} className="ml-1.5 text-[12px] text-fg-muted hover:underline">
                            {t.invoice.number}
                          </Link>
                        ) : null}
                      </td>
                      <td className="pr-5 text-right md:pr-8">
                        <TimeActions entries={[t]} onDone={time.reload} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {rows.length === 0 ? (
                <div className="px-8 py-10 text-center text-[13px] text-fg-muted">Nothing matches this filter.</div>
              ) : (
                <div className="border-t border-line px-5 py-2.5 text-[12px] text-fg-subtle md:px-8">
                  {rows.length} {rows.length === 1 ? "entry" : "entries"}, {hours(total)}
                  {rows.length >= 500 ? ". Showing the latest 500." : ""}
                </div>
              )}
            </div>
          )}
        </>
      )}

      <LogTimeSheet
        open={logging}
        onClose={() => {
          setLogging(false);
          if (params.get("new")) router.replace(href(status), { scroll: false });
        }}
        onDone={time.reload}
      />
    </div>
  );
}
