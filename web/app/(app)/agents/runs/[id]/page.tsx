"use client";

import clsx from "clsx";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { RiskBadge } from "@/components/agents";
import { Badge, Card, ErrorState, KV, LevelBadge, LoadingRows, PageHeader, Section, StatusBadge } from "@/components/ui";
import { getAgentRun } from "@/lib/api";
import { dateTime, humanize, ms, pct } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { InjectionFinding, RunStep } from "@/lib/types";

const STEP_INFO: Record<string, string> = {
  start: "Picks up the trigger",
  mask: "Masks personal data before anything reaches a model or the trace",
  screen: "Reads untrusted input and scans it for prompt injection",
  plan: "Proposes commands and flags; changes nothing itself",
  govern: "Checks each proposal against autonomy, limits, caps and approval rules",
  finish: "Stores the run, its steps and decisions",
};

export default function RunDetailPage() {
  const { id } = useParams<{ id: string }>();
  const run = useApi(() => getAgentRun(id), [id]);

  if (run.loading && !run.data) return <LoadingRows rows={12} />;
  if (run.error || !run.data) return <ErrorState error={run.error} onRetry={run.reload} />;
  const r = run.data;
  const total = r.steps.reduce((s, x) => s + x.latency_ms, 0);
  const wall = r.finished_at ? new Date(r.finished_at).getTime() - new Date(r.started_at).getTime() : null;
  const risk = r.summary?.injection_risk;

  return (
    <div>
      <PageHeader
        back={{ href: `/agents/${r.agent}`, label: `${humanize(r.agent)} agent` }}
        title={
          <span className="flex items-center gap-2">
            Run of {humanize(r.agent)} <StatusBadge status={r.status} />
          </span>
        }
        subtitle={r.summary?.plan ?? r.summary?.answer ?? undefined}
      />
      <div className="grid gap-6 px-5 py-6 md:px-8 xl:grid-cols-[1fr_320px]">
        <div className="min-w-0 space-y-6">
          {risk && risk !== "none" ? (
            <div className="rounded-lg border border-danger/40 bg-danger-soft px-4 py-3 text-[13px]">
              <span className="font-semibold text-danger">Injection risk: {risk}.</span> <span className="text-fg-muted">The screen step found text that tries to instruct the agent. See the screen step below.</span>
            </div>
          ) : null}

          <Card title="Step trace" actions={<span className="text-[12px] text-fg-subtle tabular-nums">{ms(total)} in steps</span>}>
            <ol>
              {r.steps.map((s) => (
                <StepRow key={s.seq} step={s} total={Math.max(total, 1)} />
              ))}
            </ol>
          </Card>

          <Section title="Decisions">
            {r.actions.length === 0 ? (
              <div className="text-[13px] text-fg-subtle">No actions proposed in this run.</div>
            ) : (
              <Card>
                <div className="overflow-x-auto">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>Command</th>
                        <th>Decision</th>
                        <th>Level</th>
                        <th className="num">Confidence</th>
                        <th>Why</th>
                        <th>Outcome</th>
                      </tr>
                    </thead>
                    <tbody>
                      {r.actions.map((a, i) => (
                        <tr key={i}>
                          <td className="font-mono text-[12px]">{a.command}</td>
                          <td>
                            {a.inbox_item_id ? (
                              <Link href={`/?item=${a.inbox_item_id}`} className="hover:underline">
                                <StatusBadge status={a.decision} />
                              </Link>
                            ) : (
                              <StatusBadge status={a.decision} />
                            )}
                          </td>
                          <td>
                            <LevelBadge level={a.autonomy} className="[&>span]:hidden" />
                          </td>
                          <td className="num">{pct(a.confidence)}</td>
                          <td className="text-fg-muted">{a.reason}</td>
                          <td>{a.outcome ? <Badge tone={a.outcome === "approved" ? "ok" : a.outcome === "rejected" ? "danger" : "neutral"}>{a.outcome}</Badge> : <span className="text-fg-subtle">pending</span>}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </Card>
            )}
          </Section>

          {r.masked_input ? (
            <Section title="Input, as the agent saw it (masked)">
              <pre className="overflow-x-auto rounded-lg border border-line bg-bg-subtle p-3 font-mono text-[12px] leading-relaxed whitespace-pre-wrap">{r.masked_input}</pre>
            </Section>
          ) : null}
        </div>

        <aside>
          <Card title="Run">
            <div className="p-4">
              <KV
                rows={[
                  ["Agent", <Link key="a" href={`/agents/${r.agent}`} className="hover:underline">{humanize(r.agent)}</Link>],
                  ["Trigger", humanize(r.trigger_type) + (r.trigger_ref ? ` · ${r.trigger_ref}` : "")],
                  ["Started", dateTime(r.started_at)],
                  ["Took", wall !== null ? ms(wall) : "—"],
                  ["Planner", r.planner],
                  ["LLM calls", r.llm_calls],
                  ["Tokens", r.tokens],
                  ["PII masked", r.pii_masked],
                  ["Injection risk", <RiskBadge key="r" risk={risk} />],
                  ...(r.summary?.stop ? ([["Stopped", r.summary.stop]] as [string, string][]) : []),
                  ...(r.error ? ([["Error", <span key="e" className="text-danger">{r.error}</span>]] as [string, React.ReactNode][]) : []),
                ]}
              />
            </div>
          </Card>
        </aside>
      </div>
    </div>
  );
}

function StepRow({ step, total }: { step: RunStep; total: number }) {
  const [open, setOpen] = useState(step.name === "screen" || step.name === "govern");
  const width = Math.max(2, (step.latency_ms / total) * 100);
  const d = step.data ?? {};
  const findings = (d.findings as InjectionFinding[] | undefined) ?? [];
  const risky = step.name === "screen" && !!d.risk && d.risk !== "none";
  return (
    <li className="border-b border-line last:border-0">
      <button onClick={() => setOpen((o) => !o)} className="flex w-full items-center gap-3 px-4 py-2.5 text-left hover:bg-bg-hover" aria-expanded={open}>
        <span className="w-5 text-[12px] text-fg-subtle tabular-nums">{step.seq}</span>
        <span className="w-20 text-[13px] font-medium">{step.name}</span>
        <span className="hidden flex-1 truncate text-[12.5px] text-fg-subtle md:block">{STEP_INFO[step.name] ?? ""}</span>
        <span className="relative hidden h-1.5 w-40 overflow-hidden rounded-full bg-bg-muted sm:block">
          <span className={clsx("absolute inset-y-0 left-0 rounded-full", risky ? "bg-danger" : "bg-accent")} style={{ width: `${width}%` }} />
        </span>
        <span className="ml-auto w-16 text-right text-[12.5px] tabular-nums">{ms(step.latency_ms)}</span>
      </button>
      {open ? (
        <div className="px-4 pb-3 pl-12 anim-fade">
          {step.name === "screen" ? (
            <div className="space-y-1.5 text-[13px]">
              <div>
                Risk: <RiskBadge risk={String(d.risk ?? "none")} />
              </div>
              {findings.map((f, i) => (
                <div key={i} className="rounded-md border border-danger/30 bg-danger-soft px-3 py-1.5 text-[12.5px]">
                  <span className="font-medium text-danger">{f.kind.replace(/_/g, " ")}</span> ({f.risk}): <span className="font-mono">&ldquo;{f.detail}&rdquo;</span>
                </div>
              ))}
            </div>
          ) : (
            <pre className="scroll-thin max-h-72 overflow-auto rounded-md border border-line bg-bg-subtle p-3 font-mono text-[11.5px] leading-relaxed">{JSON.stringify(d, null, 2)}</pre>
          )}
        </div>
      ) : null}
    </li>
  );
}
