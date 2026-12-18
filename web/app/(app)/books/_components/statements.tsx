"use client";

import clsx from "clsx";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useMemo, useState, type ReactNode } from "react";
import { downloadCsv } from "@/lib/csv";
import { AgreeBadge, Amt, DateRange, ReportActions } from "@/components/books";
import { Card, ErrorState, LoadingRows, Skeleton, Stat, Tabs } from "@/components/ui";
import { getBalanceSheet, getProfitAndLoss, getTrialBalance } from "@/lib/api";
import { addDays, date, humanize, isoDay, money, monthStart, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { StatementRow } from "@/lib/types";

type Statement = "pnl" | "balance_sheet" | "trial_balance";

export function StatementsTab({ version }: { version: number }) {
  const [which, setWhich] = useState<Statement>("pnl");
  return (
    <div className="space-y-6 px-5 py-6 md:px-8">
      <Tabs
        value={which}
        onChange={setWhich}
        tabs={[
          { value: "pnl", label: "Profit and loss" },
          { value: "balance_sheet", label: "Balance sheet" },
          { value: "trial_balance", label: "Trial balance" },
        ]}
      />
      {which === "pnl" ? <ProfitAndLossView version={version} /> : which === "balance_sheet" ? <BalanceSheetView version={version} /> : <TrialBalanceView version={version} />}
    </div>
  );
}

function accountCell(r: StatementRow): ReactNode {
  if (!r.code) return <span className="text-fg-muted">{r.name}</span>;
  return (
    <Link href={`/books/accounts/${encodeURIComponent(r.code)}`} className="inline-flex items-baseline gap-2 hover:underline">
      <span className="font-mono text-[12px] text-fg-subtle">{r.code}</span>
      <span>{r.name}</span>
    </Link>
  );
}

function StatsSkeleton({ n = 3 }: { n?: number }) {
  return (
    <div className="grid gap-3 sm:grid-cols-3">
      {Array.from({ length: n }).map((_, i) => (
        <Skeleton key={i} className="h-[108px] rounded-xl" />
      ))}
    </div>
  );
}

function change(cur: unknown, prev: unknown): string | undefined {
  const c = toNumber(cur);
  const p = toNumber(prev);
  if (!Number.isFinite(c) || !Number.isFinite(p)) return undefined;
  return `${money(p)} the period before`;
}

/* ------------------------------------------------------------------ profit and loss */

/** Accounts from this period and the one before, side by side. */
function merge(a: StatementRow[] = [], b: StatementRow[] = []) {
  const m = new Map<string, { row: StatementRow; cur: string | null; prev: string | null }>();
  for (const r of a) m.set(r.code ?? r.name, { row: r, cur: r.amount, prev: null });
  for (const r of b) {
    const k = r.code ?? r.name;
    const x = m.get(k);
    if (x) x.prev = r.amount;
    else m.set(k, { row: r, cur: null, prev: r.amount });
  }
  return Array.from(m.values()).sort((x, y) => (x.row.code ?? "").localeCompare(y.row.code ?? ""));
}

/** A month picked elsewhere (a bar on the Today chart) opens that month here. */
function initialRange(month: string | null, today: string): [string, string] {
  if (!month || !/^\d{4}-\d{2}$/.test(month)) return [monthStart(today), today];
  const start = `${month}-01`;
  const end = addDays(monthStart(addDays(start, 32)), -1);
  return [start, end > today ? today : end];
}

function ProfitAndLossView({ version }: { version: number }) {
  const today = isoDay();
  const params = useSearchParams();
  const [initStart, initEnd] = initialRange(params.get("month"), today);
  const [start, setStart] = useState(initStart);
  const [end, setEnd] = useState(initEnd);
  const valid = !!start && !!end && start <= end;
  const cur = useApi(valid ? () => getProfitAndLoss(start, end) : null, [start, end, version]);
  const p = cur.data?.previous;
  const prev = useApi(p ? () => getProfitAndLoss(p.start, p.end) : null, [p?.start, p?.end, version]);

  const d = cur.data;
  const income = useMemo(() => merge(d?.income, prev.data?.income), [d, prev.data]);
  const expenses = useMemo(() => merge(d?.expenses, prev.data?.expenses), [d, prev.data]);
  const net = toNumber(d?.net_profit);

  return (
    <div className="space-y-6">
      <DateRange
        presets
        start={start}
        end={end}
        max={today}
        onChange={(s, e) => {
          setStart(s);
          setEnd(e);
        }}
      />
      {cur.error ? (
        <Card>
          <ErrorState error={cur.error} onRetry={cur.reload} />
        </Card>
      ) : !d ? (
        <>
          <StatsSkeleton />
          <Card>
            <LoadingRows rows={8} />
          </Card>
        </>
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-3">
            <Stat label="Income" value={money(d.total_income)} hint={change(d.total_income, d.previous.total_income)} />
            <Stat label="Expenses" value={money(d.total_expenses)} hint={change(d.total_expenses, d.previous.total_expenses)} />
            <Stat label={net < 0 ? "Net loss" : "Net profit"} value={money(d.net_profit)} tone={net < 0 ? "danger" : undefined} hint={change(d.net_profit, d.previous.net_profit)} />
          </div>
          <Card
            title="Profit and loss"
            actions={
              <div className="flex items-center gap-3">
                <span className="text-[12px] text-fg-subtle">
                  {date(d.start)} to {date(d.end)}
                </span>
                <ReportActions
                  onCsv={() =>
                    downloadCsv(`profit-and-loss-${d.start}-to-${d.end}`, [
                      ["Section", "Code", "Account", `${d.start} to ${d.end}`, `${d.previous.start} to ${d.previous.end}`],
                      ...income.map((r) => ["Income", r.row.code ?? "", r.row.name, r.cur ?? "0", r.prev ?? "0"]),
                      ["Income", "", "Total income", d.total_income, d.previous.total_income],
                      ...expenses.map((r) => ["Expenses", r.row.code ?? "", r.row.name, r.cur ?? "0", r.prev ?? "0"]),
                      ["Expenses", "", "Total expenses", d.total_expenses, d.previous.total_expenses],
                      ["", "", net < 0 ? "Net loss" : "Net profit", d.net_profit, d.previous.net_profit],
                    ])
                  }
                />
              </div>
            }
          >
            <div className="overflow-x-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th>Account</th>
                    <th className="num">This period</th>
                    <th className="num">
                      {date(d.previous.start)} to {date(d.previous.end)}
                    </th>
                  </tr>
                </thead>
                <tbody>
                  <SectionRow label="Income" />
                  {income.length ? income.map((r) => <AmountRow key={r.row.code ?? r.row.name} label={accountCell(r.row)} cur={r.cur} prev={r.prev} loadingPrev={prev.loading} />) : <NoneRow />}
                  <TotalRow label="Total income" cur={d.total_income} prev={d.previous.total_income} />
                  <SectionRow label="Expenses" />
                  {expenses.length ? expenses.map((r) => <AmountRow key={r.row.code ?? r.row.name} label={accountCell(r.row)} cur={r.cur} prev={r.prev} loadingPrev={prev.loading} />) : <NoneRow />}
                  <TotalRow label="Total expenses" cur={d.total_expenses} prev={d.previous.total_expenses} />
                </tbody>
                <tfoot>
                  <tr>
                    <td className="border-t border-line-strong px-3 py-2.5 font-medium">{net < 0 ? "Net loss" : "Net profit"}</td>
                    <td className={clsx("num border-t border-line-strong px-3 py-2.5 font-medium", net < 0 && "text-danger")}>{money(d.net_profit)}</td>
                    <td className={clsx("num border-t border-line-strong px-3 py-2.5 text-fg-muted", toNumber(d.previous.net_profit) < 0 && "text-danger")}>{money(d.previous.net_profit)}</td>
                  </tr>
                </tfoot>
              </table>
            </div>
          </Card>
        </>
      )}
    </div>
  );
}

function SectionRow({ label, cols = 3 }: { label: string; cols?: number }) {
  return (
    <tr>
      <td colSpan={cols} className="bg-bg-subtle py-2 text-[12px] font-medium text-fg-muted">
        {label}
      </td>
    </tr>
  );
}

function NoneRow({ cols = 3 }: { cols?: number }) {
  return (
    <tr>
      <td colSpan={cols} className="text-[13px] text-fg-subtle">
        Nothing in this period.
      </td>
    </tr>
  );
}

function AmountRow({ label, cur, prev, loadingPrev }: { label: ReactNode; cur: string | null; prev: string | null; loadingPrev?: boolean }) {
  return (
    <tr>
      <td>{label}</td>
      <td className="num">
        <Amt value={cur} />
      </td>
      <td className="num text-fg-muted">{loadingPrev && prev === null ? <span className="text-fg-subtle">…</span> : <Amt value={prev} />}</td>
    </tr>
  );
}

function TotalRow({ label, cur, prev }: { label: string; cur: string; prev: string }) {
  return (
    <tr>
      <td className="font-medium">{label}</td>
      <td className="num font-medium">{money(cur)}</td>
      <td className="num text-fg-muted">{money(prev)}</td>
    </tr>
  );
}

/* ------------------------------------------------------------------ balance sheet */

function BalanceSheetView({ version }: { version: number }) {
  const today = isoDay();
  const [asOf, setAsOf] = useState(today);
  const bs = useApi(asOf ? () => getBalanceSheet(asOf) : null, [asOf, version]);
  const d = bs.data;
  const otherSide = d ? toNumber(d.total_liabilities) + toNumber(d.total_equity) : 0;
  const gap = d ? toNumber(d.total_assets) - otherSide : 0;

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2 text-[13px] text-fg-muted">
        <span>As of</span>
        <div className="w-[152px]">
          <input className="input" type="date" aria-label="As of" max={today} value={asOf} onChange={(e) => setAsOf(e.target.value)} />
        </div>
      </div>
      {bs.error ? (
        <Card>
          <ErrorState error={bs.error} onRetry={bs.reload} />
        </Card>
      ) : !d ? (
        <>
          <StatsSkeleton />
          <Card>
            <LoadingRows rows={8} />
          </Card>
        </>
      ) : (
        <>
          <div className="grid gap-3 sm:grid-cols-3">
            <Stat label="Assets" value={money(d.total_assets)} />
            <Stat label="Liabilities and equity" value={money(otherSide)} />
            <Stat
              label={d.balanced ? "Both sides agree" : "Out by"}
              value={d.balanced ? "Balanced" : money(Math.abs(gap))}
              tone={d.balanced ? "ok" : "danger"}
              hint={d.balanced ? `Assets equal liabilities and equity on ${date(d.as_of)}` : "Out of balance. Check the trial balance."}
            />
          </div>
          <div className="grid gap-6 xl:grid-cols-2">
            <div className="flex justify-end xl:col-span-2">
              <ReportActions
                onCsv={() =>
                  downloadCsv(`balance-sheet-${d.as_of}`, [
                    ["Side", "Code", "Account", `As of ${d.as_of}`],
                    ...d.assets.map((r) => ["Assets", r.code ?? "", r.name, r.amount]),
                    ["Assets", "", "Total assets", d.total_assets],
                    ...d.liabilities.map((r) => ["Liabilities", r.code ?? "", r.name, r.amount]),
                    ["Liabilities", "", "Total liabilities", d.total_liabilities],
                    ...d.equity.map((r) => ["Equity", r.code ?? "", r.name, r.amount]),
                    ["Equity", "", "Total equity", d.total_equity],
                  ])
                }
              />
            </div>
            <Card title="Assets">
              <SideTable sections={[{ label: "Assets", rows: d.assets, total: d.total_assets }]} footLabel="Total assets" foot={d.total_assets} />
            </Card>
            <Card title="Liabilities and equity">
              <SideTable
                sections={[
                  { label: "Liabilities", rows: d.liabilities, total: d.total_liabilities },
                  { label: "Equity", rows: d.equity, total: d.total_equity },
                ]}
                footLabel="Total liabilities and equity"
                foot={otherSide}
              />
            </Card>
          </div>
        </>
      )}
    </div>
  );
}

