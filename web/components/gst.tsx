"use client";

import clsx from "clsx";
import { ChevronRight } from "lucide-react";
import { usePathname, useRouter } from "next/navigation";
import { useMemo, useState, type ReactNode } from "react";
import { isoDay, money, monthLabel, previousMonthEnd, toNumber } from "@/lib/format";
import { useSession } from "@/lib/session";
import type { EInvoiceStatus, EWayStatus, Gstr2bDiff, Gstr2bStatus, GstReturnKind, GstReturnRow, IrnCancelReason } from "@/lib/types";
import { Badge, Tabs, type Tone } from "./ui";

/* ------------------------------------------------------------------ sections */

type GstTab = "/gst" | "/gst/einvoices" | "/gst/eway-bills" | "/gst/gstr1" | "/gst/gstr3b" | "/gst/purchases" | "/gst/gstr2b" | "/gst/returns" | "/gst/tds";

/** Each tab and the read permission it needs. */
export const GST_SECTIONS: { value: GstTab; label: string; perm: string; group?: string }[] = [
  { value: "/gst", label: "Overview", perm: "read:gst.returns" },
  { value: "/gst/gstr1", label: "GSTR-1", perm: "read:gst.returns", group: "Returns" },
  { value: "/gst/gstr3b", label: "GSTR-3B", perm: "read:gst.returns", group: "Returns" },
  { value: "/gst/returns", label: "Filed", perm: "read:gst.returns", group: "Returns" },
  { value: "/gst/gstr2b", label: "GSTR-2B match", perm: "read:gst.purchases", group: "Purchase credit" },
  { value: "/gst/purchases", label: "Purchase register", perm: "read:gst.purchases", group: "Purchase credit" },
  { value: "/gst/einvoices", label: "E-invoices", perm: "read:gst.einvoices", group: "E-invoices" },
  { value: "/gst/eway-bills", label: "E-way bills", perm: "read:gst.einvoices", group: "E-invoices" },
  { value: "/gst/tds", label: "TDS", perm: "read:gst.returns" },
];

/** The GST tabs this user may open. */
export function useGstSections() {
  const { can } = useSession();
  return useMemo(() => GST_SECTIONS.filter((s) => can(s.perm)), [can]);
}

/** The tabs under the GST header; each is its own page. */
export function GstTabs({ className }: { className?: string }) {
  const pathname = usePathname();
  const router = useRouter();
  const sections = useGstSections();
  const value = GST_SECTIONS.find((s) => s.value !== "/gst" && (pathname === s.value || pathname.startsWith(`${s.value}/`)))?.value ?? "/gst";
  return <Tabs variant="line" className={className} value={value} onChange={(v) => router.push(v)} tabs={sections.map(({ value: v, label, group }) => ({ value: v, label, group }))} />;
}

/* ------------------------------------------------------------------ periods */

/** The month before this one, as 2026-11: the return period being worked on. */
export function lastPeriod(): string {
  return previousMonthEnd(isoDay()).slice(0, 7);
}

/** 2026-11 -> Nov 2026. */
export function periodLabel(period: string | null | undefined): string {
  return period ? monthLabel(period) : "—";
}

export function PeriodInput({
  value,
  onChange,
  label = "Return period",
  max = isoDay().slice(0, 7),
  allowEmpty,
}: {
  value: string;
  onChange: (period: string) => void;
  label?: string;
  max?: string;
  allowEmpty?: boolean;
}) {
  return (
    <div className="w-[168px]">
      <input
        className="input"
        type="month"
        aria-label={label}
        max={max}
        value={value}
        onChange={(e) => {
          if (e.target.value || allowEmpty) onChange(e.target.value);
        }}
      />
    </div>
  );
}

/* ------------------------------------------------------------------ labels */

