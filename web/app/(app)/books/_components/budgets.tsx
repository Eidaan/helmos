"use client";

import clsx from "clsx";
import { ChevronDown, ChevronRight, Plus, Trash2 } from "lucide-react";
import { Fragment, useEffect, useMemo, useState } from "react";
import { AccountLink, AccountSelect, actorName, CostCentreSelect, reportOutcome, useCostCentres } from "@/components/books";
import { Legend, PairedBars } from "@/components/charts";
import { useSubmit } from "@/components/make-actions";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, EmptyState, ErrorState, Field, InlineError, LoadingRows, Sheet, Spinner, Stat, type Tone, UsageBar } from "@/components/ui";
import { ApiError, approveBudget, getBudget, getBudgetActuals, getCostCentres, listBudgets, listGlAccounts, saveBudget, suggestBudget } from "@/lib/api";
import { date, isoDay, lakhs, monthEnd, monthLabel, money, previousMonthEnd, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { BudgetRow, BudgetStatus, BudgetVsActual, BudgetVsActualRow, VarianceStatus } from "@/lib/types";

const VERSION_TONE: Record<BudgetStatus, Tone> = { draft: "warn", approved: "ok", superseded: "neutral" };
const VERSION_LABEL: Record<BudgetStatus, string> = { draft: "Draft", approved: "In force", superseded: "Replaced" };
const STATUS: Record<VarianceStatus, { label: string; tone: Tone }> = {
  ok: { label: "On track", tone: "neutral" },
  near: { label: "Near the limit", tone: "warn" },
  over: { label: "Over budget", tone: "danger" },
  behind: { label: "Behind plan", tone: "warn" },
  unbudgeted: { label: "Not budgeted", tone: "info" },
};

function fyStartOf(day: string): string {
  const [y, m] = day.split("-").map(Number);
  return `${m >= 4 ? y : y - 1}-04-01`;
}

function fyLabel(start: string): string {
  const y = Number(start.slice(0, 4));
  return `${y}-${String((y + 1) % 100).padStart(2, "0")}`;
}

/** Month ends of a year from its first month, as far as `upto`. */
function monthEnds(fyStart: string, upto: string): string[] {
  const out: string[] = [];
  let m = fyStart;
  for (let i = 0; i < 12; i++) {
    const end = monthEnd(m);
    if (end > upto && out.length) break;
    out.push(end);
    m = isoDayAfter(end);
  }
  return out;
}

function isoDayAfter(d: string): string {
  const x = new Date(`${d}T00:00:00`);
  x.setDate(x.getDate() + 1);
  return isoDay(x);
}

export function BudgetsTab({ version, onChanged }: { version: number; onChanged: () => void }) {
  const today = isoDay();
  const toast = useToast();
  const { can, userKey } = useSession();
  const [fy, setFy] = useState(fyStartOf(today));
  const ends = useMemo(() => monthEnds(fy, today), [fy, today]);
  const closed = ends.filter((e) => e <= previousMonthEnd(today));
  const [through, setThrough] = useState<string>("");
  const [centre, setCentre] = useState("");
  const [editor, setEditor] = useState<{ from?: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const upto = through && ends.includes(through) ? through : (closed.at(-1) ?? ends.at(-1) ?? today);

  const bva = useApi(() => getBudgetActuals({ fy_start: fy, through: upto, centre: centre || null }), [fy, upto, centre, version]);
  const versions = useApi(listBudgets, [version]);
  const centres = useApi(getCostCentres, [version]);
  const years = useMemo(() => {
    const s = new Set([fyStartOf(today), ...(versions.data ?? []).map((b) => b.fy_start)]);
    return [...s].sort().reverse();
  }, [versions.data, today]);

  const approve = async (b: BudgetRow) => {
    setBusy(b.id);
    try {
      const out = await approveBudget({ id: b.id });
      onChanged();
      reportOutcome(toast, out, {
        title: `${b.name} version ${b.version} approved`,
        body: out.result?.superseded.length ? `Version ${out.result.superseded.join(", ")} is replaced. Actuals are now read against this one.` : "Actuals are now read against it.",
      });
    } catch (e) {
      toast.error("Couldn't approve it", e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setBusy(null);
    }
  };

  if (bva.error?.status === 404 && /cost centres and budgets/.test(bva.error.message)) {
    return (
      <div className="px-5 py-6 md:px-8">
        <Card>
          <EmptyState title="Budgets are off for this company" hint="This company was set up without cost centres and budgets." />
        </Card>
      </div>
    );
  }

  const d = bva.data;
  const canSave = can("gl.save_budget");

  return (
    <div className="space-y-6 px-5 py-6 md:px-8">
      <div className="flex flex-wrap items-end gap-3">
        <Field label="Financial year">
          <select className="input w-36" value={fy} onChange={(e) => (setFy(e.target.value), setThrough(""))}>
            {years.map((y) => (
              <option key={y} value={y}>
                FY {fyLabel(y)}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Up to the end of">
          <select className="input w-40" value={upto} onChange={(e) => setThrough(e.target.value)}>
            {ends.map((e) => (
              <option key={e} value={e}>
                {monthLabel(e)}
                {e > today ? "" : e > previousMonthEnd(today) ? " so far" : ""}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Centre">
          <CostCentreSelect className="w-52" centres={centres.data?.rows ?? []} value={centre} onChange={setCentre} blank="Whole company" />
        </Field>
        <div className="ml-auto flex gap-2 pb-0.5">
          {canSave ? (
            <Button variant="primary" onClick={() => setEditor({ from: d?.draft?.id ?? d?.budget?.id })}>
              <Plus className="size-3.5" /> {d?.draft ? "Edit the draft" : d?.budget ? "Revise the budget" : "New budget"}
            </Button>
          ) : null}
        </div>
      </div>

      {bva.error ? (
        <Card>
          <ErrorState error={bva.error} onRetry={bva.reload} />
        </Card>
      ) : !d ? (
        <Card>
          <LoadingRows rows={8} />
        </Card>
      ) : (
        <>
          <Standing d={d} canApprove={can("gl.approve_budget")} userKey={userKey} busy={busy} onApprove={approve} />
          {d.budget ? (
            <>
              <Figures d={d} />
              <MonthChart d={d} />
            </>
          ) : null}
          <VarianceTable d={d} />
        </>
      )}

      <Versions list={versions.data} error={versions.error} reload={versions.reload} canApprove={can("gl.approve_budget")} userKey={userKey} busy={busy} onApprove={approve} />

      <BudgetEditor open={editor !== null} from={editor?.from} fyStart={fy} onClose={() => setEditor(null)} onDone={onChanged} />
    </div>
  );
}

function Standing({ d, canApprove, userKey, busy, onApprove }: { d: BudgetVsActual; canApprove: boolean; userKey: string; busy: string | null; onApprove: (b: BudgetRow) => void }) {
  const b = d.budget;
  const draft = d.draft;
  return (
    <div className="flex flex-col gap-2 rounded-xl border border-line bg-bg-elevated px-5 py-4 text-[13px] md:flex-row md:items-center md:gap-6">
      <div className="min-w-0 flex-1">
        {b ? (
          <>
            <span className="font-medium">
              {b.name}, version {b.version}
            </span>
            <span className="text-fg-muted">
              {" "}
              approved by {actorName(b.approved_by)} on {date(b.approved_at)}. Read up to {date(d.through)}, {d.months_elapsed} of 12 months.
            </span>
          </>
        ) : (
          <span className="text-fg-muted">No budget is approved for FY {d.fy_label} yet, so actuals are shown on their own.</span>
        )}
      </div>
      {draft ? (
        <div className="flex items-center gap-3">
          <Badge tone="warn">Version {draft.version} waiting</Badge>
          {canApprove && draft.prepared_by !== userKey ? (
            <Button size="sm" variant="primary" loading={busy === draft.id} onClick={() => onApprove(draft as unknown as BudgetRow)}>
              Approve version {draft.version}
            </Button>
          ) : (
            <span className="text-[12px] text-fg-subtle">{draft.prepared_by === userKey ? "Someone else approves your draft" : "A finance head approves it"}</span>
          )}
        </div>
      ) : null}
    </div>
  );
}

function Figures({ d }: { d: BudgetVsActual }) {
  const inc = d.totals.income;
  const exp = d.totals.expense;
  const incPct = toNumber(inc.budget_ytd) ? toNumber(inc.actual_ytd) / toNumber(inc.budget_ytd) : 0;
  const expPct = toNumber(exp.budget_ytd) ? toNumber(exp.actual_ytd) / toNumber(exp.budget_ytd) : 0;
  const profitGap = toNumber(d.profit.actual_ytd) - toNumber(d.profit.budget_ytd);
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      <Stat label="Income to date" value={lakhs(inc.actual_ytd)} hint={`${Math.round(incPct * 100)}% of the ${lakhs(inc.budget_ytd)} planned`} />
      <Stat label="Spend to date" value={lakhs(exp.actual_ytd)} tone={expPct > 1 ? "danger" : undefined} hint={`${Math.round(expPct * 100)}% of the ${lakhs(exp.budget_ytd)} planned`} />
      <Stat
        label="Profit to date"
        value={lakhs(d.profit.actual_ytd)}
        tone={profitGap >= 0 ? "ok" : "danger"}
        hint={`${profitGap >= 0 ? "Ahead of" : "Behind"} plan by ${lakhs(Math.abs(profitGap))}`}
      />
      <Stat
        label="Lines to look at"
        value={d.flags.over + d.flags.near}
        tone={d.flags.over ? "danger" : undefined}
        hint={`${d.flags.over} over, ${d.flags.near} near, ${d.flags.unbudgeted} not budgeted`}
      />
    </div>
  );
}

function MonthChart({ d }: { d: BudgetVsActual }) {
  const [kind, setKind] = useState<"expense" | "income">("expense");
  const data = d.monthly.map((m) => ({
    key: m.month,
    label: monthLabel(m.month).slice(0, 3),
    long: monthLabel(m.month),
    a: kind === "expense" ? m.budget_expense : m.budget_income,
    b: (kind === "expense" ? m.actual_expense : m.actual_income) ?? 0,
  }));
  return (
    <Card
      title={`${kind === "expense" ? "Spend" : "Income"} by month against the budget`}
      actions={
        <div className="flex gap-1">
          {(["expense", "income"] as const).map((k) => (
            <button
              key={k}
              type="button"
              onClick={() => setKind(k)}
              className={clsx("rounded-md px-2 py-1 text-[12px] transition-colors", kind === k ? "bg-bg-muted text-fg" : "text-fg-muted hover:bg-bg-hover hover:text-fg")}
            >
              {k === "expense" ? "Spend" : "Income"}
            </button>
          ))}
        </div>
      }
    >
      <Legend
        items={[
          { label: "Budget", tone: "muted" },
          { label: "Actual", tone: "accent" },
        ]}
      />
      <div className="mt-3">
        <PairedBars data={data} names={["Budget", "Actual"]} />
      </div>
    </Card>
  );
}

function VarianceTable({ d }: { d: BudgetVsActual }) {
  const [open, setOpen] = useState<string | null>(null);
  const [only, setOnly] = useState(false);
  const rows = only ? d.rows.filter((r) => r.status !== "ok") : d.rows;
  const key = (r: BudgetVsActualRow) => `${r.account}:${r.cost_centre ?? ""}`;
  return (
    <Card
      title={`Budget against actual, FY ${d.fy_label}${d.centre ? `, ${d.centre}` : ""}`}
      actions={
        <label className="flex items-center gap-2 text-[13px] text-fg-muted">
          <input type="checkbox" checked={only} onChange={(e) => setOnly(e.target.checked)} />
          Only lines to look at
        </label>
      }
    >
      {!rows.length ? (
        <EmptyState title={only ? "Every line is on track" : "Nothing budgeted or booked yet"} />
      ) : (
        <div className="-mx-5 overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th className="w-6" />
                <th className="min-w-[200px]">Account</th>
                <th>Centre</th>
                <th className="num">Budget to date</th>
                <th className="num">Actual to date</th>
                <th className="num">Variance</th>
                <th>Used</th>
                <th>Status</th>
                <th className="num">Year budget</th>
              </tr>
            </thead>
            <tbody>
              {(["income", "expense"] as const).map((kind) => {
                const rs = rows.filter((r) => r.type === kind);
                if (!rs.length) return null;
                return (
                  <Fragment key={kind}>
                    <tr>
                      <td colSpan={9} className="pt-4 text-[12px] font-medium text-fg-muted">
                        {kind === "income" ? "Income" : "Expenses"}
                      </td>
                    </tr>
                    {rs.map((r) => {
                      const k = key(r);
                      const st = STATUS[r.status];
                      const v = toNumber(r.variance);
                      const isOpen = open === k;
                      return (
                        <Fragment key={k}>
                          <tr className="cursor-pointer hover:bg-bg-hover" onClick={() => setOpen(isOpen ? null : k)}>
                            <td className="text-fg-subtle">{isOpen ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}</td>
                            <td onClick={(e) => e.stopPropagation()}>
                              <AccountLink code={r.account} name={r.name} />
                            </td>
                            <td className="font-mono text-[12px] text-fg-muted">{r.cost_centre ?? "All"}</td>
                            <td className="num font-mono tabular-nums">{money(r.budget_ytd)}</td>
                            <td className="num font-mono tabular-nums">{money(r.actual_ytd)}</td>
                            <td className={clsx("num font-mono tabular-nums", v < 0 ? "text-danger" : v > 0 ? "text-ok" : "text-fg-muted")}>{v ? `${v > 0 ? "+" : ""}${money(v)}` : "—"}</td>
                            <td>{r.used_pct !== null ? <UsageBar ratio={toNumber(r.used_pct) / 100} /> : <span className="text-[12px] text-fg-subtle">—</span>}</td>
                            <td>
                              <Badge tone={st.tone}>{st.label}</Badge>
                            </td>
                            <td className="num font-mono text-fg-muted tabular-nums">{toNumber(r.budget_year) ? money(r.budget_year) : "—"}</td>
                          </tr>
                          {isOpen ? (
                            <tr>
                              <td />
                              <td colSpan={8} className="pb-4">
                                <MonthsRow d={d} r={r} />
                              </td>
                            </tr>
                          ) : null}
                        </Fragment>
                      );
                    })}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
          <p className="px-5 pt-3 text-[12px] text-fg-subtle">
            Variance is shown in the company&apos;s favour: positive when spend is under budget or income is above it. A line is near the limit from {d.warn_at_pct}% of its budget to date. Click a line for its months.
          </p>
        </div>
      )}
    </Card>
  );
}

function MonthsRow({ d, r }: { d: BudgetVsActual; r: BudgetVsActualRow }) {
  return (
    <div className="overflow-x-auto rounded-md border border-line">
      <table className="table text-[12px]">
        <thead>
          <tr>
            <th />
            {d.monthly.map((m) => (
              <th key={m.month} className="num">
                {monthLabel(m.month).slice(0, 3)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          <tr>
            <td className="text-fg-muted">Budget</td>
            {r.months_budget.map((v, i) => (
              <td key={i} className="num font-mono tabular-nums">
                {toNumber(v) ? lakhs(v) : "·"}
              </td>
            ))}
          </tr>
          <tr>
            <td className="text-fg-muted">Actual</td>
            {r.months_actual.map((v, i) => {
              const over = r.type === "expense" ? toNumber(v) > toNumber(r.months_budget[i]) : toNumber(v) < toNumber(r.months_budget[i]);
              return (
                <td key={i} className={clsx("num font-mono tabular-nums", !d.monthly[i].closed ? "text-fg-subtle" : over && toNumber(v) ? "text-danger" : "")}>
                  {d.monthly[i].closed ? (toNumber(v) ? lakhs(v) : "·") : ""}
                </td>
              );
            })}
          </tr>
        </tbody>
      </table>
    </div>
  );
}

function Versions({
  list,
  error,
  reload,
  canApprove,
  userKey,
  busy,
  onApprove,
}: {
  list: BudgetRow[] | undefined;
  error: ApiError | null;
  reload: () => void;
  canApprove: boolean;
  userKey: string;
  busy: string | null;
  onApprove: (b: BudgetRow) => void;
}) {
  return (
    <Card title="Versions">
      {error ? (
        <ErrorState error={error} onRetry={reload} compact />
      ) : !list ? (
        <LoadingRows rows={3} />
      ) : !list.length ? (
        <EmptyState title="No budgets yet" hint="Start one from last year's actuals or type the figures in." />
      ) : (
        <div className="-mx-5 overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th>Budget</th>
                <th>Status</th>
                <th className="num">Lines</th>
                <th className="num">Total</th>
                <th>Prepared</th>
                <th>Approved</th>
                <th className="w-32" />
              </tr>
            </thead>
            <tbody>
              {list.map((b) => (
                <tr key={b.id}>
                  <td>
                    <div className="font-medium">
                      {b.name} <span className="font-mono text-[12px] text-fg-subtle">v{b.version}</span>
                    </div>
                    {b.notes ? <div className="max-w-md truncate text-[12px] text-fg-subtle">{b.notes}</div> : null}
                  </td>
                  <td>
                    <Badge tone={VERSION_TONE[b.status]}>{VERSION_LABEL[b.status]}</Badge>
                  </td>
                  <td className="num font-mono text-fg-muted tabular-nums">{b.lines}</td>
                  <td className="num font-mono tabular-nums" title="Income and expense lines added together">
                    {money(b.total)}
                  </td>
                  <td className="text-fg-muted">
                    {actorName(b.prepared_by)}, {date(b.created_at)}
                  </td>
                  <td className="text-fg-muted">{b.approved_by ? `${actorName(b.approved_by)}, ${date(b.approved_at)}` : "—"}</td>
                  <td className="text-right">
                    {b.status === "draft" && canApprove && b.prepared_by !== userKey ? (
                      <Button size="sm" variant="primary" loading={busy === b.id} onClick={() => onApprove(b)}>
                        Approve
                      </Button>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="px-5 pt-3 text-[12px] text-fg-subtle">Saving changes to an approved budget makes a new draft version. The old one stays in force until someone other than the preparer approves the new one.</p>
        </div>
      )}
    </Card>
  );
}

/* ------------------------------------------------------------------ editor */

interface Draft {
  account: string;
  centre: string;
  months: string[];
}

const blankMonths = () => Array.from({ length: 12 }, () => "");
const emptyDraft = (): Draft => ({ account: "", centre: "", months: blankMonths() });

/** A yearly figure over 12 months in whole rupees, the remainder in the last month, as the server spreads it. */
function spread(annual: number): string[] {
  const each = Math.floor(annual / 12);
  const months = Array.from({ length: 12 }, () => String(each));
  months[11] = String(Math.round((annual - each * 11) * 100) / 100);
  return months;
}

function rowTotal(months: string[]): number {
  return months.reduce((t, m) => t + (toNumber(m) || 0), 0);
}

function clean(v: string): string {
  const s = v.replace(/[^0-9.]/g, "");
  const [whole, ...rest] = s.split(".");
  return rest.length ? `${whole}.${rest.join("").slice(0, 2)}` : whole;
}

function BudgetEditor({ open, from, fyStart, onClose, onDone }: { open: boolean; from?: string; fyStart: string; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const accounts = useApi(open ? () => listGlAccounts() : null, [open]);
  const source = useApi(open && from ? () => getBudget(from) : null, [open, from]);
  const centres = useCostCentres(open);
  const [name, setName] = useState("");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<Draft[]>([emptyDraft()]);
  const [uplift, setUplift] = useState("8");
  const [loadingLast, setLoadingLast] = useState(false);

  useEffect(() => {
    if (!open) return;
    setName("");
    setNotes("");
    setLines([emptyDraft()]);
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    const b = source.data;
    if (!open || !b) return;
    setName(b.name);
    setNotes(b.status === "draft" ? b.notes : "");
    setLines(b.lines.map((l) => ({ account: l.account, centre: l.cost_centre ?? "", months: l.months.map((m) => String(toNumber(m))) })));
  }, [open, source.data]);

  const choices = useMemo(() => (accounts.data ?? []).filter((a) => a.is_active && !a.control && (a.type === "income" || a.type === "expense")), [accounts.data]);
  const typeOf = useMemo(() => new Map(choices.map((a) => [a.code, a.type])), [choices]);
  const setLine = (i: number, patch: Partial<Draft>) => setLines((ls) => ls.map((l, j) => (j === i ? { ...l, ...patch } : l)));
  const used = lines.filter((l) => l.account);
  const income = used.filter((l) => typeOf.get(l.account) === "income").reduce((t, l) => t + rowTotal(l.months), 0);
  const expense = used.filter((l) => typeOf.get(l.account) === "expense").reduce((t, l) => t + rowTotal(l.months), 0);
  const dupe = (() => {
    const seen = new Set<string>();
    for (const l of used) {
      const k = `${l.account}:${l.centre}`;
      if (seen.has(k)) return `${l.account}${l.centre ? ` on ${l.centre}` : ""} is in the budget twice`;
      seen.add(k);
    }
    return null;
  })();
  const ok = used.length > 0 && !dupe && used.every((l) => rowTotal(l.months) >= 0);

  const fromLastYear = async () => {
    setLoadingLast(true);
    try {
      const sug = await suggestBudget(fyStart, Number(uplift) || 0);
      if (!sug.lines.length) {
        toast.error("Nothing to start from", `FY ${sug.based_on} has no income or expense booked.`);
        return;
      }
      setLines(sug.lines.map((l) => ({ account: l.account, centre: l.cost_centre ?? "", months: l.months.map((m) => String(toNumber(m))) })));
      if (!name) setName(`Budget FY ${sug.fy_label}`);
      toast.ok(`${sug.lines.length} lines from FY ${sug.based_on}`, `Raised by ${uplift || 0}%. Change any figure before you save.`);
    } catch (e) {
      toast.error("Couldn't read last year", e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setLoadingLast(false);
    }
  };

  const submit = () =>
    s.run(async () => {
      const out = await saveBudget({
        fy_start: fyStart,
        name: name.trim(),
        notes: notes.trim(),
        lines: used.map((l) => ({ account: l.account, cost_centre: l.centre || null, months: l.months.map((m) => m || "0") })),
      });
      onDone();
      reportOutcome(toast, out, {
        title: out.result ? `${out.result.name} version ${out.result.version} saved as a draft` : "Budget saved",
        body: out.result?.in_force ? `Version ${out.result.in_force} stays in force until this one is approved.` : "It counts once someone else approves it.",
      });
      onClose();
    });

  const months = useMemo(() => {
    const y = Number(fyStart.slice(0, 4));
    return Array.from({ length: 12 }, (_, i) => monthLabel(`${i < 9 ? y : y + 1}-${String(((i + 3) % 12) + 1).padStart(2, "0")}-01`).slice(0, 3));
  }, [fyStart]);

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Budget for FY ${fyLabel(fyStart)}`}
      width="max-w-6xl"
      footer={
        <>
          <span className="mr-auto text-[12px] text-fg-subtle">
            {dupe ?? `Income ${money(income)}, spend ${money(expense)}, profit ${money(income - expense)}`}
          </span>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={s.busy} disabled={!ok} onClick={submit}>
            Save draft
          </Button>
        </>
      }
    >
      {accounts.loading || source.loading ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : (
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label="Name" error={s.errors.name} hint={`Budget FY ${fyLabel(fyStart)} if empty`}>
              <input className="input" maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
            </Field>
            <div className="sm:col-span-2">
              <Field label="Notes" error={s.errors.notes}>
                <input className="input" maxLength={1000} placeholder="Freight raised for the new courier rates" value={notes} onChange={(e) => setNotes(e.target.value)} />
              </Field>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2 rounded-md border border-line bg-bg-muted/40 px-3 py-2 text-[13px]">
            <span className="text-fg-muted">Start from last year&apos;s actuals, raised by</span>
            <input className="input h-7 w-16 text-right font-mono" inputMode="decimal" aria-label="Raise by percent" value={uplift} onChange={(e) => setUplift(e.target.value.replace(/[^0-9.-]/g, ""))} />
            <span className="text-fg-muted">%</span>
            <Button size="sm" loading={loadingLast} onClick={fromLastYear}>
              Fill from last year
            </Button>
            <span className="text-[12px] text-fg-subtle">This replaces the lines below.</span>
          </div>

          <div className="overflow-x-auto rounded-md border border-line">
            <table className="table text-[12px]">
              <thead>
                <tr>
                  <th className="min-w-[200px]">Account and centre</th>
                  <th className="num min-w-[96px]">Year</th>
                  {months.map((m) => (
                    <th key={m} className="num min-w-[72px]">
                      {m}
                    </th>
                  ))}
                  <th className="w-8" />
                </tr>
              </thead>
              <tbody>
                {lines.map((l, i) => {
                  const err = s.errors[`lines.${used.indexOf(l)}.account`] ?? s.errors[`lines.${used.indexOf(l)}.cost_centre`];
                  return (
                    <tr key={i}>
                      <td className="py-1.5 align-top">
                        <AccountSelect accounts={choices} value={l.account} onChange={(code) => setLine(i, { account: code })} className="h-7 text-[12px]" label={`Account for line ${i + 1}`} />
                        {centres.length ? (
                          <CostCentreSelect centres={centres} value={l.centre} onChange={(c) => setLine(i, { centre: c })} className="mt-1 h-6 text-[12px]" label={`Cost centre for line ${i + 1}`} blank="Whole company" />
                        ) : null}
                        {err ? <div className="mt-0.5 text-[11px] text-danger">{err}</div> : null}
                      </td>
                      <td className="py-1.5 align-top">
                        <input
                          className="input h-7 text-right font-mono tabular-nums"
                          inputMode="decimal"
                          aria-label={`Year total for line ${i + 1}`}
                          title="Type a yearly figure to spread it evenly"
                          value={rowTotal(l.months) ? String(Math.round(rowTotal(l.months) * 100) / 100) : ""}
                          onChange={(e) => {
                            const v = toNumber(clean(e.target.value));
                            setLine(i, { months: Number.isFinite(v) && v > 0 ? spread(v) : blankMonths() });
                          }}
                        />
                      </td>
                      {l.months.map((m, k) => (
                        <td key={k} className="py-1.5 align-top">
                          <input
                            className="input h-7 px-1.5 text-right font-mono tabular-nums"
                            inputMode="decimal"
                            aria-label={`${months[k]} for line ${i + 1}`}
                            value={m}
                            onChange={(e) => setLine(i, { months: l.months.map((x, j) => (j === k ? clean(e.target.value) : x)) })}
                          />
                        </td>
                      ))}
                      <td className="py-1.5 align-top">
                        <button
                          type="button"
                          className="mt-1 text-fg-subtle hover:text-danger"
                          aria-label={`Remove line ${i + 1}`}
                          onClick={() => setLines((ls) => (ls.length > 1 ? ls.filter((_, j) => j !== i) : [emptyDraft()]))}
                        >
                          <Trash2 className="size-3.5" />
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <button type="button" onClick={() => setLines((ls) => [...ls, emptyDraft()])} className="inline-flex items-center gap-1 text-[13px] font-medium text-fg-muted hover:text-fg">
            <Plus className="size-3.5" /> Add a line
          </button>
          <p className="text-[12px] text-fg-subtle">
            Budget income and expense accounts only. Put an account either on the whole company or split by centre, not both. Cost of goods can be budgeted company-wide. The draft counts once someone other than you approves it.
          </p>
          <InlineError>{s.formError}</InlineError>
        </div>
      )}
    </Sheet>
  );
}
