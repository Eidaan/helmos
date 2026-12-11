"use client";

import { CalendarCheck, CalendarPlus, Search } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { actorName } from "@/components/books";
import { days, EmployeeLink, HrOff, hrOff, leaveDates, LeaveStatusBadge, PeopleError, PeopleTabs } from "@/components/people";
import { LeaveActions, RequestLeaveSheet } from "@/components/people-actions";
import { Badge, Button, Card, EmptyState, LoadingRows, PageHeader, Tabs } from "@/components/ui";
import { listLeave } from "@/lib/api";
import { useApi, useHotkeys } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { LeaveStatus } from "@/lib/types";

type Filter = "all" | LeaveStatus;
const FILTERS: { value: Filter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "requested", label: "Requested" },
  { value: "approved", label: "Approved" },
  { value: "rejected", label: "Rejected" },
  { value: "cancelled", label: "Withdrawn" },
];

const EMPTY: Record<Filter, string> = {
  all: "No leave recorded",
  requested: "No leave waiting for a decision",
  approved: "No approved leave",
  rejected: "No rejected leave",
  cancelled: "No withdrawn leave",
};

export default function LeavePage() {
  return (
    <Suspense fallback={<LoadingRows rows={10} />}>
      <Leave />
    </Suspense>
  );
}

function Leave() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const { can } = useSession();
  const status = (FILTERS.some((f) => f.value === params.get("status")) ? params.get("status") : "all") as Filter;
  const [query, setQuery] = useState("");
  const [requesting, setRequesting] = useState(params.get("new") === "1");
  const allowed = can("read:hr.leave");
  const canRequest = can("hr.request_leave");

  useEffect(() => {
    if (params.get("new") === "1") setRequesting(true);
  }, [params]);

  const setStatus = (s: Filter) => router.replace(s === "all" ? pathname : `${pathname}?status=${s}`, { scroll: false });

  const leave = useApi(allowed ? () => listLeave(status === "all" ? {} : { status }) : null, [status, allowed]);
  const off = hrOff(leave.error);

  useHotkeys({
    n: (e) => {
      if (!canRequest || off) return;
      e.preventDefault();
      setRequesting(true);
    },
  });

  // Requests waiting for a decision first, then the latest dates.
  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (leave.data ?? [])
      .filter((l) => !q || `${l.employee.code} ${l.employee.name} ${l.label} ${l.reason}`.toLowerCase().includes(q))
      .sort((a, b) => Number(b.status === "requested") - Number(a.status === "requested") || b.from_date.localeCompare(a.from_date));
  }, [leave.data, query]);
  const waiting = (leave.data ?? []).filter((l) => l.status === "requested").length;

  const closeSheet = () => {
    setRequesting(false);
    if (params.get("new")) router.replace(status === "all" ? pathname : `${pathname}?status=${status}`, { scroll: false });
  };

  if (!allowed) {
    return (
      <div>
        <PageHeader title="People">
          <PeopleTabs className="mt-4 -mb-1" />
        </PageHeader>
        <EmptyState title="You don't have access to leave" hint="Ask an admin for a role that can see leave." />
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title="People"
        subtitle="Leave requests and who is away. Paid leave comes out of the year's balance; unpaid leave reduces that month's pay."
        actions={
          off ? null : (
            <Button variant="primary" onClick={() => setRequesting(true)} disabled={!canRequest} kbd="N" title={canRequest ? undefined : "Your role can't request leave"}>
              <CalendarPlus className="size-3.5" /> Request leave
            </Button>
          )
        }
      >
        {off ? null : <PeopleTabs className="mt-4 -mb-1" />}
      </PageHeader>

      {off ? (
        <HrOff />
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2 px-5 py-3 md:px-8">
            <Tabs value={status} onChange={setStatus} tabs={FILTERS.map((f) => (f.value === "all" && waiting ? { ...f, count: waiting } : f))} />
            <div className="relative ml-auto w-full sm:w-64">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-subtle" />
              <input className="input pl-8" placeholder="Filter by person or kind" value={query} onChange={(e) => setQuery(e.target.value)} />
            </div>
          </div>

          {leave.loading && !leave.data ? (
            <LoadingRows rows={10} />
          ) : leave.error ? (
            <Card className="mx-5 md:mx-8">
              <PeopleError error={leave.error} onRetry={leave.reload} />
            </Card>
          ) : !leave.data?.length ? (
            <EmptyState icon={<CalendarCheck className="size-4" />} title={EMPTY[status]} hint={status === "all" ? "Requests show here as people ask for leave." : "Try another status."} />
          ) : (
            <div className="overflow-x-auto border-t border-line">
              <table className="table">
                <thead>
                  <tr>
                    <th className="pl-5 md:pl-8">Person</th>
                    <th>Leave</th>
                    <th>Dates</th>
                    <th className="num">Days</th>
                    <th>Reason</th>
                    <th>Status</th>
                    <th className="pr-5 md:pr-8" />
                  </tr>
                </thead>
                <tbody>
                  {rows.map((l) => (
                    <tr key={l.id}>
                      <td className="max-w-[240px] pl-5 md:pl-8">
                        <EmployeeLink code={l.employee.code} name={l.employee.name} />
                      </td>
                      <td className="whitespace-nowrap">
                        {l.label}
                        {l.paid ? null : <Badge className="ml-1.5">unpaid</Badge>}
                      </td>
                      <td className="whitespace-nowrap text-fg-muted">{leaveDates(l.from_date, l.to_date, l.half_day)}</td>
                      <td className="num">{days(l.days)}</td>
                      <td className="max-w-[260px] text-[13px] text-fg-muted">
                        <div className="truncate">{l.reason || "—"}</div>
                        {l.decision_note ? <div className="truncate text-[12px] text-fg-subtle">Note: {l.decision_note}</div> : null}
                      </td>
                      <td className="whitespace-nowrap">
                        <LeaveStatusBadge status={l.status} />
                        {l.decided_by && l.status !== "requested" ? <div className="mt-0.5 text-[12px] text-fg-subtle">{actorName(l.decided_by)}</div> : null}
                      </td>
                      <td className="pr-5 text-right md:pr-8">
                        <LeaveActions leave={l} onDone={leave.reload} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {rows.length === 0 ? <div className="px-8 py-10 text-center text-[13px] text-fg-muted">Nothing matches this filter.</div> : null}
            </div>
          )}
        </>
      )}

      <RequestLeaveSheet open={requesting} onClose={closeSheet} onDone={leave.reload} />
    </div>
  );
}