export const EINVOICE_LABEL: Record<EInvoiceStatus, { label: string; tone: Tone }> = {
  not_prepared: { label: "Not prepared", tone: "neutral" },
  invalid: { label: "Has problems", tone: "danger" },
  ready: { label: "Ready", tone: "info" },
  generated: { label: "Reported", tone: "ok" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};

export function EInvoiceBadge({ status }: { status: EInvoiceStatus | string }) {
  const s = EINVOICE_LABEL[status as EInvoiceStatus] ?? { label: status.replace(/_/g, " "), tone: "neutral" as Tone };
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

export const EWAY_LABEL: Record<EWayStatus, { label: string; tone: Tone }> = {
  part_a: { label: "Part A only", tone: "warn" },
  active: { label: "Active", tone: "ok" },
  expired: { label: "Expired", tone: "danger" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};

export function EWayBadge({ status }: { status: EWayStatus | string }) {
  const s = EWAY_LABEL[status as EWayStatus] ?? { label: status.replace(/_/g, " "), tone: "neutral" as Tone };
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

/** 1234 5678 9012, the way the e-way bill number is printed. */
export function ewayNumber(n: string): string {
  return n.replace(/(\d{4})(?=\d)/g, "$1 ");
}

export const TWOB_LABEL: Record<Gstr2bStatus, { label: string; tone: Tone; hint: string }> = {
  probable: { label: "Probable match", tone: "info", hint: "Same supplier and value, but the number differs. Confirm the link." },
  mismatch: { label: "Amounts differ", tone: "warn", hint: "Matched by number, but an amount or the tax type differs." },
  missing_in_books: { label: "Not in books", tone: "warn", hint: "The supplier reported these; the purchase register does not have them." },
  itc_not_available: { label: "No credit", tone: "neutral", hint: "The portal says credit cannot be taken on these." },
  matched: { label: "Matched", tone: "ok", hint: "Same supplier, number and amounts as the books." },
  accepted: { label: "Difference accepted", tone: "ok", hint: "A person accepted the difference." },
  ignored: { label: "Set aside", tone: "neutral", hint: "A person set these aside with a note." },
};

/** The order 2B groups are shown in: what needs a decision first. */
export const TWOB_ORDER: Gstr2bStatus[] = ["probable", "mismatch", "missing_in_books", "itc_not_available", "matched", "accepted", "ignored"];

export function TwoBBadge({ status }: { status: Gstr2bStatus | string }) {
  const s = TWOB_LABEL[status as Gstr2bStatus] ?? { label: status.replace(/_/g, " "), tone: "neutral" as Tone };
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

/** Lines that still wait on a decision. */
export function twoBOpen(counts: Partial<Record<Gstr2bStatus, number>> | undefined): number {
  if (!counts) return 0;
  return (counts.probable ?? 0) + (counts.mismatch ?? 0) + (counts.missing_in_books ?? 0);
}

export const RETURN_LABEL: Record<GstReturnKind, string> = { gstr1: "GSTR-1", gstr3b: "GSTR-3B" };

export const RETURN_HINT: Record<GstReturnKind, string> = {
  gstr1: "Sales invoices of the month",
  gstr3b: "Summary return and tax payment",
};

export function ReturnStatusBadge({ row }: { row: Pick<GstReturnRow, "status"> }) {
  if (row.status === "filed") return <Badge tone="ok">Filed</Badge>;
  if (row.status === "overdue") return <Badge tone="danger">Overdue</Badge>;
  return <Badge tone="warn">Due</Badge>;
}

export const CANCEL_REASONS: { value: IrnCancelReason; label: string }[] = [
  { value: "duplicate", label: "Duplicate invoice" },
  { value: "data_entry_mistake", label: "Data entry mistake" },
  { value: "order_cancelled", label: "Order cancelled" },
  { value: "other", label: "Other" },
];

/** 5 days, Today, 2 days late. */
export function daysLeftLabel(n: number | null | undefined): string {
  if (n === null || n === undefined) return "—";
  if (n < 0) return `${Math.abs(n).toLocaleString("en-IN")} day${n === -1 ? "" : "s"} late`;
  if (n === 0) return "Today";
  return `${n.toLocaleString("en-IN")} day${n === 1 ? "" : "s"}`;
}

export function daysLeftClass(n: number | null | undefined): string {
  if (n === null || n === undefined) return "text-fg-subtle";
  if (n < 0) return "text-danger";
  if (n <= 3) return "text-warn";
  return "text-fg-muted";
}

/** A GSTIN, set in mono so its 15 characters line up. */
export function Gstin({ value, className }: { value: string | null | undefined; className?: string }) {
  if (!value) return <span className={clsx("text-fg-subtle", className)}>—</span>;
  return <span className={clsx("font-mono text-[12px]", className)}>{value}</span>;
}

/* ------------------------------------------------------------------ 2B differences */

const DIFF_LABEL: Record<string, string> = {
  number: "Invoice number",
  taxable: "Taxable value",
  igst: "IGST",
  cgst: "CGST",
  sgst: "SGST",
  cess: "Cess",
  tax_type: "Tax type",
};

const MONEY_KEYS = new Set(["taxable", "igst", "cgst", "sgst", "cess"]);

function diffValue(key: string, v: string): string {
  if (!MONEY_KEYS.has(key)) return v;
  return money(v, v);
}

/** Field by field, what the portal says against what the books say. */
export function DiffList({ diff }: { diff: Record<string, Gstr2bDiff> | null | undefined }) {
  const keys = Object.keys(diff ?? {});
  if (!diff || !keys.length) return <span className="text-fg-subtle">—</span>;
  return (
    <dl className="grid grid-cols-[auto_auto_auto] items-baseline gap-x-3 gap-y-0.5 text-[12px]">
      {keys.map((k) => (
        <div key={k} className="contents">
          <dt className="text-fg-subtle">{DIFF_LABEL[k] ?? k.replace(/_/g, " ")}</dt>
          <dd className={clsx("whitespace-nowrap", MONEY_KEYS.has(k) && "font-mono tabular-nums")}>
            <span className="text-fg-subtle">2B </span>
            {diffValue(k, diff[k].gstr2b)}
          </dd>
          <dd className={clsx("whitespace-nowrap", MONEY_KEYS.has(k) && "font-mono tabular-nums")}>
            <span className="text-fg-subtle">books </span>
            {diffValue(k, diff[k].books)}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/* ------------------------------------------------------------------ bits */

/** A collapsible block of JSON in mono. */
export function JsonBlock({ title, value, defaultOpen = false, hint }: { title: string; value: unknown; defaultOpen?: boolean; hint?: ReactNode }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className="rounded-xl border border-line bg-bg-elevated">
      <button onClick={() => setOpen((o) => !o)} aria-expanded={open} className="flex h-12 w-full items-center gap-2 px-4 text-left">
        <ChevronRight className={clsx("size-3.5 text-fg-subtle transition-transform", open && "rotate-90")} />
        <span className="text-[14px] font-medium">{title}</span>
        {hint ? <span className="ml-auto truncate text-[12px] text-fg-subtle">{hint}</span> : null}
      </button>
      {open ? (
        <div className="border-t border-line p-4 anim-fade">
          <pre className="scroll-thin max-h-[480px] overflow-auto rounded-md border border-line bg-bg-subtle p-3 font-mono text-[12px] leading-relaxed">{JSON.stringify(value, null, 2)}</pre>
        </div>
      ) : null}
    </div>
  );
}

/** Save a downloaded file through the browser. */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Sum of a few money fields, ignoring blanks. */
export function sumMoney(...vals: unknown[]): number {
  return vals.reduce<number>((s, v) => s + (toNumber(v) || 0), 0);
}

/** Whole days from today to a calendar day: negative when it has passed. */
export function daysUntil(day: string): number {
  const d = new Date(`${day}T00:00:00`);
  const t = new Date(`${isoDay()}T00:00:00`);
  return Math.round((d.getTime() - t.getTime()) / 86400000);
}

/** "Due in 4 days", "Due today", "6 days late", "Filed". */
export function returnTiming(row: Pick<GstReturnRow, "status" | "due_on" | "days_late">): string {
  if (row.status === "filed") return row.days_late > 0 ? `Filed ${row.days_late} day${row.days_late === 1 ? "" : "s"} late` : "Filed on time";
  if (row.status === "overdue") return `${row.days_late} day${row.days_late === 1 ? "" : "s"} late`;
  const n = daysUntil(row.due_on);
  return n <= 0 ? "Due today" : `Due in ${n} day${n === 1 ? "" : "s"}`;
}
