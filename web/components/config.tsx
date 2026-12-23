"use client";

import clsx from "clsx";
import { ChevronRight } from "lucide-react";
import { usePathname, useRouter } from "next/navigation";
import { useMemo, useState, type ReactNode } from "react";
import { ApiError } from "@/lib/api";
import { toNumber } from "@/lib/format";
import { useSession } from "@/lib/session";
import type { CommandOutcome, EvalPoint, TrustWindow } from "@/lib/types";
import { INBOX_CHANGED } from "./shell";
import type { useToast } from "./toast";
import { Badge, Tabs, type Tone } from "./ui";

type Toast = ReturnType<typeof useToast>;

/* ------------------------------------------------------------------ tabs under Setup */

const SETUP_SECTIONS: { value: string; label: string; perm: string; group?: string }[] = [
  { value: "/setup", label: "Describe it", perm: "read:settings.config", group: "Company" },
  { value: "/setup/organisation", label: "Structure", perm: "read:settings.config", group: "Company" },
  { value: "/setup/rules", label: "Approval rules", perm: "read:settings.config", group: "Rules" },
  { value: "/setup/fields", label: "Extra fields", perm: "read:settings.config", group: "Rules" },
  { value: "/setup/access", label: "Users and access", perm: "read:settings.access" },
  { value: "/setup/jobs", label: "Background jobs", perm: "read:settings.jobs" },
];

export function SetupTabs({ className }: { className?: string }) {
  const pathname = usePathname();
  const router = useRouter();
  const { can } = useSession();
  const sections = useMemo(() => SETUP_SECTIONS.filter((s) => can(s.perm)), [can]);
  const value = SETUP_SECTIONS.find((s) => s.value !== "/setup" && (pathname === s.value || pathname.startsWith(`${s.value}/`)))?.value ?? "/setup";
  return <Tabs variant="line" className={className} value={value} onChange={(v) => router.push(v)} tabs={sections.map(({ value: v, label, group }) => ({ value: v, label, group }))} />;
}

/* ------------------------------------------------------------------ command outcomes */

/** Toast what a configuration command did. Returns true when it ran, false when it waits for an approval. */
export function reportChange(toast: Toast, out: CommandOutcome<unknown>, done: { title: string; body?: string }): boolean {
  if (out.status === "pending_approval") {
    window.dispatchEvent(new Event(INBOX_CHANGED));
    toast.show({
      tone: "info",
      title: "Waiting for approval",
      body: out.rules.length ? `An approval rule applies (${out.rules.join(", ")}). It runs once approved.` : "It's in the Inbox and runs once approved.",
      href: out.inbox_item_id ? `/?item=${out.inbox_item_id}` : "/",
      hrefLabel: "Open the inbox item",
    });
    return false;
  }
  toast.show({ tone: "ok", ...done });
  return true;
}

export function errorText(e: unknown): string {
  return e instanceof ApiError ? e.friendly : e instanceof Error ? e.message : String(e);
}

/* ------------------------------------------------------------------ values */

/** A setting's value as a short phrase: Yes/No, a list of names, a field type, or the text itself. */
export function settingValue(v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "boolean") return v ? "On" : "Off";
  if (typeof v === "number") return String(v);
  if (typeof v === "string") return v;
  if (Array.isArray(v)) {
    if (!v.length) return "None";
    return v
      .map((x) => {
        if (x && typeof x === "object") {
          const o = x as Record<string, unknown>;
          return String(o.name ?? o.code ?? o.id ?? JSON.stringify(o));
        }
        return String(x);
      })
      .join(", ");
  }
  if (typeof v === "object") {
    const o = v as Record<string, unknown>;
    if (typeof o.type === "string") return fieldTypeLabel(o);
    return JSON.stringify(o);
  }
  return String(v);
}

/** The custom field type a JSON schema stands for. */
export function fieldTypeOf(schema: Record<string, unknown>): "text" | "number" | "yes_no" | "choice" | "date" {
  if (Array.isArray(schema.enum)) return "choice";
  if (schema.type === "boolean") return "yes_no";
  if (schema.type === "number" || schema.type === "integer") return "number";
  if (schema.format === "date") return "date";
  return "text";
}

export const FIELD_TYPE_LABEL: Record<string, string> = { text: "Text", number: "Number", yes_no: "Yes or no", choice: "Choice", date: "Date" };

