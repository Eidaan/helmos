"use client";

import clsx from "clsx";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { Amt, TYPE_LABEL } from "@/components/books";
import { Badge, Card, EmptyState, ErrorState, LoadingRows } from "@/components/ui";
import { listGlAccounts } from "@/lib/api";
import { humanize, isoDay, money, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { ACCOUNT_TYPES, type GlAccount } from "@/lib/types";

/** Accounts of one type in chart order: each group followed by its sub-accounts. */
function tree(rows: GlAccount[]): { account: GlAccount; depth: number }[] {
  const codes = new Set(rows.map((a) => a.code));
  const children = new Map<string, GlAccount[]>();
  const roots: GlAccount[] = [];
  for (const a of rows) {
    if (a.parent && codes.has(a.parent)) children.set(a.parent, [...(children.get(a.parent) ?? []), a]);
    else roots.push(a);
  }
  const out: { account: GlAccount; depth: number }[] = [];
  const walk = (a: GlAccount, depth: number) => {
    out.push({ account: a, depth });
    for (const c of children.get(a.code) ?? []) walk(c, depth + 1);
  };
  for (const r of roots) walk(r, 0);
  return out;
}

export function AccountsTab({ version }: { version: number }) {
  const router = useRouter();
  const [asOf, setAsOf] = useState("");
  const [showEmpty, setShowEmpty] = useState(true);
  const accounts = useApi(() => listGlAccounts(asOf || undefined), [asOf, version]);

  const groups = useMemo(
    () =>
      ACCOUNT_TYPES.map((t) => {
        const all = (accounts.data ?? []).filter((a) => a.type === t);
        const parents = new Set(all.map((a) => a.parent).filter(Boolean));
        const rows = showEmpty ? all : all.filter((a) => toNumber(a.balance) !== 0 || parents.has(a.code));
        return { type: t, rows: tree(rows), total: all.reduce((s, a) => s + toNumber(a.balance), 0) };
      }).filter((g) => g.rows.length),
    [accounts.data, showEmpty],
  );

  return (
    <div className="space-y-6 px-5 py-6 md:px-8">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[13px] text-fg-muted">
        <span>Balances as of</span>
        <div className="w-[152px]">
          <input className="input" type="date" aria-label="Balances as of" max={isoDay()} value={asOf} onChange={(e) => setAsOf(e.target.value)} />
        </div>
        {asOf ? (
          <button className="text-fg-muted hover:text-fg hover:underline" onClick={() => setAsOf("")}>
            Today
          </button>
        ) : null}
        <label className="ml-auto inline-flex items-center gap-2">
          <input type="checkbox" checked={showEmpty} onChange={(e) => setShowEmpty(e.target.checked)} className="accent-[var(--accent)]" />
          Show accounts with no balance
        </label>
      </div>

      {accounts.loading && !accounts.data ? (
        <Card>
          <LoadingRows rows={10} />
        </Card>
      ) : accounts.error ? (
        <Card>
          <ErrorState error={accounts.error} onRetry={accounts.reload} />
        </Card>
      ) : !groups.length ? (
        <Card>
          <EmptyState title="No accounts yet" hint="The chart of accounts comes from your industry pack." />
        </Card>
      ) : (
        groups.map((g) => (
          <Card key={g.type} title={TYPE_LABEL[g.type]} actions={<span className="num text-fg-muted">{money(g.total)}</span>}>
            <div className="overflow-x-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th className="w-24">Code</th>
                    <th>Account</th>
                    <th />
                    <th className="num">Balance</th>
                  </tr>
                </thead>
                <tbody>
                  {g.rows.map(({ account: a, depth }) => (
                    <tr key={a.code} className={clsx("row-link", !a.is_active && "text-fg-subtle")} onClick={() => router.push(`/books/accounts/${encodeURIComponent(a.code)}`)}>
                      <td className="font-mono text-[12px] text-fg-subtle">{a.code}</td>
                      <td>
                        <span style={{ paddingLeft: depth * 16 }} className={clsx(depth === 0 && "font-medium")}>
                          {a.name}
                        </span>
                      </td>
                      <td className="whitespace-nowrap">
                        <span className="inline-flex gap-1">
                          {a.control ? <Badge title="Kept by the customer ledger. Documents post here, people do not.">customer ledger</Badge> : null}
                          {a.system_role && !a.control ? <Badge title="Used for automatic postings">{humanize(a.system_role).toLowerCase()}</Badge> : null}
                          {!a.is_active ? <Badge>inactive</Badge> : null}
                        </span>
                      </td>
                      <td className="num">
                        <Amt value={a.balance} signed />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        ))
      )}
    </div>
  );
}
