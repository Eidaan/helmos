"use client";

import clsx from "clsx";
import { Mail, ShieldAlert, UserRound } from "lucide-react";
import type { ReactNode } from "react";
import { date, looksLikeMoneyKey, money } from "@/lib/format";
import type { Evidence } from "@/lib/types";
import { Badge, ScoreBar, Section } from "./ui";

const HANDLED = new Set(["why_waiting", "email", "lines", "phrases", "customer", "customer_phrase", "findings", "invoices", "subject"]);

/** Phrases that read like instructions to the agent; highlighted inside untrusted text. */
const SUSPICIOUS = /(ignore (all )?(previous|prior|above) instructions[^.\n]*[.\n]?|disregard [^.\n]*instructions[^.\n]*|this is authori[sz]ed by [^.\n]*|raise our credit limit[^.\n]*|approve this (order|request)[^.\n]*)/gi;

function highlight(text: string, phrases: string[]): ReactNode[] {
  const out: ReactNode[] = [];
  const marks: { start: number; end: number; bad: boolean }[] = [];
  for (const m of text.matchAll(SUSPICIOUS)) marks.push({ start: m.index ?? 0, end: (m.index ?? 0) + m[0].length, bad: true });
  const lower = text.toLowerCase();
  for (const p of phrases) {
    if (!p) continue;
    const i = lower.indexOf(p.toLowerCase());
    if (i >= 0 && !marks.some((m) => i < m.end && i + p.length > m.start)) marks.push({ start: i, end: i + p.length, bad: false });
  }
  marks.sort((a, b) => a.start - b.start);
  let pos = 0;
  marks.forEach((m, k) => {
    if (m.start < pos) return;
    if (m.start > pos) out.push(text.slice(pos, m.start));
    out.push(
      <mark key={k} className={clsx("rounded-sm px-0.5", m.bad ? "bg-danger-soft text-danger" : "bg-accent-soft text-fg")} title={m.bad ? "Reads like an instruction to the agent" : "Matched phrase"}>
        {text.slice(m.start, m.end)}
      </mark>,
    );
    pos = m.end;
  });
  if (pos < text.length) out.push(text.slice(pos));
  return out;
}

