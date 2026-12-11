"use client";

import { Plus, Search, Users } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { employeeHref, EmployeeStatusBadge, HrOff, hrOff, PeopleError, PeopleTabs, usePay } from "@/components/people";
import { NewEmployeeSheet } from "@/components/people-actions";
import { Button, Card, EmptyState, LoadingRows, PageHeader, Tabs } from "@/components/ui";
import { listEmployees } from "@/lib/api";
import { date, money } from "@/lib/format";
import { useApi, useHotkeys } from "@/lib/hooks";
import { useSession } from "@/lib/session";

type Filter = "active" | "exited" | "all";
const FILTERS: { value: Filter; label: string }[] = [
  { value: "active", label: "Active" },
  { value: "exited", label: "Left" },
  { value: "all", label: "All" },
];

export default function EmployeesPage() {
  return (
    <Suspense fallback={<LoadingRows rows={10} />}>
      <Employees />
    </Suspense>
  );
}

function Employees() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const { can } = useSession();
  const pay = usePay();
  const status = (FILTERS.some((f) => f.value === params.get("status")) ? params.get("status") : "active") as Filter;
  const [query, setQuery] = useState("");
  const [creating, setCreating] = useState(params.get("new") === "1");
  const canCreate = can("hr.create_employee");

  useEffect(() => {
    if (params.get("new") === "1") setCreating(true);
  }, [params]);

  const setStatus = (s: Filter) => router.replace(s === "active" ? pathname : `${pathname}?status=${s}`, { scroll: false });

  const people = useApi(() => listEmployees(status === "all" ? {} : { status }), [status]);
  const off = hrOff(people.error);

  useHotkeys({
    n: (e) => {
      if (!canCreate || off) return;
      e.preventDefault();
      setCreating(true);
    },
  });

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (people.data ?? []).filter((p) => !q || `${p.code} ${p.name} ${p.department} ${p.designation} ${p.email ?? ""} ${p.manager?.name ?? ""}`.toLowerCase().includes(q));
  }, [people.data, query]);

  // Only pay viewers get monthly_gross from the API; the column exists only for them.
  const showPay = pay.salaries && (people.data ?? []).some((p) => "monthly_gross" in p);

  const closeSheet = () => {
    setCreating(false);
    if (params.get("new")) router.replace(status === "active" ? pathname : `${pathname}?status=${status}`, { scroll: false });
  };

  return (
    <div>
      <PageHeader
        title="People"
        subtitle="Everyone on the rolls, with their role, manager and joining date."
        actions={
          off ? null : (
            <Button variant="primary" onClick={() => setCreating(true)} disabled={!canCreate} kbd="N" title={canCreate ? undefined : "Your role can't add employees"}>
              <Plus className="size-3.5" /> Add employee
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
            <Tabs value={status} onChange={setStatus} tabs={FILTERS} />
            <div className="relative ml-auto w-full sm:w-64">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-subtle" />
              <input className="input pl-8" placeholder="Filter by name, code or department" value={query} onChange={(e) => setQuery(e.target.value)} />
            </div>
          </div>

          {people.loading && !people.data ? (
            <LoadingRows rows={10} />
          ) : people.error ? (
            <Card className="mx-5 md:mx-8">
              <PeopleError error={people.error} onRetry={people.reload} />
            </Card>
          ) : !people.data?.length ? (
            <EmptyState
              icon={<Users className="size-4" />}
              title={status === "exited" ? "Nobody has left" : "Nobody on the rolls yet"}
              hint={status === "exited" ? "People with a recorded exit show here." : "Add the people who work here, with a salary, to run payroll."}
              action={
                status !== "exited" && canCreate ? (
                  <Button variant="primary" onClick={() => setCreating(true)}>
                    <Plus className="size-3.5" /> Add employee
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
                    <th>Department</th>
                    <th>Designation</th>
                    <th>Reports to</th>
                    <th>Joined</th>
                    {status === "active" ? null : <th>Left</th>}
                    {status === "all" ? <th>Status</th> : null}
                    {showPay ? <th className="num pr-5 md:pr-8">Monthly gross</th> : null}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((p) => (
                    <tr key={p.code} className="row-link" onClick={() => router.push(employeeHref(p.code))}>
                      <td className="pl-5 font-mono text-[13px] whitespace-nowrap md:pl-8">{p.code}</td>
                      <td className="max-w-[240px]">
                        <div className="truncate font-medium">{p.name}</div>
                        {p.email ? <div className="truncate text-[12px] text-fg-subtle">{p.email}</div> : null}
                      </td>
                      <td className="whitespace-nowrap text-fg-muted">{p.department || "—"}</td>
                      <td className="max-w-[200px] truncate text-fg-muted">{p.designation || "—"}</td>
                      <td className="max-w-[180px] truncate text-fg-muted">{p.manager?.name ?? "—"}</td>
                      <td className="whitespace-nowrap text-fg-muted">{date(p.join_date)}</td>
                      {status === "active" ? null : <td className="whitespace-nowrap text-fg-muted">{date(p.exit_date)}</td>}
                      {status === "all" ? (
                        <td>
                          <EmployeeStatusBadge status={p.status} />
                        </td>
                      ) : null}
                      {showPay ? (
                        <td className="num pr-5 md:pr-8">{p.monthly_gross ? money(p.monthly_gross) : <span className="font-sans text-[12px] text-warn">No salary</span>}</td>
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

      <NewEmployeeSheet open={creating} onClose={closeSheet} />
    </div>
  );
}
