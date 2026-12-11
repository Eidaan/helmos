"use client";

import clsx from "clsx";
import { CalendarClock } from "lucide-react";
import Link from "next/link";
import { Fragment, useMemo, useState } from "react";
import { GstTabs, periodLabel, RETURN_LABEL, ReturnStatusBadge, returnTiming } from "@/components/gst";
import { MarkFiledSheet } from "@/components/gst-actions";
import { Button, Card, EmptyState, ErrorState, LoadingRows, PageHeader, Stat } from "@/components/ui";
import { listGstReturns } from "@/lib/api";
import { date } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { GstReturnRow } from "@/lib/types";

export default function ReturnsPage() {
  const { can } = useSession();
  const returns = useApi(() => listGstReturns(12), []);
  const [filing, setFiling] = useState<GstReturnRow | null>(null);
  const canFile = can("gst.mark_return_filed");

  const byPeriod = useMemo(() => {
    const m = new Map<string, GstReturnRow[]>();
    for (const r of returns.data ?? []) m.set(r.period, [...(m.get(r.period) ?? []), r]);
    return [...m.entries()];
  }, [returns.data]);

  const rows = returns.data ?? [];
  const overdue = rows.filter((r) => r.status === "overdue").length;
  const late = rows.filter((r) => r.status === "filed" && r.days_late > 0).length;
  const filed = rows.filter((r) => r.status === "filed").length;

  return (
    <div>
      <PageHeader
        title="GST"
        subtitle="GSTR-1 and GSTR-3B for the last 12 months: when each was due and when it was filed."
        actions={
          canFile ? (
            <Button variant="primary" onClick={() => setFiling(rows.find((r) => r.status !== "filed") ?? rows[0] ?? null)} disabled={!rows.length}>
              Mark filed
            </Button>
          ) : null
        }
      >
        <GstTabs className="mt-4 -mb-1" />
      </PageHeader>

      <div className="space-y-6 px-5 py-6 md:px-8">
        {returns.data ? (
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-3">
            <Stat label="Overdue" value={overdue} tone={overdue ? "danger" : undefined} hint={overdue ? "Past the due date and not filed" : "Nothing overdue"} />
            <Stat label="Filed" value={`${filed} of ${rows.length}`} hint="In the last 12 months" />
            <Stat label="Filed late" value={late} hint="Late fee and interest may apply" />
          </div>
        ) : null}

        <Card>
          {returns.loading && !returns.data ? (
            <LoadingRows rows={10} />
          ) : returns.error ? (
            <ErrorState error={returns.error} onRetry={returns.reload} />
          ) : !rows.length ? (
            <EmptyState icon={<CalendarClock className="size-4" />} title="No returns to show" />
          ) : (
            <div className="overflow-x-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th>Period</th>
                    <th>Return</th>
                    <th>Due on</th>
                    <th>Status</th>
                    <th>Filed on</th>
                    <th>ARN</th>
                    <th className="num">Days late</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {byPeriod.map(([period, list]) => (
                    <Fragment key={period}>
                      {list.map((r, i) => (
                        <tr key={`${r.kind}-${r.period}`}>
                          {i === 0 ? (
                            <td rowSpan={list.length} className="align-top font-medium whitespace-nowrap">
                              {periodLabel(period)}
                            </td>
                          ) : null}
                          <td className="whitespace-nowrap">
                            {r.kind === "gstr1" ? (
                              <Link href={`/gst/gstr1?period=${r.period}`} className="hover:underline">
                                {RETURN_LABEL[r.kind]}
                              </Link>
                            ) : (
                              RETURN_LABEL[r.kind]
                            )}
                          </td>
                          <td className="whitespace-nowrap tabular-nums">{date(r.due_on)}</td>
                          <td className="whitespace-nowrap">
                            <span className="inline-flex items-center gap-2">
                              <ReturnStatusBadge row={r} />
                              {r.status === "due" ? <span className="text-[12px] text-fg-subtle">{returnTiming(r)}</span> : null}
                            </span>
                          </td>
                          <td className="whitespace-nowrap text-fg-muted">{r.filed_on ? date(r.filed_on) : "—"}</td>
                          <td className="font-mono text-[12px] text-fg-muted">{r.arn || "—"}</td>
                          <td className={clsx("num", r.days_late > 0 ? (r.status === "overdue" ? "text-danger" : "text-warn") : "text-fg-subtle")}>
                            {r.days_late > 0 ? r.days_late : "—"}
                          </td>
                          <td className="text-right whitespace-nowrap">
                            {canFile && r.status !== "filed" ? (
                              <Button size="sm" variant="ghost" onClick={() => setFiling(r)}>
                                Mark filed
                              </Button>
                            ) : null}
                          </td>
                        </tr>
                      ))}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>

      {filing ? <MarkFiledSheet open={!!filing} onClose={() => setFiling(null)} kind={filing.kind} period={filing.period} onDone={returns.reload} /> : null}
    </div>
  );
}
