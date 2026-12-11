"use client";

import { Plus, Wallet } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { HrOff, hrOff, PayHidden, PeopleError, PeopleTabs, runHref, RunStatusBadge, usePay } from "@/components/people";
import { PreparePayrollSheet } from "@/components/people-actions";
import { Button, Card, EmptyState, LoadingRows, PageHeader } from "@/components/ui";
import { listPayrollRuns } from "@/lib/api";
import { date, money } from "@/lib/format";
import { useApi, useHotkeys } from "@/lib/hooks";
import { useSession } from "@/lib/session";

export default function PayrollPage() {
  return (
    <Suspense fallback={<LoadingRows rows={10} />}>
      <Payroll />
    </Suspense>
  );
}

function Payroll() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const { can } = useSession();
  const pay = usePay();
  const [cancelled, setCancelled] = useState(false);
  const [preparing, setPreparing] = useState(params.get("new") === "1");
  const canPrepare = can("hr.create_payroll_run");

  useEffect(() => {
    if (params.get("new") === "1") setPreparing(true);
  }, [params]);

  const runs = useApi(pay.salaries ? () => listPayrollRuns({ include_cancelled: cancelled }) : null, [cancelled, pay.salaries]);
  const off = hrOff(runs.error);

  useHotkeys({
    n: (e) => {
      if (!canPrepare || off || !pay.salaries) return;
      e.preventDefault();
      setPreparing(true);
    },
  });

  const closeSheet = () => {
    setPreparing(false);
    if (params.get("new")) router.replace(pathname, { scroll: false });
  };

  if (!pay.salaries) {
    return (
      <div>
        <PageHeader title="People">
          <PeopleTabs className="mt-4 -mb-1" />
        </PageHeader>
        <PayHidden />
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title="People"
        subtitle="Monthly payroll runs. A draft posts nothing until it is submitted; paid runs are closed."
        actions={
          off ? null : (
            <Button variant="primary" onClick={() => setPreparing(true)} disabled={!canPrepare} kbd="N" title={canPrepare ? undefined : "Your role can't prepare payroll"}>
              <Plus className="size-3.5" /> Prepare payroll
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
            <label className="inline-flex items-center gap-1.5 text-[13px] text-fg-muted">
              <input type="checkbox" className="accent-[var(--accent)]" checked={cancelled} onChange={(e) => setCancelled(e.target.checked)} />
              Show cancelled
            </label>
          </div>

          {runs.loading && !runs.data ? (
            <LoadingRows rows={10} />
          ) : runs.error ? (
            <Card className="mx-5 md:mx-8">
              <PeopleError error={runs.error} onRetry={runs.reload} />
            </Card>
          ) : !runs.data?.length ? (
            <EmptyState
              icon={<Wallet className="size-4" />}
              title="No payroll runs yet"
              hint="Prepare a month's payroll to see each person's pay, deductions and what the company owes."
              action={
                canPrepare ? (
                  <Button variant="primary" onClick={() => setPreparing(true)}>
                    <Plus className="size-3.5" /> Prepare payroll
                  </Button>
                ) : undefined
              }
            />
          ) : (
            <div className="overflow-x-auto border-t border-line">
              <table className="table">
                <thead>
                  <tr>
                    <th className="pl-5 md:pl-8">Number</th>
                    <th>Month</th>
                    <th className="num">People</th>
                    <th className="num">Gross</th>
                    <th className="num">Deductions</th>
                    <th className="num">Net</th>
                    <th className="num">Employer cost</th>
                    <th>Status</th>
                    <th className="pr-5 md:pr-8">Paid on</th>
                  </tr>
                </thead>
                <tbody>
                  {runs.data.map((r) => (
                    <tr key={r.id} className="row-link" onClick={() => router.push(runHref(r.id))}>
                      <td className="pl-5 font-medium whitespace-nowrap md:pl-8">{r.number}</td>
                      <td className="whitespace-nowrap">{r.month}</td>
                      <td className="num text-fg-muted">{r.people}</td>
                      <td className="num">{money(r.gross)}</td>
                      <td className="num text-fg-muted">{money(r.deductions)}</td>
                      <td className="num font-medium">{money(r.net)}</td>
                      <td className="num text-fg-muted">{money(r.employer_cost)}</td>
                      <td>
                        <RunStatusBadge status={r.status} />
                      </td>
                      <td className="pr-5 whitespace-nowrap text-fg-muted md:pr-8">{date(r.paid_on)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}

      <PreparePayrollSheet open={preparing} onClose={closeSheet} />
    </div>
  );
}
