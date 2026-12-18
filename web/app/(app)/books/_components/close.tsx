"use client";

import { CircleCheck, CircleDashed, Lock } from "lucide-react";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { actorName, AgreeBadge, FigureRow } from "@/components/books";
import { CloseBooksSheet } from "@/components/books-actions";
import { Button, Card, ErrorState, LoadingRows, Skeleton, Stat } from "@/components/ui";
import { getCloseStatus } from "@/lib/api";
import { date, dateTime, humanize, money, monthLabel, toNumber } from "@/lib/format";
import type { MonthEndStatus } from "@/lib/types";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";

export function CloseTab({ version, onChanged }: { version: number; onChanged: () => void }) {
  const { can } = useSession();
  const [closing, setClosing] = useState(false);
  const status = useApi(getCloseStatus, [version]);
  const d = status.data;
  const allAgree = d
    ? toNumber(d.checks.receivables.difference) === 0 &&
      toNumber(d.checks.output_gst.difference) === 0 &&
      toNumber(d.checks.payables?.difference ?? 0) === 0 &&
      toNumber(d.checks.inventory?.difference ?? 0) === 0 &&
      toNumber(d.checks.wip?.difference ?? 0) === 0 &&
      (d.checks.payroll?.ok ?? true)
    : false;

  return (
    <div className="space-y-6 px-5 py-6 md:px-8">
      {status.error ? (
        <Card>
          <ErrorState error={status.error} onRetry={status.reload} />
        </Card>
      ) : !d ? (
        <>
          <div className="grid gap-3 sm:grid-cols-3">
            {Array.from({ length: 3 }).map((_, i) => (
              <Skeleton key={i} className="h-[108px] rounded-xl" />
            ))}
          </div>
          <Card>
            <LoadingRows rows={4} />
          </Card>
        </>
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-3">
            <Stat
              label="Books closed through"
              value={d.locked_through ? date(d.locked_through) : "Not closed"}
              hint={d.locked_through ? "Nothing posts on or before this date" : "Any date can still be posted to"}
            />
            <Stat
              label="Checks"
              value={allAgree ? "All agree" : "Needs a look"}
              tone={allAgree ? "ok" : "danger"}
              hint={allAgree ? "The ledger matches the documents" : "Find the difference before closing"}
            />
            <div className="flex flex-col justify-between rounded-xl border border-line bg-bg-elevated px-5 py-4">
              <div className="text-[13px] text-fg-muted">Close a period</div>
              <div className="mt-2">
                <Button variant="primary" onClick={() => setClosing(true)} disabled={!can("gl.lock_period")} title={can("gl.lock_period") ? undefined : "Your role can't close the books"}>
                  <Lock className="size-3.5" /> Close books through
                </Button>
              </div>
              <div className="mt-1 text-[13px] text-fg-subtle">Usually the last day of a month</div>
            </div>
          </div>

          {d.month_end ? <MonthEnd status={d.month_end} /> : null}

          <div className="grid gap-6 lg:grid-cols-2">
            <CheckCard
              title="Receivables"
              difference={d.checks.receivables.difference}
              explain="The receivables account against the customer ledger: open invoices less unallocated receipts."
            >
              <FigureRow label="Ledger" hint={`account ${d.checks.receivables.account}`} value={money(d.checks.receivables.ledger)} />
              <FigureRow label="Customer ledger" value={money(d.checks.receivables.subledger)} />
            </CheckCard>
            <CheckCard
              title="Output GST"
              difference={d.checks.output_gst.difference}
              explain="Output GST in the ledger against tax on live invoices, less GST already paid."
            >
              <FigureRow label="Ledger" hint={`accounts ${d.checks.output_gst.accounts.join(", ")}`} value={money(d.checks.output_gst.ledger)} />
              <FigureRow label="Expected from invoices" value={money(d.checks.output_gst.expected)} />
            </CheckCard>
            {d.checks.payables ? (
              <CheckCard title="Payables" difference={d.checks.payables.difference} explain="The payables account against the supplier ledger: open bills less advances paid and debit notes not yet set off.">
                <FigureRow label="Ledger" hint={`account ${d.checks.payables.account}`} value={money(d.checks.payables.ledger)} />
                <FigureRow label="Supplier ledger" value={money(d.checks.payables.subledger)} />
              </CheckCard>
            ) : null}
            {d.checks.inventory ? (
              <CheckCard title="Inventory" difference={d.checks.inventory.difference} explain="The stock account against the value of stock on hand in the stock ledger.">
                <FigureRow label="Ledger" hint={d.checks.inventory.account ? `account ${d.checks.inventory.account}` : undefined} value={money(d.checks.inventory.ledger)} />
                <FigureRow label="Stock on hand" value={money(d.checks.inventory.stock)} />
              </CheckCard>
            ) : null}
            {d.checks.wip ? (
              <CheckCard title="Work in progress" difference={d.checks.wip.difference} explain="The WIP account against the cost sitting in open work orders.">
                <FigureRow label="Ledger" hint={d.checks.wip.account ? `account ${d.checks.wip.account}` : undefined} value={money(d.checks.wip.ledger)} />
                <FigureRow label="Open work orders" value={money(d.checks.wip.work_orders)} />
              </CheckCard>
            ) : null}
            {d.checks.payroll?.enabled ? (
              <CheckCard
                title="Payroll dues"
                difference={d.checks.payroll.rows.reduce((t, r) => t + Math.abs(toNumber(r.difference)), 0)}
                explain="Salaries and statutory dues payable in the ledger against what the posted payroll runs still owe."
              >
                {d.checks.payroll.rows.map((r) => (
                  <FigureRow key={r.key} label={humanize(r.key)} hint={`account ${r.account}`} value={money(r.ledger)} />
                ))}
              </CheckCard>
            ) : null}
          </div>

          <Card title="History">
            {!d.history.length ? (
              <div className="px-4 py-10 text-center text-[13px] text-fg-muted">The books have never been closed.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Closed through</th>
                      <th>Reason</th>
                      <th>By</th>
                      <th>When</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.history.map((h, i) => {
                      const reopened = i < d.history.length - 1 && h.locked_through < d.history[i + 1].locked_through;
                      return (
                        <tr key={`${h.at}-${i}`}>
                          <td className="whitespace-nowrap">
                            <span className="font-medium">{date(h.locked_through)}</span>
                            {reopened ? <span className="ml-2 text-[12px] text-warn">reopened</span> : null}
                          </td>
                          <td className="max-w-[360px] truncate text-fg-muted">{h.reason || "—"}</td>
                          <td className="whitespace-nowrap text-fg-muted">{actorName(h.set_by)}</td>
                          <td className="whitespace-nowrap text-fg-muted">{dateTime(h.at)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </>
      )}

      <CloseBooksSheet open={closing} onClose={() => setClosing(false)} lockedThrough={d?.locked_through ?? null} onDone={onChanged} />
    </div>
  );
}

function CheckCard({ title, difference, explain, children }: { title: string; difference: string | number; explain: string; children: ReactNode }) {
  const off = toNumber(difference) !== 0;
  return (
    <Card title={title} actions={<AgreeBadge difference={difference} />}>
      <div className="space-y-1.5 p-4 text-[13px]">
        {children}
        <div className="border-t border-line pt-1.5">
          <FigureRow label="Difference" value={<span className={off ? "text-danger" : undefined}>{money(difference)}</span>} strong />
        </div>
        <p className="pt-2 text-[12px] text-fg-subtle">{explain}</p>
      </div>
    </Card>
  );
}

/** The routine month-end steps besides the ledger checks: recurring entries, accruals and depreciation. */
function MonthEnd({ status }: { status: MonthEndStatus }) {
  const r = status.recurring;
  const dep = status.depreciation;
  const clearing = dep ? toNumber(dep.clearing.balance) : 0;
  const steps: { done: boolean; title: string; detail: string; href: string; action: string }[] = [
    {
      done: r.due === 0,
      title: r.due === 0 ? "Recurring entries posted" : `${r.due} recurring ${r.due === 1 ? "entry" : "entries"} due`,
      detail: r.due === 0 ? "Nothing waiting" : r.names.join(", "),
      href: "/books?tab=recurring",
      action: "Recurring",
    },
    {
      done: r.reversals_due === 0,
      title: r.reversals_due === 0 ? "Accruals reversed" : `${r.reversals_due} ${r.reversals_due === 1 ? "accrual" : "accruals"} to reverse`,
      detail: r.reversals_due === 0 ? "Last month's accruals are cleared" : "They reverse on the first of the month",
      href: "/books?tab=recurring",
      action: "Recurring",
    },
  ];
  if (dep) {
    steps.push(
      {
        done: !dep.can_run,
        title: dep.can_run ? `Depreciation for ${monthLabel(dep.next_period)} not run` : dep.last_run ? `Depreciated through ${monthLabel(dep.last_run)}` : "No depreciation due",
        detail: dep.can_run ? "Run it before closing the month" : `Next: ${monthLabel(dep.next_period)}`,
        href: "/books?tab=assets",
        action: "Fixed assets",
      },
      {
        done: clearing === 0 && dep.drafts === 0,
        title: clearing === 0 ? "Asset clearing is empty" : `${money(clearing)} in asset clearing`,
        detail: dep.drafts ? `${dep.drafts} draft ${dep.drafts === 1 ? "asset" : "assets"} to capitalise` : clearing === 0 ? "Every purchase is in the register" : "Add and capitalise the asset",
        href: "/books?tab=assets",
        action: "Fixed assets",
      },
    );
  }
  return (
    <Card title="Month-end steps">
      <ul className="divide-y divide-line">
        {steps.map((s) => (
          <li key={s.title} className="flex items-center gap-3 px-4 py-3">
            {s.done ? <CircleCheck className="size-4 shrink-0 text-ok" /> : <CircleDashed className="size-4 shrink-0 text-warn" />}
            <div className="min-w-0 flex-1">
              <div className="text-[14px] font-medium">{s.title}</div>
              <div className="truncate text-[12px] text-fg-subtle">{s.detail}</div>
            </div>
            {!s.done ? (
              <Link href={s.href} className="text-[13px] font-medium text-fg-muted hover:text-fg hover:underline">
                {s.action}
              </Link>
            ) : null}
          </li>
        ))}
      </ul>
    </Card>
  );
}
