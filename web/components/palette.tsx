"use client";

import clsx from "clsx";
import {
  ArrowRight,
  Banknote,
  BookOpen,
  Bot,
  CornerDownLeft,
  Factory,
  FileText,
  FolderKanban,
  Gauge,
  Inbox,
  LayoutDashboard,
  ReceiptIndianRupee,
  ScrollText,
  Search,
  ShieldCheck,
  ShoppingCart,
  SlidersHorizontal,
  Sparkles,
  Users,
} from "lucide-react";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ApiError, ask, listCustomers, listDocs } from "@/lib/api";
import { date, money } from "@/lib/format";
import { useSession } from "@/lib/session";
import type { AskAnswer, Customer, CustomerDetail, DocKind, TopOverdue } from "@/lib/types";
import { Kbd, Spinner } from "./ui";

interface Entry {
  id: string;
  group: "Ask" | "Pages" | "Customers" | "Documents";
  label: string;
  hint?: string;
  icon: ReactNode;
  keywords?: string;
  href?: string;
  ask?: boolean;
  /** Shown only when the user holds at least one of these permissions. */
  anyOf?: string[];
}

const PAGES: Entry[] = [
  { id: "p-inbox", group: "Pages", label: "Inbox", href: "/", icon: <Inbox className="size-4" />, keywords: "home approvals" },
  { id: "p-today", group: "Pages", label: "Today", href: "/today", icon: <LayoutDashboard className="size-4" />, keywords: "dashboard numbers" },
  { id: "p-quotes", group: "Pages", label: "Quotes", href: "/sales?tab=quotes", icon: <FileText className="size-4" /> },
  { id: "p-orders", group: "Pages", label: "Sales orders", href: "/sales?tab=sales_orders", icon: <FileText className="size-4" />, keywords: "so" },
  { id: "p-invoices", group: "Pages", label: "Invoices", href: "/sales?tab=invoices", icon: <ReceiptIndianRupee className="size-4" />, keywords: "bills" },
  { id: "p-payments", group: "Pages", label: "Payments", href: "/sales?tab=payments", icon: <ReceiptIndianRupee className="size-4" />, keywords: "receipts" },
  { id: "p-customers", group: "Pages", label: "Customers", href: "/sales?tab=customers", icon: <Users className="size-4" /> },
  { id: "p-new-so", group: "Pages", label: "New sales order", href: "/sales?tab=sales_orders&new=1", icon: <FileText className="size-4" />, keywords: "create order" },
  { id: "p-buy", group: "Pages", label: "Buy", href: "/buy", icon: <ShoppingCart className="size-4" />, keywords: "purchasing procure payables owed suppliers aging msme due", anyOf: ["read:p2p.bills"] },
  { id: "p-purchase-orders", group: "Pages", label: "Purchase orders", href: "/buy/orders", icon: <ShoppingCart className="size-4" />, keywords: "po purchasing buy receive goods grn", anyOf: ["read:p2p.orders"] },
  { id: "p-new-purchase-order", group: "Pages", label: "New purchase order", href: "/buy/orders?new=1", icon: <ShoppingCart className="size-4" />, keywords: "create po purchasing buy", anyOf: ["p2p.create_purchase_order"] },
  { id: "p-purchase-bills", group: "Pages", label: "Supplier bills", href: "/buy/bills", icon: <ShoppingCart className="size-4" />, keywords: "purchase invoices payables three way match exceptions", anyOf: ["read:p2p.bills"] },
  { id: "p-new-purchase-bill", group: "Pages", label: "New supplier bill", href: "/buy/bills?new=1", icon: <ShoppingCart className="size-4" />, keywords: "book purchase invoice expense", anyOf: ["p2p.create_bill"] },
  { id: "p-suppliers", group: "Pages", label: "Suppliers", href: "/buy/suppliers", icon: <ShoppingCart className="size-4" />, keywords: "vendors creditors purchasing bank details", anyOf: ["read:p2p.suppliers"] },
  { id: "p-new-supplier", group: "Pages", label: "New supplier", href: "/buy/suppliers?new=1", icon: <ShoppingCart className="size-4" />, keywords: "add vendor creditor", anyOf: ["p2p.create_supplier"] },
  { id: "p-supplier-payments", group: "Pages", label: "Supplier payments", href: "/buy/payments", icon: <ShoppingCart className="size-4" />, keywords: "paid vendors payment run", anyOf: ["read:p2p.payments"] },
  { id: "p-supplier-tds", group: "Pages", label: "TDS on supplier bills", href: "/buy/tds", icon: <ShoppingCart className="size-4" />, keywords: "tax deducted at source challan deposit 194c 194j 194q", anyOf: ["read:p2p.tds"] },
  { id: "p-journals", group: "Pages", label: "Journals", href: "/books?tab=journals", icon: <BookOpen className="size-4" />, keywords: "books gl ledger entries" },
  { id: "p-new-journal", group: "Pages", label: "New journal", href: "/books?tab=journals&new=1", icon: <BookOpen className="size-4" />, keywords: "post entry jv" },
  { id: "p-accounts", group: "Pages", label: "Chart of accounts", href: "/books?tab=accounts", icon: <BookOpen className="size-4" />, keywords: "books gl ledger coa" },
  { id: "p-statements", group: "Pages", label: "Profit and loss, balance sheet", href: "/books?tab=statements", icon: <BookOpen className="size-4" />, keywords: "statements pnl p&l trial balance" },
  { id: "p-gst", group: "Pages", label: "GST summary", href: "/books?tab=gst", icon: <BookOpen className="size-4" />, keywords: "tax return gstr pay" },
  { id: "p-close", group: "Pages", label: "Close the books", href: "/books?tab=close", icon: <BookOpen className="size-4" />, keywords: "period lock month end" },
  { id: "p-banking", group: "Pages", label: "Banking", href: "/banking", icon: <Banknote className="size-4" />, keywords: "bank statements reconciliation reconcile cash accounts match", anyOf: ["read:conn.bank"] },
  { id: "p-import-statement", group: "Pages", label: "Import bank statement", href: "/banking?import=1", icon: <Banknote className="size-4" />, keywords: "bank statement csv upload reconcile", anyOf: ["conn.import_bank_statement"] },
  { id: "p-tally", group: "Pages", label: "Tally import", href: "/banking/tally", icon: <Banknote className="size-4" />, keywords: "tally masters xml customers items ledgers opening balances migrate", anyOf: ["conn.import_tally"] },
  { id: "p-make", group: "Pages", label: "Make", href: "/make", icon: <Factory className="size-4" />, keywords: "manufacturing production plan what to make shortages wip" },
  { id: "p-work-orders", group: "Pages", label: "Work orders", href: "/make/work-orders", icon: <Factory className="size-4" />, keywords: "manufacturing production wo jobs" },
  { id: "p-new-work-order", group: "Pages", label: "New work order", href: "/make/work-orders?new=1", icon: <Factory className="size-4" />, keywords: "create manufacturing production wo" },
  { id: "p-boms", group: "Pages", label: "Bills of materials", href: "/make/boms", icon: <Factory className="size-4" />, keywords: "bom recipe components cost manufacturing" },
  { id: "p-new-bom", group: "Pages", label: "New bill of materials", href: "/make/boms?new=1", icon: <Factory className="size-4" />, keywords: "create bom recipe components" },
  { id: "p-projects", group: "Pages", label: "Projects", href: "/projects", icon: <FolderKanban className="size-4" />, keywords: "jobs clients engagements budget billing milestones", anyOf: ["read:proj.projects"] },
  { id: "p-new-project", group: "Pages", label: "New project", href: "/projects?new=1", icon: <FolderKanban className="size-4" />, keywords: "create open job engagement client", anyOf: ["proj.create_project"] },
  { id: "p-time", group: "Pages", label: "Time", href: "/projects/time", icon: <FolderKanban className="size-4" />, keywords: "timesheets hours approve project", anyOf: ["read:proj.time"] },
  { id: "p-log-time", group: "Pages", label: "Log time", href: "/projects/time?new=1", icon: <FolderKanban className="size-4" />, keywords: "timesheet hours project", anyOf: ["proj.log_time"] },
  { id: "p-people", group: "Pages", label: "People", href: "/people", icon: <Users className="size-4" />, keywords: "hr staff team headcount employees", anyOf: ["read:hr.employees"] },
  { id: "p-employees", group: "Pages", label: "Employees", href: "/people/employees", icon: <Users className="size-4" />, keywords: "hr staff people team", anyOf: ["read:hr.employees"] },
  { id: "p-new-employee", group: "Pages", label: "Add employee", href: "/people/employees?new=1", icon: <Users className="size-4" />, keywords: "hr hire new joiner staff", anyOf: ["hr.create_employee"] },
  { id: "p-leave", group: "Pages", label: "Leave", href: "/people/leave", icon: <Users className="size-4" />, keywords: "hr holiday time off absence approve", anyOf: ["read:hr.leave"] },
  { id: "p-new-leave", group: "Pages", label: "Request leave", href: "/people/leave?new=1", icon: <Users className="size-4" />, keywords: "hr holiday time off absence", anyOf: ["hr.request_leave"] },
  { id: "p-payroll", group: "Pages", label: "Payroll", href: "/people/payroll", icon: <Users className="size-4" />, keywords: "salaries salary pay run register wages", anyOf: ["read:pay.salaries"] },
  { id: "p-new-payroll", group: "Pages", label: "Prepare payroll", href: "/people/payroll?new=1", icon: <Users className="size-4" />, keywords: "salaries run month wages", anyOf: ["read:pay.salaries"] },
  { id: "p-statutory", group: "Pages", label: "Statutory dues", href: "/people/statutory", icon: <Users className="size-4" />, keywords: "pf esi pt professional tax tds challan epf", anyOf: ["read:pay.statutory"] },
  { id: "p-agents", group: "Pages", label: "Agents", href: "/agents", icon: <Bot className="size-4" />, keywords: "trust autonomy" },
  { id: "p-trust", group: "Pages", label: "Trust", href: "/trust", icon: <Gauge className="size-4" />, keywords: "agents autonomy approval override eval cost" },
  { id: "p-setup", group: "Pages", label: "Setup", href: "/setup", icon: <SlidersHorizontal className="size-4" />, keywords: "settings configuration describe company pack" },
  { id: "p-rules", group: "Pages", label: "Approval rules", href: "/setup/rules", icon: <SlidersHorizontal className="size-4" />, keywords: "settings approval matrix sign off" },
  { id: "p-fields", group: "Pages", label: "Custom fields", href: "/setup/fields", icon: <SlidersHorizontal className="size-4" />, keywords: "settings customer item fields" },
  { id: "p-audit", group: "Pages", label: "Audit trail", href: "/audit", icon: <ShieldCheck className="size-4" />, keywords: "log verify" },
];

