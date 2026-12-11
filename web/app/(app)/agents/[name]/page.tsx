"use client";

import clsx from "clsx";
import { Check, Minus, X } from "lucide-react";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { EvalCases, LimitsEditor, ShadowPanel } from "@/components/agent-studio";
import { EvalScore, RunsTable, decisionsLine } from "@/components/agents";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, EmptyState, ErrorState, InlineError, LEVEL_INFO, LevelBadge, LoadingRows, PageHeader, Section, Spinner, Stat } from "@/components/ui";
import { ApiError, getAgent, getCommands, getPromotion, listAgentRuns, setAutonomy } from "@/lib/api";
import { humanize, money, pct } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import { LEVELS, type AgentAction, type AgentDetail, type CommandSpec, type Level, type PromotionBar, type PromotionCheck } from "@/lib/types";

/** What happens to a proposal for this command at a level (mirrors the runtime's rules). */
function whatHappens(level: Level, spec?: CommandSpec): { runs: boolean; text: string } {
  if (level === "L0") return { runs: false, text: "Proposals are dropped." };
  if (level === "L1") return { runs: false, text: "Every proposal waits in the inbox." };
  if (!spec) return { runs: level >= "L3", text: level >= "L3" ? "Runs on its own inside its limits." : "Waits for a person." };
  if (spec.stage === "draft") return { runs: true, text: "Runs on its own inside its limits (it only drafts)." };
  if (level === "L2") return { runs: false, text: "Waits for a person: it commits." };
  if (spec.effect === "destructive") return { runs: false, text: "Always waits for a person: it is destructive." };
  if (spec.effect === "external" && level !== "L4") return { runs: false, text: "Waits for a person: it reaches outside (email)." };
  return { runs: true, text: "Runs on its own inside its limits." };
}

export default function AgentTrustPage() {
  const { name } = useParams<{ name: string }>();
  const agent = useApi(() => getAgent(name), [name]);
  const commands = useApi(getCommands, []);
  const runs = useApi(() => listAgentRuns({ agent: name, limit: 20 }), [name]);

  if (agent.loading && !agent.data) return <LoadingRows rows={12} />;
  if (agent.error || !agent.data) return <ErrorState error={agent.error} onRetry={agent.reload} />;
  const a = agent.data;
  const specs = new Map((commands.data ?? []).map((c) => [c.name, c]));

  return (
    <div>
      <PageHeader
        back={{ href: "/agents", label: "All agents" }}
        title={
          <span className="flex items-center gap-2">
            {humanize(a.name)} {a.enabled ? <Badge tone="ok">on</Badge> : <Badge>paused</Badge>}
          </span>
        }
        subtitle={a.description}
      />
      <div className="space-y-6 px-5 py-6 md:px-8">
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label="Real cases" value={a.stats.real_cases} hint="Executed, or reviewed by a person" />
          <Stat label="Reviewed by people" value={a.stats.reviewed} hint={decisionsLine(a.stats.outcomes) === "no decisions" ? "No outcomes yet" : decisionsLine(a.stats.outcomes)} />
          <Stat label="Override rate" value={a.stats.reviewed ? pct(a.stats.override_rate) : "—"} hint="Edited or rejected, of reviewed" />
          <Stat label="Latest eval" value={<EvalScore stats={a.stats} />} hint={a.stats.eval?.suite ?? "Run the eval suite to score it"} />
        </div>

        <div className="flex flex-wrap gap-1.5 text-[12px]">
          <span className="text-fg-subtle">Permissions:</span>
          {a.permissions.map((p) => (
            <code key={p} className="rounded bg-bg-muted px-1.5 py-0.5 font-mono text-[12px] text-fg-muted">
              {p}
            </code>
          ))}
        </div>

        {Object.keys(a.actions).length === 0 ? (
          <Card>
            <EmptyState title="Read-only agent" hint="This agent answers questions and never takes actions, so there is no autonomy to earn." />
          </Card>
        ) : (
          Object.entries(a.actions).map(([cmd, act]) => <ActionTrust key={cmd} agent={a} command={cmd} action={act} spec={specs.get(cmd)} onChanged={agent.reload} />)
        )}

        <ShadowPanel agent={a} />

        <EvalCases name={a.name} />

        <Section title="Recent runs">
          <Card>
            {runs.loading && !runs.data ? (
              <LoadingRows rows={4} />
            ) : runs.error ? (
              <ErrorState error={runs.error} onRetry={runs.reload} compact />
            ) : !runs.data?.length ? (
              <EmptyState title="No runs yet" />
            ) : (
              <RunsTable runs={runs.data} showAgent={false} />
            )}
          </Card>
        </Section>
      </div>
    </div>
  );
}

