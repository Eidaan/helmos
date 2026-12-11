"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import type { ReactNode } from "react";
import { ConfidenceHint, DecisionBadge, Disclosure, EvalLatest, overrideRate } from "@/components/config";
import { EvidenceView } from "@/components/evidence";
import { Badge, Card, EmptyState, ErrorState, KV, LevelBadge, LoadingRows, PageHeader, Section, Stat, StatusBadge, TextLink } from "@/components/ui";
import { getTrustAgent } from "@/lib/api";
import { ago, dateTime, humanize, money, pct } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { TrustDecision, TrustDetail, TrustFlag, TrustWindow } from "@/lib/types";

export default function TrustAgentPage() {
  const { name } = useParams<{ name: string }>();
  const agent = useApi(() => getTrustAgent(name), [name]);

  if (agent.loading && !agent.data) return <LoadingRows rows={12} />;
  if (agent.error || !agent.data) return <ErrorState error={agent.error} onRetry={agent.reload} />;
  const a = agent.data;
  const hasActions = Object.keys(a.actions).length > 0;

  return (
    <div>
      <PageHeader
        back={{ href: "/trust", label: "Trust" }}
        title={
          <span className="flex items-center gap-2">
            {humanize(a.name)} {a.enabled ? <Badge tone="ok">on</Badge> : <Badge>paused</Badge>}
            {hasActions ? <LevelBadge level={a.highest_autonomy} /> : null}
          </span>
        }
        subtitle={a.description}
        actions={
          <Link href={`/agents/${encodeURIComponent(a.name)}`} className="inline-flex items-center gap-1 text-[13px] text-fg-muted hover:text-fg">
            Agent Studio <ArrowRight className="size-3.5" />
          </Link>
        }
      />
      <div className="space-y-6 px-5 py-6 md:px-8">
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label="Real cases" value={a.all_time.real_cases} hint="All time, executed or reviewed by a person" />
          <Stat label="Approval rate" value={a.all_time.approval_rate === null ? "—" : pct(a.all_time.approval_rate)} hint={`Of ${a.all_time.reviewed} reviewed, all time`} />
          <Stat label="Override rate" value={a.all_time.reviewed ? pct(a.all_time.override_rate, 1) : "—"} hint="Edited or rejected, all time" />
          <Stat label="Latest eval" value={<EvalLatest trend={a.eval_trend} />} hint={a.eval ? `${a.eval.passed} of ${a.eval.cases} cases in ${a.eval.suite}` : "No eval results yet"} />
        </div>

        <div className="grid gap-6 xl:grid-cols-[1fr_1fr]">
          <Card title="This week and the last 30 days">
            <Windows week={a.week} month={a.month} />
          </Card>
          <Card title="Actions and limits">
            {!hasActions ? (
              <div className="px-4 py-8 text-center text-[13px] text-fg-muted">Read only. This agent answers or flags and never acts.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Action</th>
                      <th>Level</th>
                      <th className="num">Max amount</th>
                      <th className="num">Min confidence</th>
                      <th className="num">Daily cap</th>
                    </tr>
                  </thead>
                  <tbody>
                    {Object.entries(a.actions).map(([cmd, act]) => (
                      <tr key={cmd}>
                        <td>
                          <div>{humanize(cmd)}</div>
                          <code className="font-mono text-[11px] text-fg-subtle">{cmd}</code>
                        </td>
                        <td>
                          <LevelBadge level={act.autonomy} />
                        </td>
                        <td className="num">{act.max_amount ? money(act.max_amount) : "—"}</td>
                        <td className="num">{pct(act.min_confidence)}</td>
                        <td className="num">{act.daily_cap ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>

        <Section title="Latest decisions" aside={<span className="text-[12px] text-fg-subtle">Last {a.decisions.length}, with the evidence behind each</span>}>
          <Card>
            {!a.decisions.length ? (
              <EmptyState title="No decisions yet" hint="Decisions appear once the agent proposes an action." />
            ) : (
              <div className="divide-y divide-line">
                {a.decisions.map((d) => (
                  <DecisionRow key={d.id} d={d} />
                ))}
              </div>
            )}
          </Card>
        </Section>

        <Section title="Flags">
          <Card>
            {!a.flags.length ? (
              <div className="px-4 py-8 text-center text-[13px] text-fg-muted">No flags raised.</div>
            ) : (
              <div className="divide-y divide-line">
                {a.flags.map((f) => (
                  <FlagRow key={f.id} f={f} />
                ))}
              </div>
            )}
          </Card>
        </Section>

        <EvalHistory a={a} />
      </div>
    </div>
  );
}

function Windows({ week, month }: { week: TrustWindow; month: TrustWindow }) {
  const rows: [string, (w: TrustWindow) => ReactNode][] = [
    ["Runs", (w) => w.runs],
    ["Shadow runs", (w) => w.shadow_runs],
    ["Actions", (w) => w.actions],
    ["Ran on their own", (w) => w.by_decision.executed ?? 0],
    ["Waited for a person", (w) => w.by_decision.inbox ?? 0],
    ["Blocked", (w) => w.by_decision.blocked ?? 0],
    ["Flags", (w) => w.flags],
    ["Reviewed by people", (w) => w.reviewed],
    ["Approval rate", (w) => (w.approval_rate === null ? "—" : pct(w.approval_rate))],
    ["Override", (w) => (overrideRate(w) === null ? "—" : pct(overrideRate(w)))],
    ["LLM calls", (w) => w.llm_calls],
    ["Tokens", (w) => w.tokens.toLocaleString("en-IN")],
    ["LLM cost", (w) => money(w.cost_inr)],
  ];
  return (
    <div className="overflow-x-auto">
      <table className="table">
        <thead>
          <tr>
            <th />
            <th className="num">7 days</th>
            <th className="num">30 days</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([label, f]) => (
            <tr key={label}>
              <td className="text-fg-muted">{label}</td>
              <td className="num">{f(week)}</td>
              <td className="num">{f(month)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function DecisionRow({ d }: { d: TrustDecision }) {
  return (
    <Disclosure
      summary={
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px]">
          <span className="font-medium">{d.inbox?.title || humanize(d.command)}</span>
          <DecisionBadge decision={d.decision} />
          {d.outcome ? <StatusBadge status={d.outcome} /> : null}
          <LevelBadge level={d.autonomy} />
          <ConfidenceHint value={d.confidence} />
          <span className="ml-auto text-[12px] text-fg-subtle tabular-nums" title={dateTime(d.at)}>
            {ago(d.at)}
          </span>
          <span className="w-full text-fg-muted">{d.reason}</span>
        </div>
      }
    >
      <div className="space-y-4">
        <KV
          rows={[
            ["Command", <code key="c" className="font-mono text-[12px]">{d.command}</code>],
            ["When", dateTime(d.at)],
            ["Run", <TextLink key="r" href={`/agents/runs/${d.run_id}`}>Open the run trace</TextLink>],
            ...(d.inbox
              ? ([
                  ["Inbox item", <TextLink key="i" href={`/?item=${d.inbox.id}`}>{d.inbox.status.replace(/_/g, " ")}</TextLink>],
                  ["Decided by", d.inbox.decided_by ?? "—"],
                  ["Note", d.inbox.decision_note || "—"],
                ] as [ReactNode, ReactNode][])
              : []),
          ]}
        />
        {d.inbox?.summary ? <p className="text-[13px] text-fg-muted">{d.inbox.summary}</p> : null}
        {d.inbox ? <EvidenceView evidence={d.inbox.evidence} /> : <div className="text-[13px] text-fg-subtle">It ran on its own, so there is no inbox evidence.</div>}
      </div>
    </Disclosure>
  );
}

function FlagRow({ f }: { f: TrustFlag }) {
  return (
    <Disclosure
      summary={
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px]">
          <span className="font-medium">{f.title}</span>
          <StatusBadge status={f.status} />
          {f.confidence !== null ? <ConfidenceHint value={f.confidence} /> : null}
          <span className="ml-auto text-[12px] text-fg-subtle tabular-nums" title={dateTime(f.at)}>
            {ago(f.at)}
          </span>
          {f.summary ? <span className="w-full text-fg-muted">{f.summary}</span> : null}
        </div>
      }
    >
      <div className="space-y-3">
        <EvidenceView evidence={f.evidence} />
        <TextLink href={`/?item=${f.id}`}>Open in the Inbox</TextLink>
      </div>
    </Disclosure>
  );
}

function EvalHistory({ a }: { a: TrustDetail }) {
  const rows = [...a.eval_trend].reverse();
  return (
    <Section title="Eval history">
      <Card>
        {!rows.length ? (
          <div className="px-4 py-8 text-center text-[13px] text-fg-muted">No eval runs yet.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="table">
              <thead>
                <tr>
                  <th>Run</th>
                  <th>Suite</th>
                  <th className="num">Passed</th>
                  <th className="num">Score</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={`${r.run_at}-${i}`}>
                    <td className="text-fg-muted">{dateTime(r.run_at)}</td>
                    <td className="font-mono text-[12px]">{r.suite}</td>
                    <td className="num">
                      {r.passed} of {r.cases}
                    </td>
                    <td className="num">{pct(r.score)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </Section>
  );
}