const KIND_LABEL: Record<DocKind, string> = { quotes: "Quote", sales_orders: "Sales order", invoices: "Invoice", credit_notes: "Credit note" };

/** Customers and documents, kept for one person in one company. Someone else signing in on the
    same open page starts with nothing. */
let cache: { owner: string; entries: Entry[] } | null = null;

async function loadEntries(owner: string): Promise<Entry[]> {
  if (cache?.owner === owner) return cache.entries;
  const out: Entry[] = [];
  const [customers, ...docs] = await Promise.allSettled([
    listCustomers(),
    listDocs("quotes"),
    listDocs("sales_orders"),
    listDocs("invoices"),
  ]);
  if (customers.status === "fulfilled") {
    for (const c of customers.value) {
      out.push({
        id: `c-${c.id}`,
        group: "Customers",
        label: c.name,
        hint: c.code,
        keywords: [c.code, c.gstin, ...(c.aliases ?? [])].join(" "),
        href: `/sales/customers/${c.id}`,
        icon: <Users className="size-4" />,
      });
    }
  }
  const kinds: DocKind[] = ["quotes", "sales_orders", "invoices"];
  docs.forEach((r, i) => {
    if (r.status !== "fulfilled") return;
    for (const d of r.value) {
      out.push({
        id: `d-${d.id}`,
        group: "Documents",
        label: d.number,
        hint: `${KIND_LABEL[kinds[i]]} · ${d.customer_name}`,
        keywords: d.customer_name,
        href: `/sales/${kinds[i]}/${d.id}`,
        icon: <FileText className="size-4" />,
      });
    }
  });
  cache = { owner, entries: out };
  return out;
}

