"use client";

import clsx from "clsx";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useMemo } from "react";
import { humanize, toNumber } from "@/lib/format";
import { useSession } from "@/lib/session";
import type { BankAccount, BankLineStatus, BankMatchHow, ImportRecord } from "@/lib/types";
import { Badge, Tabs, type Tone } from "./ui";

/* ------------------------------------------------------------------ permissions and sections */

export const BANK_READ = "read:conn.bank";
export const IMPORTS_READ = "read:conn.imports";
export const CAN_IMPORT_STATEMENT = "conn.import_bank_statement";
export const CAN_AUTO_MATCH = "conn.auto_match_bank";
export const CAN_MATCH = "conn.match_bank_line";
export const CAN_UNMATCH = "conn.unmatch_bank_line";
export const CAN_IGNORE = "conn.ignore_bank_line";
export const CAN_IMPORT_TALLY = "conn.import_tally";

type BankingTab = "/banking" | "/banking/tally";
const SECTIONS: { value: BankingTab; label: string; perm: string }[] = [
  { value: "/banking", label: "Statements", perm: BANK_READ },
  { value: "/banking/tally", label: "Tally import", perm: CAN_IMPORT_TALLY },
];

export function useBankingSections() {
  const { can } = useSession();
  return useMemo(() => SECTIONS.filter((s) => can(s.perm)), [can]);
}

/** The tabs under the Banking header; each is its own page. Hidden when there is only one. */
export function BankingTabs({ className }: { className?: string }) {
  const pathname = usePathname();
  const router = useRouter();
  const sections = useBankingSections();
  if (sections.length < 2) return null;
  const value: BankingTab = pathname.startsWith("/banking/tally") ? "/banking/tally" : "/banking";
  return <Tabs className={className} value={value} onChange={(v) => router.push(v)} tabs={sections.map(({ value: v, label }) => ({ value: v, label }))} />;
}

/* ------------------------------------------------------------------ labels */

const LINE_STATUS: Record<BankLineStatus, { label: string; tone: Tone }> = {
  open: { label: "Open", tone: "info" },
  matched: { label: "Matched", tone: "ok" },
  ignored: { label: "Ignored", tone: "neutral" },
};

export function BankLineStatusBadge({ status }: { status: string }) {
  const s = LINE_STATUS[status as BankLineStatus] ?? { label: humanize(status), tone: "neutral" as Tone };
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

export const MATCH_HOW: Record<BankMatchHow, string> = { auto: "Matched automatically", manual: "Matched by hand" };
export const matchHowLabel = (how: string | null | undefined) => (how ? (MATCH_HOW[how as BankMatchHow] ?? humanize(how)) : "Matched");

export const DATE_ORDER_LABEL: Record<"dmy" | "mdy", string> = {
  dmy: "Day first (03/04/2026 is 3 April)",
  mdy: "Month first (03/04/2026 is 4 March)",
};

const IMPORT_KIND: Record<string, string> = { bank_statement: "Bank statement", tally: "Tally masters" };
export const importKindLabel = (kind: string) => IMPORT_KIND[kind] ?? humanize(kind);

/** A one-line account of what an import brought in, from its free-form summary. */
export function importSummary(r: ImportRecord): string {
  const s = r.summary ?? {};
  const n = (k: string) => (typeof s[k] === "number" ? (s[k] as number) : null);
  const parts: string[] = [];
  if (r.kind === "bank_statement") {
    const lines = n("lines");
    const skipped = n("skipped");
    const breaks = n("breaks");
    if (lines !== null) parts.push(`${lines} ${lines === 1 ? "line" : "lines"}`);
    if (skipped) parts.push(`${skipped} already imported`);
    if (breaks) parts.push(`${breaks} balance ${breaks === 1 ? "break" : "breaks"}`);
  } else if (r.kind === "tally") {
    const customers = n("customers");
    const items = n("items");
    const skipped = n("skipped");
    if (customers !== null) parts.push(`${customers} ${customers === 1 ? "customer" : "customers"}`);
    if (items !== null) parts.push(`${items} ${items === 1 ? "item" : "items"}`);
    if (skipped) parts.push(`${skipped} skipped`);
  } else {
    for (const [k, v] of Object.entries(s)) if (typeof v === "number" || typeof v === "string") parts.push(`${humanize(k).toLowerCase()} ${v}`);
  }
  return parts.join(", ") || "—";
}

/** user:… and mcp:… are people, agent:… agents, anything else Helmos. */
export function importedBy(key: string | null | undefined): string {
  if (!key) return "—";
  if (key.startsWith("mcp:")) return "A person's assistant";
  if (key.startsWith("user:")) return "A person";
  if (key.startsWith("agent:")) return `${humanize(key.slice(6))} agent`;
  return "Helmos";
}

/** "Matched 12 of 40" as a quiet ratio. */
export function MatchedRatio({ matched, ignored, lines, className }: { matched: number; ignored: number; lines: number; className?: string }) {
  const settled = matched + ignored;
  const r = lines ? settled / lines : 0;
  return (
    <span className={clsx("inline-flex items-center gap-2", className)}>
      <span className="relative h-1.5 w-16 overflow-hidden rounded-full bg-bg-muted">
        <span className={clsx("absolute inset-y-0 left-0 rounded-full", r >= 1 ? "bg-ok" : "bg-fg-subtle")} style={{ width: `${Math.min(1, r) * 100}%` }} />
      </span>
      <span className="text-[12px] text-fg-muted tabular-nums">
        {settled} of {lines}
      </span>
    </span>
  );
}

/* ------------------------------------------------------------------ links */

export const statementHref = (id: string) => `/banking/${encodeURIComponent(id)}`;
export const journalHref = (id: string) => `/books/journals/${id}`;

export function JournalLink({ id, number, className }: { id: string; number: string; className?: string }) {
  return (
    <Link href={journalHref(id)} onClick={(e) => e.stopPropagation()} className={clsx("font-mono text-[13px] hover:underline", className)}>
      {number}
    </Link>
  );
}

/** Name of an account by its code, with the code when the name is unknown. */
export function accountName(accounts: BankAccount[] | undefined, code: string): string {
  return accounts?.find((a) => a.code === code)?.name ?? code;
}

/** A non-zero amount, for the in or out column. */
export const nonZero = (v: unknown) => {
  const n = toNumber(v);
  return Number.isFinite(n) && n !== 0;
};