function SideTable({ sections, footLabel, foot }: { sections: { label: string; rows: StatementRow[]; total: string }[]; footLabel: string; foot: unknown }) {
  const many = sections.length > 1;
  return (
    <div className="overflow-x-auto">
      <table className="table">
        <tbody>
          {sections.map((s) => (
            <SideSection key={s.label} label={s.label} rows={s.rows} total={s.total} showHeading={many} />
          ))}
        </tbody>
        <tfoot>
          <tr>
            <td className="border-t border-line-strong px-3 py-2.5 font-medium">{footLabel}</td>
            <td className="num border-t border-line-strong px-3 py-2.5 font-medium">{money(foot)}</td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

function SideSection({ label, rows, total, showHeading }: { label: string; rows: StatementRow[]; total: string; showHeading: boolean }) {
  return (
    <>
      {showHeading ? <SectionRow label={label} cols={2} /> : null}
      {rows.length ? (
        rows.map((r) => (
          <tr key={r.code ?? r.name}>
            <td>{accountCell(r)}</td>
            <td className="num">
              <Amt value={r.amount} signed />
            </td>
          </tr>
        ))
      ) : (
        <NoneRow cols={2} />
      )}
      {showHeading ? (
        <tr>
          <td className="font-medium">Total {label.toLowerCase()}</td>
          <td className="num font-medium">{money(total)}</td>
        </tr>
      ) : null}
    </>
  );
}

/* ------------------------------------------------------------------ trial balance */

function TrialBalanceView({ version }: { version: number }) {
  const today = isoDay();
  const [asOf, setAsOf] = useState(today);
  const tb = useApi(asOf ? () => getTrialBalance(asOf) : null, [asOf, version]);
  const d = tb.data;

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2 text-[13px] text-fg-muted">
        <span>As of</span>
        <div className="w-[152px]">
          <input className="input" type="date" aria-label="As of" max={today} value={asOf} onChange={(e) => setAsOf(e.target.value)} />
        </div>
      </div>
      <Card
        title="Trial balance"
        actions={
          d ? (
            <div className="flex items-center gap-3">
              <AgreeBadge difference={toNumber(d.total_debit) - toNumber(d.total_credit)} />
              <ReportActions
                onCsv={() =>
                  downloadCsv(`trial-balance-${asOf}`, [
                    ["Code", "Account", "Type", "Debit", "Credit"],
                    ...d.rows.map((r) => [r.account, r.name, humanize(r.type), r.debit, r.credit]),
                    ["", "Total", "", d.total_debit, d.total_credit],
                  ])
                }
              />
            </div>
          ) : null
        }
      >
        {tb.error ? (
          <ErrorState error={tb.error} onRetry={tb.reload} compact />
        ) : !d ? (
          <LoadingRows rows={8} />
        ) : !d.rows.length ? (
          <div className="px-4 py-10 text-center text-[13px] text-fg-muted">Nothing has been posted yet.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="table">
              <thead>
                <tr>
                  <th>Account</th>
                  <th>Type</th>
                  <th className="num">Debit</th>
                  <th className="num">Credit</th>
                </tr>
              </thead>
              <tbody>
                {d.rows.map((r) => (
                  <tr key={r.account}>
                    <td>{accountCell({ code: r.account, name: r.name, parent: null, amount: "0" })}</td>
                    <td className="text-fg-muted">{humanize(r.type)}</td>
                    <td className="num">
                      <Amt value={r.debit} />
                    </td>
                    <td className="num">
                      <Amt value={r.credit} />
                    </td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr>
                  <td colSpan={2} className="border-t border-line-strong px-3 py-2.5 font-medium">
                    Total
                  </td>
                  <td className="num border-t border-line-strong px-3 py-2.5 font-medium">{money(d.total_debit)}</td>
                  <td className="num border-t border-line-strong px-3 py-2.5 font-medium">{money(d.total_credit)}</td>
                </tr>
              </tfoot>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
