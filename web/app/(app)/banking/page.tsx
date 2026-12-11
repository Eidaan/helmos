"use client";

import clsx from "clsx";
import { Banknote, Upload } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { BankingTabs, BANK_READ, CAN_IMPORT_STATEMENT, IMPORTS_READ, importedBy, importKindLabel, importSummary, MatchedRatio, statementHref, useBankingSections } from "@/components/banking";
import { ImportStatementSheet } from "@/components/banking-actions";
import { Amt } from "@/components/books";
import { Badge, Button, Card, EmptyState, ErrorState, LoadingRows, PageHeader, Section, Skeleton, Tabs } from "@/components/ui";
import { listBankAccounts, listBankStatements, listImports } from "@/lib/api";
import { date, dateTime, money } from "@/lib/format";
import { useApi, useHotkeys } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { BankAccount } from "@/lib/types";

export default function BankingPage() {
  return (
    <Suspense fallback={<LoadingRows rows={10} />}>
      <Banking />
    </Suspense>
  );
}

function Banking() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const { can } = useSession();
  const sections = useBankingSections();
  const allowed = can(BANK_READ);
  const canImport = can(CAN_IMPORT_STATEMENT);
  const seesImports = can(IMPORTS_READ);
  const account = params.get("account") ?? "";
  const [importing, setImporting] = useState(params.get("import") === "1");

  useEffect(() => {
    if (params.get("import") === "1") setImporting(true);
  }, [params]);

  // Without bank access this page can't load: open the first tab this person may see.
  useEffect(() => {
    if (!allowed && sections.length) router.replace(sections[0].value);
  }, [allowed, sections, router]);

  const accounts = useApi(allowed ? listBankAccounts : null, [allowed]);
  const statements = useApi(allowed ? () => listBankStatements(account ? { account } : {}) : null, [allowed, account]);
  const imports = useApi(allowed && seesImports ? listImports : null, [allowed, seesImports]);

  useHotkeys({
    n: (e) => {
      if (!canImport || !allowed) return;
      e.preventDefault();
      setImporting(true);
    },
  });

  const setAccount = (code: string) => {
    const q = new URLSearchParams();
    if (code) q.set("account", code);
    const s = q.toString();
    router.replace(s ? `${pathname}?${s}` : pathname, { scroll: false });
  };

  const closeSheet = () => {
    setImporting(false);
    if (params.get("import")) setAccount(account);
  };

  const reload = () => {
    accounts.reload();
    statements.reload();
    imports.reload();
  };

  const accountTabs = useMemo(
    () => [{ value: "", label: "All accounts" }, ...(accounts.data ?? []).map((a) => ({ value: a.code, label: a.name || a.code }))],
    [accounts.data],
  );

  if (!allowed) {
    return sections.length ? (
      <LoadingRows rows={8} />
    ) : (
      <div>
        <PageHeader title="Banking" />
        <EmptyState title="You don't have access to banking" hint="Ask an admin for a role that can see bank statements." />
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title="Banking"
        subtitle="Bank statements matched against the books, and what is left to reconcile."
        actions={
          canImport ? (
            <Button variant="primary" onClick={() => setImporting(true)} kbd="N">
              <Upload className="size-3.5" /> Import statement
            </Button>
          ) : null
        }
      >
        <BankingTabs className="mt-4 -mb-1" />
      </PageHeader>

      <div className="px-5 pt-6 md:px-8">
        {accounts.error && !accounts.data ? (
          <Card>
            <ErrorState error={accounts.error} onRetry={accounts.reload} compact />
          </Card>
        ) : !accounts.data ? (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {Array.from({ length: 3 }).map((_, i) => (
              <Skeleton key={i} className="h-[124px] rounded-xl" />
            ))}
          </div>
        ) : !accounts.data.length ? (
          <Card>
            <EmptyState icon={<Banknote className="size-4" />} title="No bank or cash accounts" hint="Add a bank account to the chart of accounts in Books to import its statements." />
          </Card>
        ) : (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {accounts.data.map((a) => (
              <AccountCard key={a.code} account={a} active={account === a.code} onClick={() => setAccount(account === a.code ? "" : a.code)} />
            ))}
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 px-5 pt-8 pb-3 md:px-8">
        <h3 className="text-[13px] font-medium text-fg-muted">Statements</h3>
        {accountTabs.length > 2 ? <Tabs value={account} onChange={setAccount} tabs={accountTabs} /> : null}
      </div>

      {statements.loading && !statements.data ? (
        <LoadingRows rows={6} />
      ) : statements.error ? (
        <Card className="mx-5 md:mx-8">
          <ErrorState error={statements.error} onRetry={statements.reload} />
        </Card>
      ) : !statements.data?.length ? (
        <EmptyState
          icon={<Banknote className="size-4" />}
          title={account ? "No statements for this account" : "No statements yet"}
          hint="Import a CSV statement from the bank to match its lines against the books."
          action={
            canImport ? (
              <Button variant="primary" onClick={() => setImporting(true)}>
                <Upload className="size-3.5" /> Import statement
              </Button>
            ) : undefined
          }
        />
      ) : (
        <div className="overflow-x-auto border-t border-line">
          <table className="table">
            <thead>
              <tr>
                <th className="pl-5 md:pl-8">Period</th>
                <th>Account</th>
                <th>File</th>
                <th className="num">Money in</th>
                <th className="num">Money out</th>
                <th className="num">Closing balance</th>
                <th>Settled</th>
                <th className="pr-5 md:pr-8">Status</th>
              </tr>
            </thead>
            <tbody>
              {statements.data.map((s) => (
                <tr key={s.id} className="row-link" onClick={() => router.push(statementHref(s.id))}>
                  <td className="pl-5 whitespace-nowrap md:pl-8">
                    {date(s.from)} <span className="text-fg-subtle">to</span> {date(s.to)}
                  </td>
                  <td className="font-mono text-[13px] whitespace-nowrap">{s.account}</td>
                  <td className="max-w-[220px]">
                    <div className="truncate text-fg-muted">{s.filename}</div>
                    <div className="text-[12px] text-fg-subtle">Imported {dateTime(s.imported_at)}</div>
                  </td>
                  <td className="num">
                    <Amt value={s.money_in} />
                  </td>
                  <td className="num">
                    <Amt value={s.money_out} />
                  </td>
                  <td className="num">{money(s.closing_balance)}</td>
                  <td className="whitespace-nowrap">
                    <MatchedRatio matched={s.matched} ignored={s.ignored} lines={s.lines} />
                  </td>
                  <td className="pr-5 whitespace-nowrap md:pr-8">
                    {s.open ? <Badge tone="info">{s.open} open</Badge> : <Badge tone="ok">All settled</Badge>}
                    {s.balance_breaks ? (
                      <Badge tone="warn" className="ml-1.5" title="The running balance does not follow from the line before">
                        {s.balance_breaks} {s.balance_breaks === 1 ? "break" : "breaks"}
                      </Badge>
                    ) : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {seesImports ? (
        <div className="px-5 pb-10 md:px-8">
          <Section title="Recent imports">
            {imports.loading && !imports.data ? (
              <Card>
                <LoadingRows rows={3} />
              </Card>
            ) : imports.error ? (
              <Card>
                <ErrorState error={imports.error} onRetry={imports.reload} compact />
              </Card>
            ) : !imports.data?.length ? (
              <Card>
                <div className="px-4 py-6 text-center text-[13px] text-fg-muted">Nothing imported yet.</div>
              </Card>
            ) : (
              <Card>
                <div className="overflow-x-auto">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>When</th>
                        <th>Kind</th>
                        <th>File</th>
                        <th>Brought in</th>
                        <th>By</th>
                      </tr>
                    </thead>
                    <tbody>
                      {imports.data.slice(0, 10).map((r) => (
                        <tr key={r.id}>
                          <td className="whitespace-nowrap text-fg-muted">{dateTime(r.at)}</td>
                          <td className="whitespace-nowrap">{importKindLabel(r.kind)}</td>
                          <td className="max-w-[240px] truncate text-fg-muted">{r.filename}</td>
                          <td className="text-fg-muted">{importSummary(r)}</td>
                          <td className="whitespace-nowrap text-fg-subtle">{importedBy(r.by)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Card>
            )}
          </Section>
        </div>
      ) : (
        <div className="pb-10" />
      )}

      {canImport ? <ImportStatementSheet open={importing} onClose={closeSheet} accounts={accounts.data ?? []} account={account || undefined} onDone={reload} /> : null}
    </div>
  );
}

function AccountCard({ account: a, active, onClick }: { account: BankAccount; active: boolean; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      aria-pressed={active}
      className={clsx(
        "rounded-xl border bg-bg-elevated px-5 py-4 text-left transition-colors duration-150",
        active ? "border-accent" : "border-line hover:border-line-strong",
      )}
    >
      <div className="flex items-baseline justify-between gap-2">
        <span className="truncate text-[14px] font-medium">{a.name}</span>
        <span className="shrink-0 font-mono text-[12px] text-fg-subtle">{a.code}</span>
      </div>
      <div className="mt-2 font-mono text-[22px] leading-7 tabular-nums">{a.last_closing_balance !== null ? money(a.last_closing_balance) : <span className="text-fg-subtle">—</span>}</div>
      <div className="mt-1 flex items-center justify-between gap-2 text-[13px] text-fg-subtle">
        <span>{a.last_statement_to ? `Statement to ${date(a.last_statement_to)}` : "No statement yet"}</span>
        {a.open_lines ? <span className="text-accent tabular-nums">{a.open_lines} open</span> : a.last_statement_to ? <span>All settled</span> : null}
      </div>
    </button>
  );
}
