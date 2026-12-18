"use client";

import clsx from "clsx";
import { Plus } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { AccountLink, DateRange, reportOutcome } from "@/components/books";
import { useSubmit } from "@/components/make-actions";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, EmptyState, ErrorState, Field, InlineError, LoadingRows, Sheet, Stat, UsageBar } from "@/components/ui";
import { ApiError, createCostCentre, getCostCentrePnl, getCostCentres, updateCostCentre } from "@/lib/api";
import { date, isoDay, lakhs, money, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { CostCentreList, CostCentreRow } from "@/lib/types";

/** Centres in tree order: each parent, then the centres that roll up to it. */
function treeOrder(rows: CostCentreRow[]): { row: CostCentreRow; depth: number }[] {
  const codes = new Set(rows.map((r) => r.code));
  const kids = new Map<string, CostCentreRow[]>();
  for (const r of rows) {
    const p = r.parent && codes.has(r.parent) ? r.parent : "";
    kids.set(p, [...(kids.get(p) ?? []), r]);
  }
  const out: { row: CostCentreRow; depth: number }[] = [];
  const walk = (p: string, depth: number) => {
    for (const r of kids.get(p) ?? []) {
      out.push({ row: r, depth });
      walk(r.code, depth + 1);
    }
  };
  walk("", 0);
  return out;
}

export function CostCentresTab({ version, onChanged }: { version: number; onChanged: () => void }) {
  const toast = useToast();
  const { can } = useSession();
  const list = useApi(getCostCentres, [version]);
  const [editing, setEditing] = useState<CostCentreRow | "new" | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const d = list.data;
  const canCreate = can("gl.create_cost_centre");
  const canEdit = can("gl.update_cost_centre");

  const toggle = async (row: CostCentreRow) => {
    setBusy(row.code);
    try {
      const out = await updateCostCentre({ code: row.code, is_active: !row.is_active });
      onChanged();
      reportOutcome(toast, out, {
        title: row.is_active ? `${row.code} switched off` : `${row.code} switched on`,
        body: row.is_active ? "New postings can't use it. What is already booked on it stays." : undefined,
      });
    } catch (e) {
      toast.error("Couldn't change it", e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setBusy(null);
    }
  };

  if (list.error?.status === 404) {
    return (
      <div className="px-5 py-6 md:px-8">
        <Card>
          <EmptyState title="Cost centres are off for this company" hint="This company was set up without them, so income and expense are not split by department and there are no budgets." />
        </Card>
      </div>
    );
  }

  return (
    <div className="space-y-6 px-5 py-6 md:px-8">
      {list.error ? (
        <Card>
          <ErrorState error={list.error} onRetry={list.reload} />
        </Card>
      ) : !d ? (
        <Card>
          <LoadingRows rows={6} />
        </Card>
      ) : (
        <>
          <Summary d={d} />
          <Card
            title={`Cost and profit centres, FY ${d.fy_label} to ${date(d.as_of)}`}
            actions={
              canCreate ? (
                <Button onClick={() => setEditing("new")}>
                  <Plus className="size-3.5" /> New centre
                </Button>
              ) : null
            }
          >
            <CentreTable d={d} busy={busy} canEdit={canEdit} onEdit={setEditing} onToggle={toggle} />
          </Card>
          <CentrePnl version={version} />
        </>
      )}
      <CentreSheet
        open={editing !== null}
        row={editing === "new" ? null : editing}
        centres={d?.rows ?? []}
        onClose={() => setEditing(null)}
        onDone={onChanged}
      />
    </div>
  );
}

function Summary({ d }: { d: CostCentreList }) {
  const onCentres = d.rows.reduce((t, r) => t + toNumber(r.expense), 0);
  const off = toNumber(d.unassigned.expense);
  const share = onCentres + off > 0 ? onCentres / (onCentres + off) : 0;
  const biggest = [...d.rows].filter((r) => r.kind === "cost").sort((a, b) => toNumber(b.expense) - toNumber(a.expense))[0];
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      <Stat label="Active centres" value={d.rows.filter((r) => r.is_active).length} hint={`${d.rows.filter((r) => r.kind === "profit").length} profit, ${d.rows.filter((r) => r.kind === "cost").length} cost`} />
      <Stat label="Expense on centres" value={lakhs(onCentres)} hint={`${Math.round(share * 100)}% of all expense this year`} />
      <Stat label="Expense on no centre" value={lakhs(off)} hint="Cost of goods, rounding and the like" />
      <Stat label="Biggest spender" value={biggest ? biggest.code : "—"} hint={biggest ? `${biggest.name}, ${money(biggest.expense)}` : undefined} />
    </div>
  );
}

function CentreTable({
  d,
  busy,
  canEdit,
  onEdit,
  onToggle,
}: {
  d: CostCentreList;
  busy: string | null;
  canEdit: boolean;
  onEdit: (r: CostCentreRow) => void;
  onToggle: (r: CostCentreRow) => void;
}) {
  const rows = treeOrder(d.rows);
  if (!rows.length) return <EmptyState title="No centres yet" hint="Add a profit centre for the business, then cost centres under it." />;
  return (
    <div className="-mx-5 overflow-x-auto">
      <table className="table">
        <thead>
          <tr>
            <th>Centre</th>
            <th>Manager</th>
            <th className="num">Income</th>
            <th className="num">Expense</th>
            <th className="num">Net</th>
            <th>Against budget</th>
            <th className="num">Lines</th>
            {canEdit ? <th className="w-36" /> : null}
          </tr>
        </thead>
        <tbody>
          {rows.map(({ row: r, depth }) => {
            const profit = r.kind === "profit";
            const income = profit ? r.rollup_income : r.income;
            const expense = profit ? r.rollup_expense : r.expense;
            const net = toNumber(income) - toNumber(expense);
            const budget = toNumber(r.budget_expense);
            return (
              <tr key={r.code} className={clsx(!r.is_active && "opacity-55")}>
                <td>
                  <div className="flex items-center gap-2" style={{ paddingLeft: depth * 20 }}>
                    <span className="font-mono text-[12px] text-fg-subtle">{r.code}</span>
                    <span className={clsx(profit && "font-medium")}>{r.name}</span>
                    {profit ? <Badge tone="info">Profit centre</Badge> : null}
                    {!r.is_active ? <Badge>Off</Badge> : null}
                  </div>
                  {profit && r.children.length ? <div className="text-[12px] text-fg-subtle" style={{ paddingLeft: depth * 20 }}>Rolls up {r.children.join(", ")}</div> : null}
                </td>
                <td className="text-fg-muted">{r.manager || "—"}</td>
                <td className="num font-mono tabular-nums">{toNumber(income) ? money(income) : "—"}</td>
                <td className="num font-mono tabular-nums">{toNumber(expense) ? money(expense) : "—"}</td>
                <td className={clsx("num font-mono tabular-nums", net < 0 ? "text-fg-muted" : "text-ok")}>{net ? money(net) : "—"}</td>
                <td>{!profit && budget > 0 ? <UsageBar ratio={toNumber(r.budget_actual) / budget} /> : <span className="text-[12px] text-fg-subtle">{profit ? "" : "Not budgeted"}</span>}</td>
                <td className="num font-mono text-fg-muted tabular-nums">{r.postings}</td>
                {canEdit ? (
                  <td className="text-right whitespace-nowrap">
                    <Button size="sm" variant="ghost" onClick={() => onEdit(r)}>
                      Edit
                    </Button>
                    <Button size="sm" variant="ghost" loading={busy === r.code} onClick={() => onToggle(r)}>
                      {r.is_active ? "Switch off" : "Switch on"}
                    </Button>
                  </td>
                ) : null}
              </tr>
            );
          })}
          <tr className="text-fg-muted">
            <td colSpan={2}>On no centre</td>
            <td className="num font-mono tabular-nums">{money(d.unassigned.income)}</td>
            <td className="num font-mono tabular-nums">{money(d.unassigned.expense)}</td>
            <td colSpan={canEdit ? 4 : 3} className="text-[12px]">
              Sales and cost of goods stay here until revenue is split by centre.
            </td>
          </tr>
        </tbody>
      </table>
      <p className="px-5 pt-3 text-[12px] text-fg-subtle">A profit centre shows the total of the centres under it. Budget use compares spend on a centre&apos;s budgeted lines with its budget up to this month. Costs budgeted for the whole company, such as salaries, are left out of it.</p>
    </div>
  );
}

function fyStartOf(day: string): string {
  const [y, m] = day.split("-").map(Number);
  return `${m >= 4 ? y : y - 1}-04-01`;
}

function CentrePnl({ version }: { version: number }) {
  const today = isoDay();
  const [range, setRange] = useState<[string, string]>([fyStartOf(today), today]);
  const pnl = useApi(() => getCostCentrePnl(range[0], range[1]), [range[0], range[1], version]);
  const p = pnl.data;
  // Centres with nothing in the period, such as a profit centre whose costs sit on its cost centres, are left out.
  const shown = p ? p.centres.filter((c) => p.rows.some((r) => toNumber(r.by_centre[c.code]))) : [];
  const cols = p ? [...shown.map((c) => c.code), ""] : [];
  const sum = useMemo(() => new Map((p?.summary ?? []).map((s) => [s.centre ?? "", s])), [p]);
  const total = p?.summary.reduce((t, s) => ({ income: t.income + toNumber(s.income), expense: t.expense + toNumber(s.expense) }), { income: 0, expense: 0 });

  return (
    <Card title="Profit and loss by centre" actions={<DateRange start={range[0]} end={range[1]} max={today} presets onChange={(s, e) => setRange([s, e])} />}>
      {pnl.error ? (
        <ErrorState error={pnl.error} onRetry={pnl.reload} compact />
      ) : !p ? (
        <LoadingRows rows={6} />
      ) : !p.rows.length ? (
        <EmptyState title="Nothing booked in this period" />
      ) : (
        <div className="-mx-5 overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th className="min-w-[200px]">Account</th>
                {shown.map((c) => (
                  <th key={c.code} className="num font-mono" title={c.name}>
                    {c.code}
                  </th>
                ))}
                <th className="num">No centre</th>
                <th className="num">Total</th>
              </tr>
            </thead>
            <tbody>
              {(["income", "expense"] as const).map((kind) => {
                const rs = p.rows.filter((r) => r.type === kind);
                if (!rs.length) return null;
                return [
                  <tr key={`${kind}-head`}>
                    <td colSpan={cols.length + 2} className="pt-4 text-[12px] font-medium text-fg-muted">
                      {kind === "income" ? "Income" : "Expenses"}
                    </td>
                  </tr>,
                  ...rs.map((r) => (
                    <tr key={r.account}>
                      <td>
                        <AccountLink code={r.account} name={r.name} />
                      </td>
                      {shown.map((c) => (
                        <td key={c.code} className="num font-mono tabular-nums">
                          {toNumber(r.by_centre[c.code]) ? lakhs(r.by_centre[c.code]) : <span className="text-fg-subtle">·</span>}
                        </td>
                      ))}
                      <td className="num font-mono text-fg-muted tabular-nums">{toNumber(r.unassigned) ? lakhs(r.unassigned) : <span className="text-fg-subtle">·</span>}</td>
                      <td className="num font-mono tabular-nums" title={money(r.total)}>
                        {lakhs(r.total)}
                      </td>
                    </tr>
                  )),
                ];
              })}
              <tr className="border-t border-line">
                <td className="font-medium">Profit</td>
                {cols.map((c) => {
                  const v = toNumber(sum.get(c)?.profit);
                  return (
                    <td key={c || "none"} className={clsx("num font-mono font-medium tabular-nums", v < 0 ? "text-fg-muted" : "text-ok")} title={money(v)}>
                      {v ? lakhs(v) : "·"}
                    </td>
                  );
                })}
                <td className="num font-mono font-medium tabular-nums" title={total ? money(total.income - total.expense) : undefined}>
                  {total ? lakhs(total.income - total.expense) : "—"}
                </td>
              </tr>
            </tbody>
          </table>
          <p className="px-5 pt-3 text-[12px] text-fg-subtle">
            {date(p.start)} to {date(p.end)}. A cost centre usually shows a loss: it carries costs and earns nothing directly. Hover a figure for the exact amount.
          </p>
        </div>
      )}
    </Card>
  );
}

function CentreSheet({ open, row, centres, onClose, onDone }: { open: boolean; row: CostCentreRow | null; centres: CostCentreRow[]; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [kind, setKind] = useState<"cost" | "profit">("cost");
  const [parent, setParent] = useState("");
  const [manager, setManager] = useState("");

  useEffect(() => {
    if (!open) return;
    setCode(row?.code ?? "");
    setName(row?.name ?? "");
    setKind(row?.kind ?? "cost");
    setParent(row?.parent ?? (centres.find((c) => c.kind === "profit")?.code || ""));
    setManager(row?.manager ?? "");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, row]);

  const parents = centres.filter((c) => c.is_active && c.code !== row?.code);
  const ok = /^[A-Z0-9]{2,12}$/.test(code) && name.trim().length >= 2;

  const submit = () =>
    s.run(async () => {
      if (row) {
        const out = await updateCostCentre({ code: row.code, name: name.trim(), manager: manager.trim(), parent });
        reportOutcome(toast, out, { title: `${row.code} saved` });
      } else {
        const out = await createCostCentre({ code, name: name.trim(), kind, parent: parent || null, manager: manager.trim() });
        reportOutcome(toast, out, { title: `${code} added`, body: "It can be picked on income and expense lines from now on." });
      }
      onDone();
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={row ? `Edit ${row.code}` : "New cost centre"}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={s.busy} disabled={!ok} onClick={submit}>
            {row ? "Save" : "Add centre"}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Code" required error={s.errors.code} hint="2 to 12 capital letters or digits">
            <input className="input font-mono" maxLength={12} disabled={!!row} placeholder="MKTG" value={code} onChange={(e) => setCode(e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, ""))} />
          </Field>
          <Field label="Kind" error={s.errors.kind}>
            <select className="input" value={kind} disabled={!!row} onChange={(e) => setKind(e.target.value as "cost" | "profit")}>
              <option value="cost">Cost centre</option>
              <option value="profit">Profit centre</option>
            </select>
          </Field>
        </div>
        <Field label="Name" required error={s.errors.name}>
          <input className="input" maxLength={120} placeholder="Marketing" value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Rolls up to" error={s.errors.parent}>
            <select className="input" value={parent} onChange={(e) => setParent(e.target.value)}>
              <option value="">Nothing, it is a top level</option>
              {parents.map((c) => (
                <option key={c.code} value={c.code}>
                  {c.code} {c.name}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Manager" error={s.errors.manager}>
            <input className="input" maxLength={120} placeholder="Mansi" value={manager} onChange={(e) => setManager(e.target.value)} />
          </Field>
        </div>
        <p className="text-[12px] text-fg-subtle">
          {kind === "profit"
            ? "A profit centre is a part of the business with its own income, such as a branch or a product line. Its figures add up the centres under it."
            : "A cost centre is a department that spends money, such as admin or the warehouse. Expense lines, assets and supplier bills can be booked to it."}
        </p>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}