export function invalidatePaletteCache() {
  cache = null;
}

function looksLikeQuestion(q: string): boolean {
  return /\?$/.test(q.trim()) || /^(how|what|who|which|when|why|is|are|does|do|show|list|tell)\b/i.test(q.trim()) || q.trim().split(/\s+/).length >= 4;
}

type AskState = { status: "idle" } | { status: "loading"; q: string } | { status: "done"; q: string; answer: AskAnswer } | { status: "error"; q: string; message: string };

export function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const router = useRouter();
  const { can, me, userKey } = useSession();
  const owner = `${me.company.id}:${userKey}`;
  const pages = useMemo(() => PAGES.filter((p) => !p.anyOf || p.anyOf.some((x) => can(x))), [can]);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const [entries, setEntries] = useState<Entry[]>([]);
  const [loading, setLoading] = useState(false);
  const [askState, setAskState] = useState<AskState>({ status: "idle" });
  const input = useRef<HTMLInputElement>(null);
  const list = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    setQuery("");
    setActive(0);
    setAskState({ status: "idle" });
    window.setTimeout(() => input.current?.focus(), 10);
    setLoading(true);
    setEntries([]);
    loadEntries(owner)
      .then(setEntries)
      .finally(() => setLoading(false));
  }, [open, owner]);

  const results = useMemo<Entry[]>(() => {
    const q = query.trim().toLowerCase();
    const askEntry: Entry | null = q
      ? { id: "ask", group: "Ask", label: `Ask: "${query.trim()}"`, icon: <Sparkles className="size-4" />, ask: true }
      : null;
    if (!q) return pages;
    const words = q.split(/\s+/);
    const match = (e: Entry) => {
      const hay = `${e.label} ${e.hint ?? ""} ${e.keywords ?? ""}`.toLowerCase();
      return words.every((w) => hay.includes(w));
    };
    const found = pages.filter(match);
    const customers = entries.filter((e) => e.group === "Customers" && match(e)).slice(0, 6);
    const docs = entries.filter((e) => e.group === "Documents" && match(e)).slice(0, 8);
    const rest = [...found, ...customers, ...docs];
    if (!askEntry) return rest;
    return looksLikeQuestion(q) || rest.length === 0 ? [askEntry, ...rest] : [...rest, askEntry];
  }, [query, entries, pages]);

  useEffect(() => setActive(0), [query]);

  useEffect(() => {
    list.current?.querySelector<HTMLElement>(`[data-index="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [active]);

  const runAsk = useCallback(async (q: string) => {
    setAskState({ status: "loading", q });
    try {
      const res = await ask(q);
      if (res.answer) setAskState({ status: "done", q, answer: res.answer });
      else setAskState({ status: "error", q, message: "The ask agent had no answer." });
    } catch (e) {
      setAskState({ status: "error", q, message: e instanceof ApiError ? e.friendly : String(e) });
    }
  }, []);

  const choose = useCallback(
    (e: Entry | undefined) => {
      if (!e) return;
      if (e.ask) {
        void runAsk(query.trim());
        return;
      }
      if (e.href) {
        router.push(e.href);
        onClose();
      }
    },
    [onClose, query, router, runAsk],
  );

  if (!open) return null;

  const onKey = (ev: React.KeyboardEvent) => {
    if (ev.key === "ArrowDown") {
      ev.preventDefault();
      setActive((a) => Math.min(results.length - 1, a + 1));
    } else if (ev.key === "ArrowUp") {
      ev.preventDefault();
      setActive((a) => Math.max(0, a - 1));
    } else if (ev.key === "Enter") {
      ev.preventDefault();
      choose(results[active]);
    } else if (ev.key === "Escape") {
      ev.preventDefault();
      ev.stopPropagation();
      onClose();
    }
  };

  let lastGroup = "";
  return (
    <div className="fixed inset-0 z-[55] flex items-start justify-center px-3 pt-[12vh]" role="dialog" aria-modal="true" aria-label="Command palette">
      <div className="absolute inset-0 bg-overlay anim-fade" onClick={onClose} />
      <div className="relative w-full max-w-[620px] overflow-hidden rounded-xl border border-line bg-bg-elevated shadow-[0_8px_24px_rgba(0,0,0,0.08)] shadow-black/20 anim-pop" onKeyDown={onKey}>
        <div className="flex items-center gap-2.5 border-b border-line px-4">
          <Search className="size-4 text-fg-subtle" />
          <input
            ref={input}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Jump to a page, customer or document, or ask a question"
            className="h-12 flex-1 bg-transparent text-[14px] outline-none placeholder:text-fg-subtle"
            aria-label="Search or ask"
          />
          {loading ? <Spinner className="size-3.5" /> : <Kbd>esc</Kbd>}
        </div>

        {askState.status !== "idle" ? <AskPanel state={askState} onNavigate={(href) => {
              router.push(href);
              onClose();
            }} /> : null}

        <div ref={list} className="scroll-thin max-h-[50vh] overflow-y-auto p-1.5" role="listbox">
          {results.length === 0 ? <div className="px-3 py-6 text-center text-[13px] text-fg-muted">Nothing matches.</div> : null}
          {results.map((e, i) => {
            const header = e.group !== lastGroup ? e.group : null;
            lastGroup = e.group;
            return (
              <div key={e.id}>
                {header ? <div className="px-2.5 pt-2 pb-1 text-[11px] font-medium text-fg-muted">{header}</div> : null}
                <button
                  data-index={i}
                  role="option"
                  aria-selected={i === active}
                  onMouseMove={() => setActive(i)}
                  onClick={() => choose(e)}
                  className={clsx(
                    "flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left text-[14px]",
                    i === active ? "bg-bg-hover" : "",
                    e.ask && "text-accent",
                  )}
                >
                  <span className={clsx("text-fg-subtle", e.ask && "text-accent")}>{e.icon}</span>
                  <span className="min-w-0 flex-1 truncate">{e.label}</span>
                  {e.hint ? <span className="truncate text-[12px] text-fg-subtle">{e.hint}</span> : null}
                  {i === active ? <CornerDownLeft className="size-3.5 text-fg-subtle" /> : null}
                </button>
              </div>
            );
          })}
        </div>
        <div className="flex items-center gap-3 border-t border-line px-4 py-2 text-[12px] text-fg-subtle">
          <span className="flex items-center gap-1">
            <Kbd>↑</Kbd>
            <Kbd>↓</Kbd> move
          </span>
          <span className="flex items-center gap-1">
            <Kbd>↵</Kbd> open or ask
          </span>
          <span className="ml-auto">Try &ldquo;how much does Konkan owe?&rdquo;</span>
        </div>
      </div>
    </div>
  );
}

function isCustomer(d: unknown): d is CustomerDetail {
  return !!d && typeof d === "object" && "credit_limit" in d && "id" in d;
}

function AskPanel({ state, onNavigate }: { state: AskState; onNavigate: (href: string) => void }) {
  if (state.status === "idle") return null;
  return (
    <div className="border-b border-line bg-bg-subtle px-4 py-3 anim-fade">
      <div className="mb-1.5 flex items-center gap-1.5 text-[12px] font-medium text-fg-muted">
        <Sparkles className="size-3.5 text-accent" /> Ask agent
        {state.status === "done" ? <span className="font-normal normal-case">· {state.answer.intent}</span> : null}
      </div>
      {state.status === "loading" ? (
        <div className="flex items-center gap-2 text-[13px] text-fg-muted">
          <Spinner className="size-3.5" /> Thinking about &ldquo;{state.q}&rdquo;
        </div>
      ) : state.status === "error" ? (
        <div className="text-[13px] text-danger">{state.message}</div>
      ) : (
        <div className="space-y-2">
          <p className="text-[14px] leading-relaxed">{state.answer.text}</p>
          <AnswerData answer={state.answer} onNavigate={onNavigate} />
        </div>
      )}
    </div>
  );
}

function AnswerData({ answer, onNavigate }: { answer: AskAnswer; onNavigate: (href: string) => void }) {
  const d = answer.data;
  if (answer.intent === "customer" && isCustomer(d)) {
    return (
      <div className="space-y-1">
        {(d.open_invoices ?? []).slice(0, 4).map((inv) => (
          <button key={inv.id} onClick={() => onNavigate(`/sales/invoices/${inv.id}`)} className="flex w-full items-center gap-3 rounded px-1.5 py-1 text-left text-[13px] hover:bg-bg-hover">
            <span className="font-medium">{inv.number}</span>
            <span className="text-fg-subtle">due {date(inv.due_date)}</span>
            <span className="num ml-auto">{money(inv.outstanding)}</span>
          </button>
        ))}
        <button onClick={() => onNavigate(`/sales/customers/${d.id}`)} className="inline-flex items-center gap-1 text-[13px] font-medium text-accent hover:underline">
          Open {(d as Customer).name} <ArrowRight className="size-3" />
        </button>
      </div>
    );
  }
  if (answer.intent === "ageing" && d && typeof d === "object" && "top" in d) {
    const top = (d as { top: TopOverdue[] }).top ?? [];
    return (
      <div className="space-y-1">
        {top.map((t) => (
          <button key={t.id} onClick={() => onNavigate(`/sales/invoices/${t.id}`)} className="flex w-full items-center gap-3 rounded px-1.5 py-1 text-left text-[13px] hover:bg-bg-hover">
            <span className="font-medium">{t.number}</span>
            <span className="truncate text-fg-subtle">{t.customer_name}</span>
            <span className="text-danger">{t.overdue_days}d</span>
            <span className="num ml-auto">{money(t.outstanding)}</span>
          </button>
        ))}
        <button onClick={() => onNavigate("/today")} className="inline-flex items-center gap-1 text-[13px] font-medium text-accent hover:underline">
          See ageing <ArrowRight className="size-3" />
        </button>
      </div>
    );
  }
  if (answer.intent === "sales") {
    return (
      <button onClick={() => onNavigate("/today")} className="inline-flex items-center gap-1 text-[13px] font-medium text-accent hover:underline">
        Open Today <ArrowRight className="size-3" />
      </button>
    );
  }
  return (
    <div className="flex items-center gap-1 text-[12px] text-fg-subtle">
      <ScrollText className="size-3.5" /> Read-only: the ask agent never changes anything.
    </div>
  );
}
