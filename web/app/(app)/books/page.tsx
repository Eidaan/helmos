"use client";

import { Plus } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { NewAccountSheet } from "@/components/books-actions";
import { NewJournalSheet } from "@/components/new-journal";
import { Button, LoadingRows, PageHeader, Tabs } from "@/components/ui";
import { useHotkeys } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import { AccountsTab } from "./_components/accounts";
import { AssetsTab } from "./_components/assets";
import { BudgetsTab } from "./_components/budgets";
import { CostCentresTab } from "./_components/centres";
import { CloseTab } from "./_components/close";
import { GstTab } from "./_components/gst";
import { JournalsTab } from "./_components/journals";
import { RecurringTab } from "./_components/recurring";
import { StatementsTab } from "./_components/statements";

type Tab = "journals" | "recurring" | "accounts" | "assets" | "centres" | "budgets" | "statements" | "gst" | "close";
const ALL_TABS: Tab[] = ["journals", "recurring", "accounts", "assets", "centres", "budgets", "statements", "gst", "close"];
/** What a person sees. Repeating entries sit with month end, cost centres with budgets, GST has its own area. */
const TABS: { value: Tab; label: string; group?: string; module?: "assets" | "budgets" }[] = [
  { value: "journals", label: "Journals" },
  { value: "statements", label: "Reports" },
  { value: "accounts", label: "Chart of accounts", group: "Accounts" },
  { value: "assets", label: "Fixed assets", group: "Accounts", module: "assets" },
  { value: "budgets", label: "Budgets", module: "budgets" },
  { value: "close", label: "Month end" },
];
const SHOWN_AS: Partial<Record<Tab, Tab>> = { recurring: "close", centres: "budgets" };

export default function BooksPage() {
  return (
    <Suspense fallback={<LoadingRows rows={10} />}>
      <Books />
    </Suspense>
  );
}

function Books() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const { can, me } = useSession();
  const tab = (ALL_TABS.includes(params.get("tab") as Tab) ? params.get("tab") : "journals") as Tab;
  const tabs = TABS.filter((t) => !t.module || me.modules?.[t.module] !== false);
  const month = /^\d{4}-\d{2}$/.test(params.get("month") ?? "") ? params.get("month") : null;
  const [newJournal, setNewJournal] = useState(params.get("new") === "1");
  const [newAccount, setNewAccount] = useState(false);
  const [version, setVersion] = useState(0);
  const canJournal = can("gl.post_journal");
  const canAccount = can("gl.create_account");
  const bump = () => setVersion((v) => v + 1);

  useEffect(() => {
    if (params.get("new") === "1") setNewJournal(true);
  }, [params]);

  const setTab = (t: Tab) => router.replace(`${pathname}?tab=${t}`, { scroll: false });
  const setMonth = (m: string) => router.replace(`${pathname}?tab=gst&month=${m}`, { scroll: false });

  useHotkeys({
    n: (e) => {
      if (!canJournal) return;
      e.preventDefault();
      setNewJournal(true);
    },
  });

  return (
    <div>
      <PageHeader
        title="Accounts"
        actions={
          <>
            {tab === "accounts" && canAccount ? <Button onClick={() => setNewAccount(true)}>New account</Button> : null}
            <Button variant="primary" onClick={() => setNewJournal(true)} disabled={!canJournal} kbd="N" title={canJournal ? undefined : "Your role can't post journals"}>
              <Plus className="size-3.5" /> New journal
            </Button>
          </>
        }
      >
        <Tabs variant="line" className="mt-5" value={SHOWN_AS[tab] ?? tab} onChange={setTab} tabs={tabs} />
      </PageHeader>

      {tab === "journals" ? (
        <JournalsTab version={version} />
      ) : tab === "assets" ? (
        <AssetsTab version={version} onChanged={bump} />
      ) : tab === "budgets" || tab === "centres" ? (
        <>
          <BudgetsTab version={version} onChanged={bump} />
          <div className="border-t border-line">
            <CostCentresTab version={version} onChanged={bump} />
          </div>
        </>
      ) : tab === "accounts" ? (
        <AccountsTab version={version} />
      ) : tab === "statements" ? (
        <StatementsTab version={version} />
      ) : tab === "gst" ? (
        <GstTab month={month} setMonth={setMonth} version={version} onChanged={bump} />
      ) : (
        <>
          <CloseTab version={version} onChanged={bump} />
          <div className="border-t border-line">
            <RecurringTab version={version} onChanged={bump} />
          </div>
        </>
      )}

      <NewJournalSheet
        open={newJournal}
        onClose={() => {
          setNewJournal(false);
          if (params.get("new")) router.replace(`${pathname}?tab=${tab}`, { scroll: false });
        }}
        onPosted={bump}
      />
      <NewAccountSheet open={newAccount} onClose={() => setNewAccount(false)} onDone={bump} />
    </div>
  );
}
