"use client";

import { useRouter } from "next/navigation";
import { Note } from "@/components/books-actions";
import { decisionCounts, EvalLatest, overrideRate } from "@/components/config";
import { Badge, Card, EmptyState, ErrorState, LevelBadge, LoadingRows, PageHeader, Skeleton, Stat } from "@/components/ui";
import { getTrust } from "@/lib/api";
import { humanize, money, pct } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { TrustAgent, TrustOverview } from "@/lib/types";

export default function TrustPage() {
  const { can } = useSession();
  const allowed = can("read:agents.list");
  const trust = useApi(allowed ? getTrust : null, [allowed]);

  if (!allowed) {
    return (
      <div>
        <PageHeader title="Trust" />
        <EmptyState title="You don't have access to agents" hint="Ask an admin for a role that can see the agents." />
      </div>
    );
  }

  const d = trust.data;
  return (
    <div>
      <PageHeader title="Trust" subtitle="How far each agent is trusted, and whether it has earned it. Figures are for the last 7 days." />
      <div className="space-y-6 px-5 py-6 md:px-8">
        {trust.error && !d ? (
          <Card>
            <ErrorState error={trust.error} onRetry={trust.reload} />
          </Card>
        ) : !d ? (
          <>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              {Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-[108px] rounded-xl" />
              ))}
            </div>
            <Card>
              <LoadingRows rows={6} />
            </Card>
          </>
        ) : (
          <Body d={d} />
        )}
      </div>
    </div>
  );
}

function Body({ d }: { d: TrustOverview }) {
  const router = useRouter();
  const t = d.totals;
  return (
    <>
      {d.kill_switch ? <Note>The agent kill switch is on. No agent runs until it is turned off on the server.</Note> : null}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Agent actions" value={t.actions} hint={`${t.executed} ran on their own, ${t.waited} waited for a person`} />
        <Stat label="Blocked" value={t.blocked} tone={t.blocked ? "danger" : undefined} hint="Stopped by guardrails or permissions" />
        <Stat label="Flags raised" value={t.flags} hint="Things agents asked a person to look at" />
        <Stat label="LLM cost" value={money(t.cost_inr)} hint={`${t.tokens.toLocaleString("en-IN")} tokens at ${money(d.inr_per_million_tokens)} per million`} />
      </div>

      <Card>
        {!d.agents.length ? (
          <EmptyState title="No agents" />
        ) : (
          <div className="overflow-x-auto">
            <table className="table">
              <thead>
                <tr>
                  <th>Agent</th>
                  <th>Autonomy</th>
                  <th className="num">Runs</th>
                  <th>Actions</th>
                  <th className="num">Approval rate</th>
                  <th className="num">Override</th>
                  <th className="num">Flags</th>
                  <th className="num">Eval</th>
                  <th className="num">LLM cost</th>
                </tr>
              </thead>
              <tbody>
                {d.agents.map((a) => (
                  <AgentRow key={a.name} a={a} onOpen={() => router.push(`/trust/${encodeURIComponent(a.name)}`)} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <p className="text-[13px] text-fg-muted">
        Approval rate and override count what people decided on the agent&apos;s proposals this week. Eval shows the latest golden case score and its change since the run before.
      </p>
    </>
  );
}

function AgentRow({ a, onOpen }: { a: TrustAgent; onOpen: () => void }) {
  const w = a.week;
  const over = overrideRate(w);
  const hasActions = Object.keys(a.actions).length > 0;
  return (
    <tr className="row-link" onClick={onOpen}>
      <td>
        <div className="flex items-center gap-1.5 font-medium">
          {humanize(a.name)} {a.enabled ? null : <Badge>paused</Badge>}
        </div>
        <div className="max-w-[280px] truncate text-[12px] text-fg-subtle" title={a.description}>
          {a.description}
        </div>
      </td>
      <td>{hasActions ? <LevelBadge level={a.highest_autonomy} /> : <span className="text-[12px] text-fg-subtle">read only</span>}</td>
      <td className="num">
        {w.runs}
        {w.shadow_runs ? <span className="text-fg-subtle"> + {w.shadow_runs} shadow</span> : null}
      </td>
      <td className="max-w-[240px] text-fg-muted">{decisionCounts(w.by_decision)}</td>
      <td className="num">{w.approval_rate === null ? "—" : pct(w.approval_rate)}</td>
      <td className={over !== null && over > 0.2 ? "num text-warn" : "num"}>{over === null ? "—" : pct(over)}</td>
      <td className="num">{w.flags || "—"}</td>
      <td className="num">
        <EvalLatest trend={a.eval_trend} />
      </td>
      <td className="num">{w.tokens ? money(w.cost_inr) : "—"}</td>
    </tr>
  );
}
