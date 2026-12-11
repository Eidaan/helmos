"use client";

import clsx from "clsx";
import { ArrowRight, Bot } from "lucide-react";
import Link from "next/link";
import { EvalScore, RunsTable, decisionsLine } from "@/components/agents";
import { Badge, Card, EmptyState, ErrorState, LEVEL_INFO, LevelBadge, LoadingRows, PageHeader, Section, Skeleton } from "@/components/ui";
import { listAgentRuns, listAgents } from "@/lib/api";
import { humanize, pct } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { LEVELS } from "@/lib/types";

export default function AgentsPage() {
  const agents = useApi(listAgents, []);
  const runs = useApi(() => listAgentRuns({ limit: 15 }), []);

  return (
    <div>
      <PageHeader title="Agents" subtitle="What each agent may do on its own, and how well it has earned it." />
      <div className="px-5 py-6 md:px-8">
        {agents.loading && !agents.data ? (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {Array.from({ length: 3 }).map((_, i) => (
              <Skeleton key={i} className="h-56 rounded-lg" />
            ))}
          </div>
        ) : agents.error ? (
          <Card>
            <ErrorState error={agents.error} onRetry={agents.reload} />
          </Card>
        ) : !agents.data?.length ? (
          <Card>
            <EmptyState icon={<Bot className="size-4" />} title="No agents configured" hint="Agents come from your industry pack and can be turned on in settings." />
          </Card>
        ) : (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {agents.data.map((a) => (
              <Link key={a.name} href={`/agents/${a.name}`} className="group flex flex-col rounded-lg border border-line bg-bg-elevated p-4 transition-colors hover:border-line-strong">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className={clsx("flex size-7 items-center justify-center rounded-md", a.enabled ? "bg-accent-soft text-accent" : "bg-bg-muted text-fg-subtle")}>
                      <Bot className="size-4" />
                    </span>
                    <div>
                      <div className="text-[14px] font-semibold">{humanize(a.name)}</div>
                      <div className="font-mono text-[11.5px] text-fg-subtle">{a.name}</div>
                    </div>
                  </div>
                  {a.enabled ? <Badge tone="ok">on</Badge> : <Badge>paused</Badge>}
                </div>
                <p className="mt-3 text-[13px] text-fg-muted">{a.description}</p>

                <div className="mt-4 space-y-1.5">
                  {Object.entries(a.actions).length === 0 ? (
                    <div className="text-[12.5px] text-fg-subtle">Read-only: takes no actions.</div>
                  ) : (
                    Object.entries(a.actions).map(([cmd, cfg]) => (
                      <div key={cmd} className="flex items-center justify-between gap-2 text-[12.5px]">
                        <span className="truncate">{humanize(cmd)}</span>
                        <LevelBadge level={cfg.autonomy} />
                      </div>
                    ))
                  )}
                </div>

                <div className="mt-4 grid grid-cols-3 gap-2 border-t border-line pt-3 text-[12px]">
                  <div>
                    <div className="text-fg-subtle">Eval</div>
                    <div className="mt-0.5 font-medium">
                      <EvalScore stats={a.stats} />
                    </div>
                  </div>
                  <div>
                    <div className="text-fg-subtle">Overrides</div>
                    <div className="mt-0.5 font-medium tabular-nums">{a.stats.reviewed ? pct(a.stats.override_rate) : "—"}</div>
                  </div>
                  <div>
                    <div className="text-fg-subtle">Real cases</div>
                    <div className="mt-0.5 font-medium tabular-nums">{a.stats.real_cases}</div>
                  </div>
                </div>
                <div className="mt-3 flex items-center justify-between text-[12px] text-fg-subtle">
                  <span className="truncate">{decisionsLine(a.stats.decisions)}</span>
                  <span className="inline-flex items-center gap-1 text-fg-muted group-hover:text-fg">
                    Trust <ArrowRight className="size-3" />
                  </span>
                </div>
              </Link>
            ))}
          </div>
        )}

        <Section title="Autonomy levels" className="mt-8">
          <div className="grid gap-px overflow-hidden rounded-lg border border-line bg-line sm:grid-cols-5">
            {LEVELS.map((l) => (
              <div key={l} className="bg-bg px-3.5 py-3">
                <div className="text-[12.5px] font-semibold">
                  {l} <span className="font-normal text-fg-muted">{LEVEL_INFO[l].name}</span>
                </div>
                <p className="mt-1 text-[12px] text-fg-muted">{LEVEL_INFO[l].long}</p>
              </div>
            ))}
          </div>
        </Section>

        <Section title="Recent runs" className="mt-8">
          <Card>
            {runs.loading && !runs.data ? (
              <LoadingRows rows={5} />
            ) : runs.error ? (
              <ErrorState error={runs.error} onRetry={runs.reload} compact />
            ) : !runs.data?.length ? (
              <EmptyState title="No runs yet" />
            ) : (
              <RunsTable runs={runs.data} />
            )}
          </Card>
        </Section>
      </div>
    </div>
  );
}