export function fieldTypeLabel(schema: Record<string, unknown>): string {
  const t = fieldTypeOf(schema);
  if (t === "choice") return `Choice of ${(schema.enum as unknown[]).length}`;
  if (t === "text" && typeof schema.maxLength === "number") return `Text, up to ${schema.maxLength}`;
  return FIELD_TYPE_LABEL[t];
}

/** How sure the planner or agent was, as a quiet hint. */
export function ConfidenceHint({ value, className }: { value: unknown; className?: string }) {
  const n = toNumber(value);
  if (!Number.isFinite(n)) return <span className={clsx("text-fg-subtle", className)}>—</span>;
  const tone = n >= 0.85 ? "text-fg-muted" : n >= 0.7 ? "text-warn" : "text-danger";
  const word = n >= 0.85 ? "sure" : n >= 0.7 ? "fairly sure" : "unsure";
  return (
    <span className={clsx("text-[12px] tabular-nums", tone, className)} title={`Confidence ${Math.round(n * 100)}%`}>
      {Math.round(n * 100)}% {word}
    </span>
  );
}

/* ------------------------------------------------------------------ decisions */

const DECISION_LABEL: Record<string, { label: string; tone: Tone }> = {
  executed: { label: "ran", tone: "ok" },
  inbox: { label: "to inbox", tone: "warn" },
  flagged: { label: "flagged", tone: "warn" },
  blocked: { label: "blocked", tone: "danger" },
  skipped: { label: "skipped", tone: "neutral" },
  would_run: { label: "would run", tone: "ok" },
  would_wait: { label: "would wait", tone: "warn" },
  would_flag: { label: "would flag", tone: "info" },
};

export function DecisionBadge({ decision }: { decision: string }) {
  const d = DECISION_LABEL[decision] ?? { label: decision.replace(/_/g, " "), tone: "neutral" as Tone };
  return <Badge tone={d.tone}>{d.label}</Badge>;
}

/** "3 ran, 2 to inbox" in the order people read them. */
export function decisionCounts(d: Record<string, number> | undefined): string {
  const order = ["executed", "inbox", "flagged", "blocked", "skipped"];
  const rank = (k: string) => (order.includes(k) ? order.indexOf(k) : order.length);
  const keys = Object.keys(d ?? {}).sort((a, b) => rank(a) - rank(b));
  const parts = keys.filter((k) => (d?.[k] ?? 0) > 0).map((k) => `${d?.[k]} ${DECISION_LABEL[k]?.label ?? k.replace(/_/g, " ")}`);
  return parts.join(", ") || "—";
}

/** Edited or rejected, of the proposals people reviewed in the window. */
export function overrideRate(w: TrustWindow): number | null {
  return w.reviewed ? (w.edited + w.rejected) / w.reviewed : null;
}

/* ------------------------------------------------------------------ eval trend */

/** Latest eval score and its change against the run before it. */
export function EvalLatest({ trend }: { trend: EvalPoint[] }) {
  if (!trend.length) return <span className="text-fg-subtle">—</span>;
  const last = trend[trend.length - 1];
  const prev = trend.length > 1 ? trend[trend.length - 2] : null;
  const score = Math.round(last.score * 100);
  const delta = prev ? Math.round((last.score - prev.score) * 100) : null;
  return (
    <span className="tabular-nums" title={`${last.suite}: ${last.passed} of ${last.cases} cases passed`}>
      <span className={clsx(last.score >= 0.95 ? "text-ok" : last.score >= 0.8 ? "text-warn" : "text-danger")}>{score}%</span>
      {delta === null ? null : (
        <span className={clsx("ml-1.5 text-[12px]", delta > 0 ? "text-ok" : delta < 0 ? "text-danger" : "text-fg-subtle")}>
          {delta > 0 ? `+${delta}` : delta < 0 ? `${delta}` : "±0"} pts
        </span>
      )}
    </span>
  );
}

/* ------------------------------------------------------------------ small bits */

/** A row that opens to show more below it. */
export function Disclosure({ summary, children, className }: { summary: ReactNode; children: ReactNode; className?: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className={className}>
      <button onClick={() => setOpen((o) => !o)} className="flex w-full items-start gap-2 px-4 py-3 text-left hover:bg-bg-hover" aria-expanded={open}>
        <ChevronRight className={clsx("mt-0.5 size-4 shrink-0 text-fg-subtle transition-transform", open && "rotate-90")} />
        <div className="min-w-0 flex-1">{summary}</div>
      </button>
      {open ? <div className="border-t border-line bg-bg-subtle px-4 py-3 pl-10">{children}</div> : null}
    </div>
  );
}
