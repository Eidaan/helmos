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
const TABS: { value: Tab; label: string }[] = [
  { value: "journals", label: "Journals" },
  { value: "recurring", label: "Recurring" },
  { value: "accounts", label: "Accounts" },
  { value: "assets", label: "Fixed assets" },
  { value: "centres", label: "Cost centres" },
  { value: "budgets", label: "Budgets" },
  { value: "statements", label: "Statements" },
  { value: "gst", label: "GST" },
  { value: "close", label: "Close" },
];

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
  const { can } = useSession();
  const tab = (TABS.some((t) => t.value === params.get("tab")) ? params.get("tab") : "journals") as Tab;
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
        title="Books"
        subtitle="Journals, accounts, fixed assets, cost centres, budgets, statements, GST and the month-end close."
        actions={
          <>
            {tab === "accounts" && canAccount ? <Button onClick={() => setNewAccount(true)}>New account</Button> : null}
            <Button variant="primary" onClick={() => setNewJournal(true)} disabled={!canJournal} kbd="N" title={canJournal ? undefined : "Your role can't post journals"}>
              <Plus className="size-3.5" /> New journal
            </Button>
          </>
        }
      >
        <Tabs className="mt-4 -mb-1" value={tab} onChange={setTab} tabs={TABS} />
      </PageHeader>

      {tab === "journals" ? (
        <JournalsTab version={version} />
      ) : tab === "recurring" ? (
        <RecurringTab version={version} onChanged={bump} />
      ) : tab === "assets" ? (
        <AssetsTab version={version} onChanged={bump} />
      ) : tab === "centres" ? (
        <CostCentresTab version={version} onChanged={bump} />
      ) : tab === "budgets" ? (
        <BudgetsTab version={version} onChanged={bump} />
      ) : tab === "accounts" ? (
        <AccountsTab version={version} />
      ) : tab === "statements" ? (
        <StatementsTab version={version} />
      ) : tab === "gst" ? (
        <GstTab month={month} setMonth={setMonth} version={version} onChanged={bump} />
      ) : (
        <CloseTab version={version} onChanged={bump} />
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