function ActionTrust({ agent, command, action, spec, onChanged }: { agent: AgentDetail; command: string; action: AgentAction; spec?: CommandSpec; onChanged: () => void }) {
  const { can } = useSession();
  const canLimits = can("agents.set_limits");
  const [editingLimits, setEditingLimits] = useState(false);
  const current = action.autonomy;
  const next = action.next;
  const bar = next ? agent.promotion[next.target] : undefined;

  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0">
          <div className="text-[14px] font-medium">{humanize(command)}</div>
          <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[12px] text-fg-subtle">
            <code className="font-mono">{command}</code>
            {spec ? (
              <>
                <span>·</span>
                <span>{spec.stage}</span>
                <span>·</span>
                <span className={clsx(spec.effect !== "write" && "text-warn")}>{spec.effect}</span>
              </>
            ) : null}
          </div>
          {spec?.description ? <p className="mt-1 text-[13px] text-fg-muted">{spec.description}</p> : null}
        </div>
        <LevelBadge level={current} />
      </div>

      {/* Ladder */}
      <div className="grid gap-px bg-line sm:grid-cols-5">
        {LEVELS.map((l) => {
          const w = whatHappens(l, spec);
          const isCur = l === current;
          return (
            <div key={l} className={clsx("bg-bg px-3.5 py-3", isCur && "bg-accent-soft")}>
              <div className="flex items-center justify-between">
                <span className={clsx("text-[13px] font-medium", isCur && "text-accent")}>
                  {l} <span className="font-normal text-fg-muted">{LEVEL_INFO[l].name}</span>
                </span>
                {isCur ? <span className="text-[11px] font-medium text-accent">now</span> : null}
              </div>
              <p className="mt-1 text-[12px] text-fg-muted">{w.text}</p>
            </div>
          );
        })}
      </div>

      <div className="grid gap-6 p-4 lg:grid-cols-3">
        <div>
          <div className="mb-2 flex items-center justify-between gap-2">
            <h4 className="text-[12px] font-medium text-fg-muted">Limits</h4>
            {canLimits && !editingLimits ? (
              <button onClick={() => setEditingLimits(true)} className="text-[12px] text-fg-muted underline decoration-line-strong underline-offset-2 hover:text-fg hover:decoration-accent">
                Edit limits
              </button>
            ) : null}
          </div>
          <dl className="space-y-1 text-[13px]">
            <Row k="Max amount" v={action.max_amount ? money(action.max_amount) : "No limit"} />
            <Row k="Min confidence" v={pct(action.min_confidence)} />
            <Row k="Daily cap" v={action.daily_cap ?? "None"} />
          </dl>
          <p className="mt-2 text-[12px] text-fg-subtle">Anything outside these limits goes to the inbox, whatever the level.</p>
        </div>
        <div>
          <h4 className="mb-2 text-[12px] font-medium text-fg-muted">Track record</h4>
          <dl className="space-y-1 text-[13px]">
            <Row k="Real cases" v={action.stats.real_cases} />
            <Row k="Reviewed" v={action.stats.reviewed} />
            <Row k="Override rate" v={action.stats.reviewed ? pct(action.stats.override_rate, 1) : "—"} />
            <Row k="Eval score" v={<EvalScore stats={action.stats} />} />
            <Row k="Decisions" v={decisionsLine(action.stats.decisions)} />
          </dl>
        </div>
        <div>
          <h4 className="mb-2 text-[12px] font-medium text-fg-muted">{next ? `Ready for ${next.target}?` : "Promotion"}</h4>
          {next ? <PromotionBars check={next} bar={bar} /> : <div className="text-[13px] text-fg-muted">Already at the top level.</div>}
        </div>
      </div>

      {editingLimits ? <LimitsEditor agent={agent.name} command={command} action={action} onClose={() => setEditingLimits(false)} onChanged={onChanged} /> : null}

      <ChangeLevel agent={agent} command={command} current={current} onChanged={onChanged} />
    </Card>
  );
}

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <dt className="text-fg-muted">{k}</dt>
      <dd className="text-right tabular-nums">{v}</dd>
    </div>
  );
}

