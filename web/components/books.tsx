"use client";

import clsx from "clsx";
import { CheckCircle2, CircleAlert, Download, Printer } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { getCostCentres } from "@/lib/api";
import { money, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { personName } from "@/lib/people";
import { ACCOUNT_TYPES, type AccountType, type CommandOutcome, type CostCentreRow, type GlAccount, type GstHead } from "@/lib/types";
import { INBOX_CHANGED } from "./shell";
import type { useToast } from "./toast";
import { Badge, type Tone } from "./ui";

/* ------------------------------------------------------------------ labels */

export const TYPE_LABEL: Record<AccountType, string> = {
  asset: "Assets",
  liability: "Liabilities",
  equity: "Equity",
  income: "Income",
  expense: "Expenses",
};

export const HEAD_LABEL: Record<GstHead, string> = { igst: "IGST", cgst: "CGST", sgst: "SGST" };

const SOURCE: Record<string, { label: string; tone: Tone }> = {
  invoice: { label: "Invoice", tone: "neutral" },
  payment: { label: "Receipt", tone: "neutral" },
  manual: { label: "Manual", tone: "info" },
  gst_settlement: { label: "GST payment", tone: "accent" },
  recurring: { label: "Recurring", tone: "info" },
  fixed_asset: { label: "Asset added", tone: "neutral" },
  depreciation: { label: "Depreciation", tone: "neutral" },
  asset_disposal: { label: "Asset disposal", tone: "neutral" },
};

export const SOURCE_FILTERS: { value: string; label: string }[] = [
  { value: "all", label: "All" },
  { value: "invoice", label: "Invoices" },
  { value: "payment", label: "Receipts" },
  { value: "manual", label: "Manual" },
  { value: "gst_settlement", label: "GST payments" },
  { value: "recurring", label: "Recurring" },
  { value: "depreciation", label: "Depreciation" },
];

export function sourceLabel(source: string | null | undefined): string {
  if (!source) return "System";
  return SOURCE[source]?.label ?? source.replace(/_/g, " ");
}

export function SourceBadge({ source }: { source: string | null | undefined }) {
  return <Badge tone={source ? (SOURCE[source]?.tone ?? "neutral") : "neutral"}>{sourceLabel(source)}</Badge>;
}

/** Where the document behind a journal lives, when it has a page. */
export function sourceHref(source: string | null | undefined, sourceId: string | null | undefined): string | null {
  if (!source || !sourceId) return null;
  if (source === "invoice") return `/sales/invoices/${sourceId}`;
  if (source === "gst_settlement" && sourceId.startsWith("gst:")) return `/books?tab=gst&month=${sourceId.slice(4, 11)}`;
  if (source === "fixed_asset" || source === "asset_disposal") return `/books/assets/${sourceId}`;
  if (source === "depreciation") return "/books?tab=assets";
  if (source === "recurring") return "/books?tab=recurring";
  return null;
}

/** Manual, recurring and GST journals are reversed here; documents are cancelled from their own page. */
export function canReverseHere(source: string | null | undefined): boolean {
  return source === "manual" || source === "gst_settlement" || source === "recurring";
}

/* ------------------------------------------------------------------ figures */

/** A ledger amount: a dash for zero so the eye finds the real figures. */
export function Amt({ value, className, signed }: { value: unknown; className?: string; signed?: boolean }) {
  const n = toNumber(value);
  if (!Number.isFinite(n) || n === 0) return <span className={clsx("text-fg-subtle", className)}>—</span>;
  return <span className={clsx(signed && n < 0 && "text-danger", className)}>{money(n)}</span>;
}

/** Agrees or does not agree, with the difference when it doesn't. */
export function AgreeBadge({ difference }: { difference: unknown }) {
  const d = toNumber(difference);
  if (Number.isFinite(d) && d === 0) {
    return (
      <Badge tone="ok">
        <CheckCircle2 className="size-3" /> Agrees
      </Badge>
    );
  }
  return (
    <Badge tone="danger">
      <CircleAlert className="size-3" /> Does not agree
    </Badge>
  );
}

/* ------------------------------------------------------------------ inputs */

/** Accounts people may post to: active and not kept by a subledger, grouped by type. */
export function postable(accounts: GlAccount[] | undefined): GlAccount[] {
  return (accounts ?? []).filter((a) => a.is_active && !a.control);
}

export function AccountSelect({
  accounts,
  value,
  onChange,
  placeholder = "Choose an account",
  className,
  invalid,
  label,
}: {
  accounts: GlAccount[];
  value: string;
  onChange: (code: string) => void;
  placeholder?: string;
  className?: string;
  invalid?: boolean;
  label?: string;
}) {
  return (
    <select className={clsx("input", className)} value={value} onChange={(e) => onChange(e.target.value)} aria-invalid={invalid} aria-label={label}>
      <option value="">{placeholder}</option>
      {ACCOUNT_TYPES.map((t) => {
        const rows = accounts.filter((a) => a.type === t);
        if (!rows.length) return null;
        return (
          <optgroup key={t} label={TYPE_LABEL[t]}>
            {rows.map((a) => (
              <option key={a.code} value={a.code}>
                {a.code} {a.name}
              </option>
            ))}
          </optgroup>
        );
      })}
    </select>
  );
}

/* ------------------------------------------------------------------ cost centres */

/** Active cost centres while `open`, or none when the company does not use them. */
export function useCostCentres(open: boolean): CostCentreRow[] {
  const list = useApi(open ? getCostCentres : null, [open]);
  return (list.data?.rows ?? []).filter((c) => c.is_active);
}

/** Cost centres go on income and expense lines only. */
export function takesCentre(type: AccountType | string | undefined): boolean {
  return type === "income" || type === "expense";
}

export function CostCentreSelect({
  centres,
  value,
  onChange,
  className,
  label = "Cost centre",
  blank = "No cost centre",
}: {
  centres: CostCentreRow[];
  value: string;
  onChange: (code: string) => void;
  className?: string;
  label?: string;
  blank?: string;
}) {
  return (
    <select className={clsx("input", className)} value={value} onChange={(e) => onChange(e.target.value)} aria-label={label}>
      <option value="">{blank}</option>
      {centres.map((c) => (
        <option key={c.code} value={c.code}>
          {c.code} {c.name}
        </option>
      ))}
    </select>
  );
}

/** Ready-made periods on the Indian financial year (April to March), ending no later than today. */
export function periodPresets(today: string): { label: string; start: string; end: string }[] {
  const [y, m] = today.split("-").map(Number);
  const pad = (n: number) => String(n).padStart(2, "0");
  const last = (yy: number, mm: number) => new Date(yy, mm, 0).getDate();
  const cap = (d: string) => (d > today ? today : d);
  const fyYear = m >= 4 ? y : y - 1;
  const qStartMonth = [4, 7, 10, 1][Math.floor(((m + 8) % 12) / 3)];
  const qYear = qStartMonth === 1 ? (m >= 1 && m <= 3 ? y : y + 1) : m >= 4 ? y : y - 1;
  const lm = m === 1 ? 12 : m - 1;
  const ly = m === 1 ? y - 1 : y;
  return [
    { label: "This month", start: `${y}-${pad(m)}-01`, end: today },
    { label: "Last month", start: `${ly}-${pad(lm)}-01`, end: `${ly}-${pad(lm)}-${last(ly, lm)}` },
    { label: "This quarter", start: `${qYear}-${pad(qStartMonth)}-01`, end: cap(`${qYear}-${pad(qStartMonth + 2)}-${last(qYear, qStartMonth + 2)}`) },
    { label: "This FY", start: `${fyYear}-04-01`, end: today },
    { label: "Last FY", start: `${fyYear - 1}-04-01`, end: `${fyYear}-03-31` },
  ];
}

export function DateRange({
  start,
  end,
  onChange,
  max,
  presets,
}: {
  start: string;
  end: string;
  onChange: (start: string, end: string) => void;
  max?: string;
  presets?: boolean;
}) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[13px] text-fg-muted">
      <div className="flex items-center gap-2">
        <div className="w-[152px]">
          <input className="input" type="date" aria-label="From" value={start} max={end || max} onChange={(e) => onChange(e.target.value, end)} />
        </div>
        <span>to</span>
        <div className="w-[152px]">
          <input className="input" type="date" aria-label="To" value={end} min={start} max={max} onChange={(e) => onChange(start, e.target.value)} />
        </div>
      </div>
      {presets && max ? (
        <div className="no-print flex flex-wrap gap-1">
          {periodPresets(max).map((p) => {
            const on = p.start === start && p.end === end;
            return (
              <button
                key={p.label}
                type="button"
                onClick={() => onChange(p.start, p.end)}
                className={clsx("rounded-md px-2 py-1 text-[12px] transition-colors", on ? "bg-bg-muted text-fg" : "text-fg-muted hover:bg-bg-hover hover:text-fg")}
              >
                {p.label}
              </button>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}

/** Export and print, for any report card. */
export function ReportActions({ onCsv }: { onCsv?: () => void }) {
  return (
    <div className="no-print flex items-center gap-1">
      {onCsv ? (
        <button type="button" onClick={onCsv} className="inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-[12px] text-fg-muted transition-colors hover:bg-bg-hover hover:text-fg">
          <Download className="size-3.5" /> CSV
        </button>
      ) : null}
      <button type="button" onClick={() => window.print()} className="inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-[12px] text-fg-muted transition-colors hover:bg-bg-hover hover:text-fg">
        <Printer className="size-3.5" /> Print
      </button>
    </div>
  );
}

/* ------------------------------------------------------------------ command outcomes */

type Toast = ReturnType<typeof useToast>;

/**
 * Report a command's outcome. Waiting on an approval is a normal result, never an error.
 * Returns true when the command ran.
 */
export function reportOutcome(toast: Toast, out: CommandOutcome<unknown>, done: { title: string; body?: string; href?: string; hrefLabel?: string }): boolean {
  if (out.status === "pending_approval") {
    window.dispatchEvent(new Event(INBOX_CHANGED));
    toast.show({
      tone: "info",
      title: "Sent for approval to a finance head",
      body: out.rules.join(" ") || "It's in the Agent Inbox and runs once approved.",
      href: out.inbox_item_id ? `/?item=${out.inbox_item_id}` : undefined,
      hrefLabel: "Open the inbox item",
    });
    return false;
  }
  toast.show({ tone: "ok", ...done });
  return true;
}

/* ------------------------------------------------------------------ small layout bits */

export function FigureRow({ label, value, strong, muted, hint }: { label: ReactNode; value: ReactNode; strong?: boolean; muted?: boolean; hint?: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4">
      <span className={clsx(strong ? "font-medium" : "text-fg-muted")}>
        {label}
        {hint ? <span className="ml-1.5 text-[12px] text-fg-subtle">{hint}</span> : null}
      </span>
      <span className={clsx("num", strong && "font-medium", muted && "text-fg-muted")}>{value}</span>
    </div>
  );
}

export function AccountLink({ code, name, className }: { code: string; name?: string; className?: string }) {
  return (
    <Link href={`/books/accounts/${encodeURIComponent(code)}`} className={clsx("group inline-flex min-w-0 items-baseline gap-2 hover:underline", className)}>
      <span className="font-mono text-[12px] text-fg-subtle">{code}</span>
      {name ? <span className="truncate">{name}</span> : null}
    </Link>
  );
}

/** user:… -> their name, agent:books_watch -> Books watch agent, system -> Helmos. */
export function actorName(key: string | null | undefined): string {
  if (!key) return "—";
  if (key.startsWith("agent:")) return `${key.slice(6).replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase())} agent`;
  if (key.startsWith("user:")) return personName(key) ?? "A former colleague";
  if (key.startsWith("mcp:")) return `${personName(`user:${key.slice(4)}`) ?? "A person"}'s assistant`;
  return "Helmos";
}