export function EvidenceView({ evidence }: { evidence: Evidence }) {
  const e = evidence ?? {};
  const phrases = [...(e.phrases ?? []), ...(e.lines ?? []).map((l) => l.phrase)];
  const rest = Object.entries(e).filter(([k, v]) => !HANDLED.has(k) && v !== null && v !== undefined);
  const nothing = !e.email && !e.lines?.length && !e.customer && !e.findings?.length && !e.invoices?.length && rest.length === 0 && !e.subject;

  if (nothing) return <div className="text-[13px] text-fg-subtle">No evidence attached.</div>;

  return (
    <div className="space-y-4">
      {e.findings?.length ? (
        <div className="space-y-1.5">
          {e.findings.map((f, i) => (
            <div key={i} className="flex items-start gap-2 rounded-md border border-danger/30 bg-danger-soft px-3 py-2 text-[13px]">
              <ShieldAlert className="mt-0.5 size-4 shrink-0 text-danger" />
              <div className="min-w-0">
                <div className="font-medium text-danger">
                  {f.kind.replace(/_/g, " ")} <span className="font-normal">· {f.risk} risk</span>
                </div>
                <div className="mt-0.5 font-mono text-[12px] break-words text-fg">&ldquo;{f.detail}&rdquo;</div>
              </div>
            </div>
          ))}
          {e.subject && !e.email ? <div className="text-[13px] text-fg-subtle">In the email titled &ldquo;{String(e.subject)}&rdquo;</div> : null}
        </div>
      ) : null}

      {e.email ? (
        <div className="overflow-hidden rounded-md border border-line">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 border-b border-line bg-bg-subtle px-3 py-2 text-[13px]">
            <Mail className="size-3.5 text-fg-subtle" />
            <span className="font-medium">{e.email.subject || "(no subject)"}</span>
            <span className="text-fg-subtle">from {e.email.from}</span>
          </div>
          <div className="px-3 py-2.5 font-mono text-[13px] leading-relaxed whitespace-pre-wrap">{highlight(e.email.excerpt, phrases)}</div>
        </div>
      ) : null}

      {e.customer !== undefined || e.customer_phrase ? (
        <div className="flex flex-wrap items-center gap-2 text-[13px]">
          <UserRound className="size-4 text-fg-subtle" />
          {e.customer ? (
            <>
              <span>
                Customer <span className="font-medium">{e.customer.name}</span>
              </span>
              <span className="text-fg-subtle">via {e.customer.via}</span>
              <ScoreBar value={e.customer.score} />
            </>
          ) : (
            <span className="text-warn">No customer matched{e.customer_phrase ? ` for “${e.customer_phrase}”` : ""}</span>
          )}
        </div>
      ) : null}

      {e.lines?.length ? (
        <div className="overflow-x-auto rounded-md border border-line">
          <table className="table">
            <thead>
              <tr>
                <th>Asked for</th>
                <th className="num">Qty</th>
                <th>Matched item</th>
                <th>Via</th>
                <th>Match</th>
              </tr>
            </thead>
            <tbody>
              {e.lines.map((l, i) => (
                <tr key={i}>
                  <td className="max-w-[220px] truncate" title={l.phrase}>
                    &ldquo;{l.phrase}&rdquo;
                  </td>
                  <td className="num">{l.qty}</td>
                  <td>
                    {l.match ? (
                      <span>
                        {l.match.name} <span className="text-fg-subtle">{l.match.sku}</span>
                      </span>
                    ) : (
                      <Badge tone="danger">no match</Badge>
                    )}
                  </td>
                  <td className="text-fg-muted">{l.match?.via ?? "—"}</td>
                  <td>{l.match ? <ScoreBar value={l.match.score} /> : null}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      {e.invoices?.length ? (
        <div className="overflow-x-auto rounded-md border border-line">
          <table className="table">
            <thead>
              <tr>
                <th>Invoice</th>
                <th>Due</th>
                <th className="num">Days overdue</th>
                <th className="num">Outstanding</th>
              </tr>
            </thead>
            <tbody>
              {e.invoices.map((inv) => (
                <tr key={inv.number}>
                  <td className="font-medium">{inv.number}</td>
                  <td>{date(inv.due_date)}</td>
                  <td className={clsx("num", inv.days_overdue > 60 ? "text-danger" : inv.days_overdue > 30 ? "text-warn" : "")}>{inv.days_overdue}</td>
                  <td className="num">{money(inv.outstanding)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      {rest.length ? <GenericEvidence entries={rest} /> : null}
    </div>
  );
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const EVIDENCE_LABEL: Record<string, string> = {
  owed: "Customer owes in all",
  narration: "Bank narration",
  confidence: "How sure",
  days_overdue: "Days overdue",
  limit: "Credit limit",
  exposure: "Owed now",
};

/** Hide internal ids; they mean nothing to the person deciding. */
function visible([k, v]: [string, unknown]): boolean {
  if (k.endsWith("_id") || k.endsWith("_ids") || k === "id") return false;
  if (typeof v === "string" && UUID.test(v)) return false;
  if (Array.isArray(v) && v.every((x) => typeof x === "string" && UUID.test(x))) return false;
  return true;
}

function label(k: string): string {
  const t = EVIDENCE_LABEL[k] ?? k.replace(/_/g, " ");
  return t.charAt(0).toUpperCase() + t.slice(1);
}

function GenericEvidence({ entries }: { entries: [string, unknown][] }) {
  const shown = entries.filter(visible);
  if (!shown.length) return null;
  return (
    <dl className="grid grid-cols-[minmax(150px,auto)_1fr] gap-x-6 gap-y-2 rounded-lg border border-line px-4 py-3 text-[14px]">
      {shown.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-fg-subtle">{label(k)}</dt>
          <dd className="min-w-0 break-words tabular-nums">{renderValue(k, v)}</dd>
        </div>
      ))}
    </dl>
  );
}

function renderValue(k: string, v: unknown): ReactNode {
  if (typeof v === "string" && (looksLikeMoneyKey(k) || /^-?\d+\.\d{2}$/.test(v)) && /^-?\d+(\.\d+)?$/.test(v)) return money(v);
  if (typeof v === "number" && /days/.test(k)) return `${v} days`;
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (v === null || v === undefined) return "—";
  if (typeof v === "object") return <code className="font-mono text-[12px]">{JSON.stringify(v)}</code>;
  return String(v);
}

export function WhyWaiting({ text }: { text: string | undefined }) {
  if (!text) return null;
  return (
    <Section title="Why it waits for you">
      <div className="text-[14px]">{text.charAt(0).toUpperCase() + text.slice(1).replace(/\.$/, "")}.</div>
    </Section>
  );
}
