"use client";

import { useParams, usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { Amt, DateRange, SourceBadge, TYPE_LABEL } from "@/components/books";
import { Badge, Card, ErrorState, LoadingRows, PageHeader, Skeleton, Stat, Tabs } from "@/components/ui";
import { getAccountLedger, getConfig } from "@/lib/api";
import { date, isoDay, money, monthStart, previousMonthEnd } from "@/lib/format";
import { useApi } from "@/lib/hooks";

const DAY = /^\d{4}-\d{2}-\d{2}$/;

export default function AccountLedgerPage() {
  return (
    <Suspense fallback={<LoadingRows rows={12} />}>
      <Ledger />
    </Suspense>
  );
}

function fiscalStart(today: string, startMonth: number): string {
  const y = Number(today.slice(0, 4));
  const m = Number(today.slice(5, 7));
  const year = m >= startMonth ? y : y - 1;
  return `${year}-${String(startMonth).padStart(2, "0")}-01`;
}

function Ledger() {
  const { code: raw } = useParams<{ code: string }>();
  const code = decodeURIComponent(raw);
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const today = isoDay();
  const start = DAY.test(params.get("start") ?? "") ? (params.get("start") as string) : monthStart(today);
  const end = DAY.test(params.get("end") ?? "") ? (params.get("end") as string) : today;
  const valid = start <= end;
  const ledger = useApi(valid ? () => getAccountLedger(code, start, end) : null, [code, start, end]);
  const config = useApi(getConfig, []);
  const d = ledger.data;

  const setRange = (s: string, e: string) => {
    if (!s || !e) return;
    router.replace(`${pathname}?start=${s}&end=${e}`, { scroll: false });
  };

  const lastEnd = previousMonthEnd(today);
  const presets: { value: string; label: string; start: string; end: string }[] = [
    { value: "month", label: "This month", start: monthStart(today), end: today },
    { value: "last", label: "Last month", start: monthStart(lastEnd), end: lastEnd },
    { value: "year", label: "This financial year", start: fiscalStart(today, config.data?.company.fiscal_year_start_month ?? 4), end: today },
  ];
  const preset = presets.find((p) => p.start === start && p.end === end)?.value ?? "custom";

  return (
    <div>
      <PageHeader
        title={
          d ? (
            <span className="flex items-center gap-2">
              <span className="font-mono text-fg-subtle">{d.account.code}</span>
              {d.account.name}
              {!d.account.is_active ? <Badge>inactive</Badge> : null}
            </span>
          ) : (
            <span className="font-mono">{code}</span>
          )
        }
        subtitle={d ? `${TYPE_LABEL[d.account.type]} · ${date(d.start)} to ${date(d.end)}` : " "}
        back={{ href: "/books?tab=accounts", label: "Chart of accounts" }}
      >
        <div className="mt-4 -mb-1 flex flex-wrap items-center gap-2">
          <Tabs
            value={preset}
            onChange={(v) => {
              const p = presets.find((x) => x.value === v);
              if (p) setRange(p.start, p.end);
            }}
            tabs={[...presets.map((p) => ({ value: p.value, label: p.label })), ...(preset === "custom" ? [{ value: "custom", label: "Custom" }] : [])]}
          />
          <div className="ml-auto">
            <DateRange start={start} end={end} max={today} onChange={setRange} />
          </div>
        </div>
      </PageHeader>

      <div className="space-y-6 px-5 py-6 md:px-8">
        {!valid ? (
          <Card>
            <div className="px-4 py-10 text-center text-[13px] text-fg-muted">The start date is after the end date.</div>
          </Card>
        ) : ledger.error ? (
          <Card>
            <ErrorState error={ledger.error} onRetry={ledger.reload} />
          </Card>
        ) : !d ? (
          <>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              {Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-[108px] rounded-xl" />
              ))}
            </div>
            <Card>
              <LoadingRows rows={8} />
            </Card>
          </>
        ) : (
          <>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Stat label="Opening balance" value={money(d.opening)} hint={`On ${date(d.start)}`} />
              <Stat label="Debits" value={money(d.debits)} />
              <Stat label="Credits" value={money(d.credits)} />
              <Stat label="Closing balance" value={money(d.closing)} hint={`On ${date(d.end)}`} />
            </div>

            <Card title="Ledger" actions={<span className="text-[12px] text-fg-subtle">{d.lines.length} entr{d.lines.length === 1 ? "y" : "ies"}</span>}>
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Date</th>
                      <th>Number</th>
                      <th>Memo</th>
                      <th>Source</th>
                      <th className="num">Debit</th>
                      <th className="num">Credit</th>
                      <th className="num">Balance</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      <td className="whitespace-nowrap text-fg-muted">{date(d.start)}</td>
                      <td colSpan={5} className="text-fg-muted">
                        Opening balance
                      </td>
                      <td className="num font-medium">{money(d.opening)}</td>
                    </tr>
                    {d.lines.map((l, i) => (
                      <tr key={`${l.entry_id}-${i}`} className="row-link" onClick={() => router.push(`/books/journals/${l.entry_id}`)}>
                        <td className="whitespace-nowrap text-fg-muted">{date(l.date)}</td>
                        <td className="font-medium whitespace-nowrap">{l.number}</td>
                        <td className="max-w-[360px] truncate">{l.memo}</td>
                        <td>
                          <SourceBadge source={l.source_type} />
                        </td>
                        <td className="num">
                          <Amt value={l.debit} />
                        </td>
                        <td className="num">
                          <Amt value={l.credit} />
                        </td>
                        <td className="num">
                          <Amt value={l.balance} signed />
                        </td>
                      </tr>
                    ))}
                    {!d.lines.length ? (
                      <tr>
                        <td colSpan={7} className="py-8 text-center text-[13px] text-fg-muted">
                          Nothing posted to this account in these dates.
                        </td>
                      </tr>
                    ) : null}
                  </tbody>
                  <tfoot>
                    <tr>
                      <td className="border-t border-line-strong px-3 py-2.5 whitespace-nowrap text-fg-muted">{date(d.end)}</td>
                      <td colSpan={3} className="border-t border-line-strong px-3 py-2.5 font-medium">
                        Closing balance
                      </td>
                      <td className="num border-t border-line-strong px-3 py-2.5">{money(d.debits)}</td>
                      <td className="num border-t border-line-strong px-3 py-2.5">{money(d.credits)}</td>
                      <td className="num border-t border-line-strong px-3 py-2.5 font-medium">{money(d.closing)}</td>
                    </tr>
                  </tfoot>
                </table>
              </div>
              {d.truncated ? (
                <div className="border-t border-line px-4 py-3 text-[12px] text-fg-subtle">
                  Only the first {d.lines.length.toLocaleString("en-IN")} entries are shown. Narrow the dates to see the rest; the closing balance covers the entries shown.
                </div>
              ) : null}
            </Card>
          </>
        )}
      </div>
    </div>
  );
}