function PromotionBars({ check, bar }: { check: PromotionCheck; bar?: PromotionBar }) {
  const s = check.stats;
  const items: { label: string; ok: boolean | null; detail: string }[] = [];
  if (bar) {
    items.push({
      label: "Eval score",
      ok: s.eval ? s.eval.score >= bar.min_eval_score : false,
      detail: `${s.eval ? pct(s.eval.score) : "none"} of ${pct(bar.min_eval_score)} needed`,
    });
    items.push({ label: "Real cases", ok: s.real_cases >= bar.min_real_cases, detail: `${s.real_cases} of ${bar.min_real_cases} needed` });
    items.push({
      label: "Override rate",
      ok: s.reviewed ? s.override_rate <= bar.max_override_rate : null,
      detail: s.reviewed ? `${pct(s.override_rate, 1)}, at most ${pct(bar.max_override_rate)}` : `nothing reviewed yet (at most ${pct(bar.max_override_rate)})`,
    });
  }
  return (
    <div className="space-y-1.5">
      {items.map((it) => (
        <div key={it.label} className="flex items-start gap-2 text-[13px]">
          <span
            className={clsx(
              "mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full",
              it.ok === true ? "bg-ok-soft text-ok" : it.ok === false ? "bg-danger-soft text-danger" : "bg-bg-muted text-fg-subtle",
            )}
          >
            {it.ok === true ? <Check className="size-3" /> : it.ok === false ? <X className="size-3" /> : <Minus className="size-3" />}
          </span>
          <span>
            {it.label} <span className="text-fg-subtle">· {it.detail}</span>
          </span>
        </div>
      ))}
      <div className={clsx("pt-1 text-[13px] font-medium", check.allowed ? "text-ok" : "text-fg-muted")}>
        {check.allowed ? `Clears the bar for ${check.target}.` : check.reasons.length ? `Not yet: ${check.reasons.join("; ")}.` : "Not yet."}
      </div>
    </div>
  );
}

function ChangeLevel({ agent, command, current, onChanged }: { agent: AgentDetail; command: string; current: Level; onChanged: () => void }) {
  const { can } = useSession();
  const toast = useToast();
  const allowed = can("agents.set_autonomy");
  const [level, setLevel] = useState<Level>(current);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<PromotionCheck | null>(null);
  const [checking, setChecking] = useState(false);

  useEffect(() => {
    setPreview(null);
    setError(null);
    if (level === current || LEVELS.indexOf(level) < LEVELS.indexOf(current)) return;
    let alive = true;
    setChecking(true);
    getPromotion(agent.name, command, level)
      .then((p) => alive && setPreview(p))
      .catch(() => undefined)
      .finally(() => alive && setChecking(false));
    return () => {
      alive = false;
    };
  }, [agent.name, command, level, current]);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      const out = await setAutonomy({ agent: agent.name, action: command, level, reason: reason.trim() });
      if (out.status === "pending_approval") toast.info("Change waiting for approval", out.rules.join(" ") || undefined);
      else toast.ok(`${humanize(command)} is now ${level}`, `${LEVEL_INFO[level].name}. Recorded in the audit trail.`);
      setReason("");
      onChanged();
    } catch (e) {
      setError(e instanceof ApiError ? (e.status === 409 ? e.message.replace(/^promotion bar not met: /, "The promotion bar isn't met: ") : e.friendly) : String(e));
    } finally {
      setBusy(false);
    }
  };

  const lowering = LEVELS.indexOf(level) < LEVELS.indexOf(current);
  return (
    <div className="border-t border-line bg-bg-subtle px-4 py-3">
      <div className="flex flex-wrap items-end gap-2">
        <label className="block">
          <span className="mb-1 block text-[12px] text-fg-subtle">Change level</span>
          <select className="input w-44" value={level} onChange={(e) => setLevel(e.target.value as Level)} disabled={!allowed}>
            {LEVELS.map((l) => (
              <option key={l} value={l}>
                {l} · {LEVEL_INFO[l].name}
              </option>
            ))}
          </select>
        </label>
        <label className="block min-w-[220px] flex-1">
          <span className="mb-1 block text-[12px] text-fg-subtle">Reason (goes in the audit trail)</span>
          <input className="input" value={reason} onChange={(e) => setReason(e.target.value)} placeholder={lowering ? "e.g. careful during year end" : "e.g. 3 months without overrides"} disabled={!allowed} maxLength={500} />
        </label>
        <Button variant="primary" loading={busy} disabled={!allowed || level === current || reason.trim().length < 3} onClick={submit}>
          Set {level}
        </Button>
      </div>
      <div className="mt-2 min-h-[18px] text-[13px]">
        {!allowed ? (
          <span className="text-fg-subtle">You don&apos;t have permission to change autonomy (agents.set_autonomy). An admin can.</span>
        ) : checking ? (
          <span className="inline-flex items-center gap-1.5 text-fg-subtle">
            <Spinner className="size-3" /> Checking the bar for {level}
          </span>
        ) : lowering ? (
          <span className="text-fg-muted">Lowering is always allowed.</span>
        ) : preview ? (
          preview.allowed ? (
            <span className="text-ok">Clears the bar for {level}.</span>
          ) : (
            <span className="text-warn">The server will refuse this: {preview.reasons.join("; ")}.</span>
          )
        ) : null}
      </div>
      {error ? (
        <div className="mt-2">
          <InlineError>{error}</InlineError>
        </div>
      ) : null}
    </div>
  );
}
