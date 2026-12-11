"use client";

import clsx from "clsx";
import { ShieldAlert } from "lucide-react";
import { useRouter } from "next/navigation";
import { ago, humanize, ms } from "@/lib/format";
import type { AgentRun, AgentStats } from "@/lib/types";
import { Badge, StatusBadge } from "./ui";

export function decisionsLine(d: Record<string, number> | undefined): string {
  const parts = Object.entries(d ?? {})
    .filter(([, n]) => n > 0)
    .map(([k, n]) => `${n} ${k === "inbox" ? "to inbox" : k}`);
  return parts.join(" · ") || "no decisions";
}

export function EvalScore({ stats }: { stats: AgentStats }) {
  if (!stats.eval) return <span className="text-fg-subtle">no evals yet</span>;
  const s = stats.eval.score;
  return (
    <span className={clsx("tabular-nums", s >= 0.95 ? "text-ok" : s >= 0.8 ? "text-warn" : "text-danger")} title={`${stats.eval.suite}: ${stats.eval.passed} of ${stats.eval.cases} cases passed`}>
      {(s * 100).toFixed(0)}%<span className="text-fg-subtle"> · {stats.eval.passed}/{stats.eval.cases}</span>
    </span>
  );
}

export function RiskBadge({ risk }: { risk: string | undefined }) {
  if (!risk || risk === "none") return <span className="text-[12px] text-fg-subtle">none</span>;
  return (
    <Badge tone={risk === "high" ? "danger" : "warn"}>
      <ShieldAlert className="size-3" /> {risk}
    </Badge>
  );
}

function duration(r: AgentRun): string {
  if (!r.finished_at) return "—";
  return ms(new Date(r.finished_at).getTime() - new Date(r.started_at).getTime());
}

export function RunsTable({ runs, showAgent = true }: { runs: AgentRun[]; showAgent?: boolean }) {
  const router = useRouter();
  return (
    <div className="overflow-x-auto">
      <table className="table">
        <thead>
          <tr>
            {showAgent ? <th>Agent</th> : null}
            <th>Trigger</th>
            <th>What it decided</th>
            <th>Injection risk</th>
            <th>Status</th>
            <th className="num">Took</th>
            <th className="num">When</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((r) => (
            <tr key={r.id} className="row-link" onClick={() => router.push(`/agents/runs/${r.id}`)}>
              {showAgent ? <td className="font-medium">{humanize(r.agent)}</td> : null}
              <td className="text-fg-muted">{humanize(r.trigger_type)}</td>
              <td className="max-w-[340px] truncate" title={r.summary?.plan ?? undefined}>
                {r.summary?.plan || decisionsLine(r.summary?.decisions)}
              </td>
              <td>
                <RiskBadge risk={r.summary?.injection_risk} />
              </td>
              <td>
                <StatusBadge status={r.status} />
              </td>
              <td className="num text-fg-muted">{duration(r)}</td>
              <td className="num text-fg-muted">{ago(r.started_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
