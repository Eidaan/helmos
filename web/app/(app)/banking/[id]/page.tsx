"use client";

import { CheckCircle2, CircleAlert, CircleSlash, Undo2 } from "lucide-react";
import { useParams } from "next/navigation";
import { Fragment, useMemo, useState } from "react";
import { ActivityTimeline } from "@/components/activity";
import { accountName, BankLineStatusBadge, CAN_IGNORE, CAN_UNMATCH, JournalLink, matchHowLabel } from "@/components/banking";
import { AutoMatchButton, BankLineReasonSheet, MatchButton, type LineChange } from "@/components/banking-actions";
import { Amt, FigureRow, sourceLabel } from "@/components/books";
import { Note } from "@/components/books-actions";
import { Badge, Button, Card, LoadingRows, PageHeader, Section, Stat, Tabs, ErrorState } from "@/components/ui";
import { getBankStatement, listBankAccounts } from "@/lib/api";
import { date, money, moneyShort, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { BankLine, BankLineStatus, BankReconciliation } from "@/lib/types";

const BACK = { href: "/banking", label: "Banking" };

type LineFilter = "all" | BankLineStatus;

export default function StatementPage() {
  const { id } = useParams<{ id: string }>();
  const ref = decodeURIComponent(id);
  const { can } = useSession();
  const st = useApi(() => getBankStatement(ref), [ref]);
  const accounts = useApi(listBankAccounts, []);
  const [filter, setFilter] = useState<LineFilter>("all");
  const [change, setChange] = useState<{ line: BankLine; kind: LineChange } | null>(null);
  const s = st.data;

  const counts = useMemo(() => {
    const c = { open: 0, matched: 0, ignored: 0 };
    for (const l of s?.lines ?? []) if (l.status in c) c[l.status as BankLineStatus] += 1;
    return c;
  }, [s]);

  if (st.loading && !s) return <LoadingRows rows={12} />;
  if (st.error || !s) {
    return (
      <div>
        <PageHeader title="Bank statement" back={BACK} />
        {st.error ? <ErrorState error={st.error} onRetry={st.reload} /> : null}
      </div>
    );
  }

  const rows = s.lines.filter((l) => filter === "all" || l.status === filter);
  const canIgnore = can(CAN_IGNORE);
  const canUnmatch = can(CAN_UNMATCH);
  const name = accountName(accounts.data, s.account);

  return (
    <div>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            {date(s.from)} to {date(s.to)}
            {s.reconciliation.reconciled ? <Badge tone="ok">Reconciled</Badge> : counts.open ? <Badge tone="info">{counts.open} open</Badge> : null}
          </span>
        }
        subtitle={[name !== s.account ? `${s.account} ${name}` : s.account, s.filename].join(" · ")}
        actions={<AutoMatchButton statementId={s.id} open={counts.open} onDone={st.reload} />}
        back={BACK}
      />

      <div className="grid gap-6 px-5 py-6 md:px-8 xl:grid-cols-[1fr_320px]">
        <div className="min-w-0 space-y-6">
          {s.balance_breaks ? (
            <Note>
              The running balance breaks {s.balance_breaks === 1 ? "once" : `${s.balance_breaks} times`} in this file: a balance does not follow from the line before it. Lines may be missing from the
              download, so check the statement against the bank before relying on it.
            </Note>
          ) : null}

          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Opening balance" value={moneyShort(s.opening_balance)} hint={`On ${date(s.from)}`} />
            <Stat label="Money in" value={moneyShort(s.money_in)} hint={money(s.money_in)} />
            <Stat label="Money out" value={moneyShort(s.money_out)} hint={money(s.money_out)} />
            <Stat label="Closing balance" value={moneyShort(s.closing_balance)} hint={`On ${date(s.to)}`} />
          </div>

          <ReconciliationCard rec={s.reconciliation} />

          <Card
            title="Lines"
            actions={
              <Tabs
                value={filter}
                onChange={setFilter}
                tabs={[
                  { value: "all", label: "All", count: s.lines.length },
                  { value: "open", label: "Open", count: counts.open },
                  { value: "matched", label: "Matched", count: counts.matched },
                  { value: "ignored", label: "Ignored", count: counts.ignored },
                ]}
              />
            }
          >
            {!rows.length ? (
              <div className="px-4 py-6 text-center text-[13px] text-fg-muted">{filter === "open" ? "Every line is settled." : "No lines here."}</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th className="w-10">#</th>
                      <th>Date</th>
                      <th>Narration</th>
                      <th>Reference</th>
                      <th className="num">In</th>
                      <th className="num">Out</th>
                      <th>Status</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((l) => (
                      <LineRows
                        key={l.id}
                        line={l}
                        onDone={st.reload}
                        onIgnore={canIgnore ? () => setChange({ line: l, kind: "ignore" }) : undefined}
                        onReopen={canUnmatch ? () => setChange({ line: l, kind: "unmatch" }) : undefined}
                      />
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>

        <aside className="min-w-0">
          <Section title="Activity" className="mt-0">
            <ActivityTimeline events={[...(s.activity ?? [])].sort((a, b) => b.seq - a.seq)} />
          </Section>
        </aside>
      </div>

      <BankLineReasonSheet open={!!change} onClose={() => setChange(null)} line={change?.line ?? null} change={change?.kind ?? "ignore"} onDone={st.reload} />
    </div>
  );
}

/* ------------------------------------------------------------------ reconciliation */

function ReconciliationCard({ rec: r }: { rec: BankReconciliation }) {
  const n = (v: unknown) => (Number.isFinite(toNumber(v)) ? toNumber(v) : 0);
  const expected = n(r.book_balance) + n(r.in_bank_not_in_books.in) - n(r.in_bank_not_in_books.out) - n(r.in_books_not_in_bank.in) + n(r.in_books_not_in_bank.out);
  const diff = r.difference === null ? null : toNumber(r.difference);
  return (
    <Card
      title={`Reconciliation as of ${date(r.as_of)}`}
      actions={
        r.reconciled ? (
          <Badge tone="ok">
            <CheckCircle2 className="size-3" /> Reconciled
          </Badge>
        ) : (
          <Badge tone="warn">
            <CircleAlert className="size-3" /> Not reconciled
          </Badge>
        )
      }
    >
      <div className="space-y-1.5 px-4 py-3 text-[13px]">
        <FigureRow label="Balance in the books" value={money(r.book_balance)} strong />
        <FigureRow label="Add money in the bank, not in the books" value={<Amt value={r.in_bank_not_in_books.in} />} muted />
        <FigureRow label="Less money out of the bank, not in the books" value={<Amt value={r.in_bank_not_in_books.out} />} muted />
        <FigureRow label="Less money in the books, not yet in the bank" value={<Amt value={r.in_books_not_in_bank.in} />} muted />
        <FigureRow label="Add money out in the books, not yet in the bank" value={<Amt value={r.in_books_not_in_bank.out} />} muted />
        <div className="border-t border-line pt-1.5">
          <FigureRow label="Expected bank balance" value={money(expected)} />
        </div>
        <FigureRow label="Balance per bank" value={money(r.bank_balance)} />
        <div className="border-t border-line pt-1.5">
          <FigureRow
            label="Difference"
            strong
            value={diff === null ? <span className="text-fg-subtle">No closing balance in the file</span> : <span className={diff === 0 ? undefined : "text-danger"}>{money(diff)}</span>}
          />
        </div>
        {!r.reconciled && diff === 0 ? <p className="pt-1 text-[12px] text-fg-subtle">The balances agree; it counts as reconciled once every line is matched or ignored.</p> : null}
      </div>
      {r.book_entries_not_in_bank.length ? (
        <div className="border-t border-line">
          <div className="px-4 pt-3 pb-1 text-[13px] font-medium text-fg-muted">In the books, not in the bank</div>
          <div className="overflow-x-auto">
            <table className="table">
              <thead>
                <tr>
                  <th>Entry</th>
                  <th>Date</th>
                  <th>Memo</th>
                  <th className="num">In</th>
                  <th className="num">Out</th>
                </tr>
              </thead>
              <tbody>
                {r.book_entries_not_in_bank.map((b) => (
                  <tr key={b.journal_line_id}>
                    <td className="font-mono text-[13px] whitespace-nowrap">{b.number}</td>
                    <td className="whitespace-nowrap text-fg-muted">{date(b.date)}</td>
                    <td className="max-w-[280px] truncate text-fg-muted">{b.memo || "—"}</td>
                    <td className="num">
                      <Amt value={b.in} />
                    </td>
                    <td className="num">
                      <Amt value={b.out} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      ) : null}
    </Card>
  );
}

/* ------------------------------------------------------------------ lines */

function LineRows({ line: l, onDone, onIgnore, onReopen }: { line: BankLine; onDone: () => void; onIgnore?: () => void; onReopen?: () => void }) {
  const candidates = l.status === "open" ? (l.candidates ?? []) : [];
  return (
    <Fragment>
      <tr>
        <td className="font-mono text-[12px] text-fg-subtle">{l.line_no}</td>
        <td className="whitespace-nowrap">{date(l.date)}</td>
        <td className="max-w-[300px]">
          <div className="truncate" title={l.narration}>
            {l.narration || "—"}
          </div>
          {l.status === "ignored" && l.note ? <div className="truncate text-[12px] text-fg-subtle">Note: {l.note}</div> : null}
        </td>
        <td className="max-w-[160px] truncate font-mono text-[12px] text-fg-muted">{l.reference || "—"}</td>
        <td className="num">
          <Amt value={l.in} />
        </td>
        <td className="num">
          <Amt value={l.out} />
        </td>
        <td className="whitespace-nowrap">
          <BankLineStatusBadge status={l.status} />
          {l.status === "matched" && l.entry ? (
            <div className="mt-0.5 text-[12px] text-fg-subtle">
              <JournalLink id={l.entry.entry_id} number={l.entry.number} className="text-[12px] text-fg-muted" /> · {matchHowLabel(l.matched_how).toLowerCase()}
            </div>
          ) : null}
        </td>
        <td className="text-right whitespace-nowrap">
          {l.status === "matched" && onReopen ? (
            <Button size="sm" variant="ghost" onClick={onReopen}>
              <Undo2 className="size-3.5" /> Reopen
            </Button>
          ) : null}
          {l.status === "open" && onIgnore ? (
            <Button size="sm" variant="ghost" onClick={onIgnore}>
              <CircleSlash className="size-3.5" /> Ignore
            </Button>
          ) : null}
        </td>
      </tr>
      {l.status === "open" ? (
        <tr>
          <td />
          <td colSpan={7} className="pt-0">
            {candidates.length ? (
              <ul className="space-y-1 rounded-md border border-line bg-bg-subtle px-3 py-2">
                {candidates.map((c) => {
                  const days = c.days ?? c.days_apart;
                  return (
                    <li key={c.journal_line_id} className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px]">
                      <JournalLink id={c.entry_id} number={c.number} />
                      <span className="whitespace-nowrap text-fg-muted">{date(c.date)}</span>
                      <span className="min-w-0 flex-1 truncate text-fg-muted">{c.memo || "—"}</span>
                      <span className="text-[12px] whitespace-nowrap text-fg-subtle">
                        {sourceLabel(c.source_type)}
                        {days !== undefined ? ` · ${days === 0 ? "same day" : `${Math.abs(days)} ${Math.abs(days) === 1 ? "day" : "days"} apart`}` : ""}
                      </span>
                      <MatchButton line={l} candidate={c} onDone={onDone} />
                    </li>
                  );
                })}
              </ul>
            ) : (
              <div className="text-[12px] text-fg-subtle">No book entry for this amount on this account. Post the entry in Books, or ignore the line.</div>
            )}
          </td>
        </tr>
      ) : null}
    </Fragment>
  );
}

