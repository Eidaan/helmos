"use client";

import clsx from "clsx";
import { FlaskConical } from "lucide-react";
import { useState } from "react";
import { getAgentEvals, setLimits, shadowRun } from "@/lib/api";
import { dateTime, humanize, money, pct, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import { LEVELS, type ActionConfig, type AgentDetail, type EvalCase, type EvalHistoryRow, type Level, type RunRequest, type SetLimitsIn, type ShadowResult } from "@/lib/types";
import { ConfidenceHint, DecisionBadge, Disclosure, errorText, reportChange } from "./config";
import { useToast } from "./toast";
import { Button, Card, EmptyState, ErrorState, InlineError, KV, LEVEL_INFO, LevelBadge, LoadingRows, Section, TextLink } from "./ui";

/* ------------------------------------------------------------------ limits */

/** Edit one action's limits. Only the fields that differ from today are sent. */
export function LimitsEditor({ agent, command, action, onClose, onChanged }: { agent: string; command: string; action: ActionConfig; onClose: () => void; onChanged: () => void }) {
  const toast = useToast();
  const [maxAmount, setMaxAmount] = useState(action.max_amount ?? "");
  const [minConf, setMinConf] = useState(String(action.min_confidence));
  const [dailyCap, setDailyCap] = useState(action.daily_cap === null ? "" : String(action.daily_cap));
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const amt = maxAmount.trim();
  const amtN = toNumber(amt);
  const amtError = amt && !(Number.isFinite(amtN) && amtN >= 0) ? "A number, 0 or more." : undefined;
  const conf = toNumber(minConf);
  const confError = !(Number.isFinite(conf) && conf >= 0.5 && conf <= 1) ? "Between 0.5 and 1." : undefined;
  const cap = dailyCap.trim();
  const capN = toNumber(cap);
  const capError = cap && !(Number.isInteger(capN) && capN >= 0 && capN <= 10000) ? "A whole number from 0 to 10,000." : undefined;

  const patch: Partial<SetLimitsIn> = {};
  const curAmt = action.max_amount === null ? null : toNumber(action.max_amount);
  if (!amt && curAmt !== null) patch.max_amount = null;
  else if (amt && !amtError && amtN !== curAmt) patch.max_amount = amt;
  if (!confError && conf !== action.min_confidence) patch.min_confidence = conf;
  if (!cap && action.daily_cap !== null) patch.daily_cap = null;
  else if (cap && !capError && capN !== action.daily_cap) patch.daily_cap = capN;
  const changed = Object.keys(patch).length;
  const ready = changed > 0 && !amtError && !confError && !capError && reason.trim().length >= 3;

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const out = await setLimits({ agent, action: command, ...patch, reason: reason.trim() });
      reportChange(toast, out, { title: `Limits changed on ${humanize(command)}`, body: "Recorded in the audit trail." });
      onClose();
      onChanged();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="border-t border-line bg-bg-subtle px-4 py-3 anim-fade">
      <div className="grid gap-3 sm:grid-cols-3">
        <label className="block">
          <span className="mb-1 block text-[12px] text-fg-subtle">Max amount (INR)</span>
          <input className="input tabular-nums" inputMode="decimal" value={maxAmount} onChange={(e) => setMaxAmount(e.target.value)} placeholder="No limit" aria-invalid={!!amtError} />
          <span className={clsx("mt-1 block text-[12px]", amtError ? "text-danger" : "text-fg-subtle")}>{amtError ?? (amt && Number.isFinite(amtN) ? money(amtN) : "Empty removes the limit.")}</span>
        </label>
        <label className="block">
          <span className="mb-1 block text-[12px] text-fg-subtle">Min confidence</span>
          <input className="input tabular-nums" type="number" min={0.5} max={1} step={0.05} value={minConf} onChange={(e) => setMinConf(e.target.value)} aria-invalid={!!confError} />
          <span className={clsx("mt-1 block text-[12px]", confError ? "text-danger" : "text-fg-subtle")}>{confError ?? `${pct(conf)} or more to act alone.`}</span>
        </label>
        <label className="block">
          <span className="mb-1 block text-[12px] text-fg-subtle">Daily cap</span>
          <input className="input tabular-nums" type="number" min={0} max={10000} step={1} value={dailyCap} onChange={(e) => setDailyCap(e.target.value)} placeholder="None" aria-invalid={!!capError} />
          <span className={clsx("mt-1 block text-[12px]", capError ? "text-danger" : "text-fg-subtle")}>{capError ?? "Empty removes the cap."}</span>
        </label>
      </div>
      <div className="mt-3 flex flex-wrap items-end gap-2">
        <label className="block min-w-[220px] flex-1">
          <span className="mb-1 block text-[12px] text-fg-subtle">Reason (goes in the audit trail)</span>
          <input className="input" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} placeholder="e.g. year end, keep large orders with a person" />
        </label>
        <Button variant="primary" loading={busy} disabled={!ready} onClick={save}>
          Save limits
        </Button>
        <Button variant="ghost" onClick={onClose} disabled={busy}>
          Cancel
        </Button>
      </div>
      <div className="mt-2 min-h-[18px] text-[13px] text-fg-subtle">{changed ? `${changed} limit${changed === 1 ? "" : "s"} will change.` : "Nothing changed yet."}</div>
      {error ? <InlineError>{error}</InlineError> : null}
    </div>
  );
}

/* ------------------------------------------------------------------ shadow run */

const TRIGGERS: RunRequest["type"][] = ["email", "manual", "schedule", "question"];

export function ShadowPanel({ agent }: { agent: AgentDetail }) {
  const { can } = useSession();
  const allowed = can("agents.run");
  const actions = Object.entries(agent.actions);
  const [type, setType] = useState<RunRequest["type"]>(agent.name === "ask" ? "question" : "email");
  const [sender, setSender] = useState("");
  const [subject, setSubject] = useState("");
  const [text, setText] = useState("");
  const [levels, setLevels] = useState<Record<string, Level | "">>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ShadowResult | null>(null);

  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      const chosen = Object.fromEntries(Object.entries(levels).filter(([, l]) => l)) as Record<string, Level>;
      const body = {
        type,
        text: text.trim() || null,
        sender: type === "email" ? sender.trim() || null : null,
        subject: type === "email" ? subject.trim() || null : null,
        levels: chosen,
      };
      setResult(await shadowRun(agent.name, body));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Section title="Shadow run" aside={<span className="text-[12px] text-fg-subtle">Nothing runs and nothing reaches the Inbox. Shadow runs never count toward promotion.</span>}>
      <Card>
        {!allowed ? (
          <div className="px-4 py-6 text-[13px] text-fg-muted">You don&apos;t have permission to run agents (agents.run).</div>
        ) : (
          <>
            <div className="grid gap-4 p-4 lg:grid-cols-[1.4fr_1fr]">
              <div className="space-y-3">
                <div className="grid gap-3 sm:grid-cols-[160px_1fr]">
                  <label className="block">
                    <span className="mb-1 block text-[12px] text-fg-subtle">Trigger</span>
                    <select className="input" value={type} onChange={(e) => setType(e.target.value as RunRequest["type"])}>
                      {TRIGGERS.map((t) => (
                        <option key={t} value={t}>
                          {humanize(t)}
                        </option>
                      ))}
                    </select>
                  </label>
                  {type === "email" ? (
                    <label className="block">
                      <span className="mb-1 block text-[12px] text-fg-subtle">From</span>
                      <input className="input" value={sender} onChange={(e) => setSender(e.target.value)} maxLength={320} placeholder="mansi@example.com" />
                    </label>
                  ) : null}
                </div>
                {type === "email" ? (
                  <label className="block">
                    <span className="mb-1 block text-[12px] text-fg-subtle">Subject</span>
                    <input className="input" value={subject} onChange={(e) => setSubject(e.target.value)} maxLength={300} placeholder="Order for next week" />
                  </label>
                ) : null}
                <label className="block">
                  <span className="mb-1 block text-[12px] text-fg-subtle">{type === "email" ? "Body" : type === "question" ? "Question" : "Text"}</span>
                  <textarea
                    className="input min-h-[110px] resize-y"
                    value={text}
                    onChange={(e) => setText(e.target.value)}
                    maxLength={20000}
                    placeholder={type === "email" ? "Hi Eidaan, please send 10 boxes of Assam tea 500 g. Thanks, Mansi" : ""}
                  />
                </label>
              </div>
              <div>
                <span className="mb-1 block text-[12px] text-fg-subtle">Try at these levels</span>
                {!actions.length ? (
                  <div className="text-[13px] text-fg-muted">This agent has no actions to try at other levels.</div>
                ) : (
                  <div className="space-y-2">
                    {actions.map(([cmd, act]) => (
                      <label key={cmd} className="flex items-center justify-between gap-3">
                        <span className="min-w-0 truncate text-[13px]" title={cmd}>
                          {humanize(cmd)}
                        </span>
                        <select className="input w-44 shrink-0" value={levels[cmd] ?? ""} onChange={(e) => setLevels((l) => ({ ...l, [cmd]: e.target.value as Level | "" }))}>
                          <option value="">Now, {act.autonomy}</option>
                          {LEVELS.map((l) => (
                            <option key={l} value={l}>
                              {l} · {LEVEL_INFO[l].name}
                            </option>
                          ))}
                        </select>
                      </label>
                    ))}
                  </div>
                )}
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2 border-t border-line bg-bg-subtle px-4 py-3">
              <Button variant="primary" loading={busy} onClick={run} disabled={!text.trim() && type !== "schedule"}>
                <FlaskConical className="size-3.5" /> Run in shadow
              </Button>
              <span className="text-[13px] text-fg-muted">The agent plans as usual; governance says what it would do.</span>
            </div>
            {error ? (
              <div className="border-t border-line px-4 py-3">
                <InlineError>{error}</InlineError>
              </div>
            ) : null}
            {result ? <ShadowResultView r={result} /> : null}
          </>
        )}
      </Card>
    </Section>
  );
}

function ShadowResultView({ r }: { r: ShadowResult }) {
  return (
    <div className="border-t border-line anim-fade">
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 text-[13px]">
        <span className="text-fg-muted">{r.summary || (r.status === "skipped" ? "The run stopped before planning." : "The agent planned nothing.")}</span>
        <TextLink href={`/agents/runs/${r.run_id}`}>Open the run trace</TextLink>
      </div>
      {!r.decisions.length ? null : (
        <ol className="divide-y divide-line border-t border-line">
          {r.decisions.map((d, i) => (
            <li key={i} className="flex flex-wrap items-start gap-x-3 gap-y-1 px-4 py-3 text-[13px]">
              <span className="w-5 shrink-0 font-mono text-fg-subtle tabular-nums">{i + 1}</span>
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{d.command === "flag" ? "Flag for a person" : humanize(d.command)}</span>
                  <DecisionBadge decision={d.decision} />
                  {d.command !== "flag" ? <LevelBadge level={d.autonomy} /> : null}
                  <ConfidenceHint value={d.confidence} />
                </div>
                <div className="mt-0.5 text-fg-muted">{d.reason}</div>
              </div>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ eval cases */

export function EvalCases({ name }: { name: string }) {
  const evals = useApi(() => getAgentEvals(name), [name]);
  const d = evals.data;
  return (
    <Section title="Eval cases" aside={d ? <span className="text-[12px] text-fg-subtle">{d.suites.reduce((n, s) => n + s.cases.length, 0)} golden cases</span> : null}>
      {evals.loading && !d ? (
        <Card>
          <LoadingRows rows={4} />
        </Card>
      ) : evals.error || !d ? (
        <Card>
          <ErrorState error={evals.error} onRetry={evals.reload} compact />
        </Card>
      ) : (
        <div className="space-y-4">
          <Card title="Recent results">
            {!d.history.length ? (
              <div className="px-4 py-8 text-center text-[13px] text-fg-muted">The eval suite has not run for this agent yet.</div>
            ) : (
              <div className="divide-y divide-line">
                {d.history.map((h, i) => (
                  <HistoryRow key={`${h.run_at}-${i}`} h={h} />
                ))}
              </div>
            )}
          </Card>
          {!d.suites.length ? (
            <Card>
              <EmptyState title="No eval cases" hint="No golden cases are written for this agent yet." />
            </Card>
          ) : (
            d.suites.map((s) => (
              <Card key={s.file} title={<span className="font-mono text-[13px]">{s.suite}</span>} actions={<span className="text-[12px] text-fg-subtle">{s.cases.length} cases</span>}>
                <div className="divide-y divide-line">
                  {s.cases.map((c) => (
                    <CaseRow key={c.id} c={c} />
                  ))}
                </div>
              </Card>
            ))
          )}
        </div>
      )}
    </Section>
  );
}

function HistoryRow({ h }: { h: EvalHistoryRow }) {
  const head = (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px]">
      <span className="font-mono text-[12px]">{h.suite}</span>
      <span className={clsx("tabular-nums", h.score >= 0.95 ? "text-ok" : h.score >= 0.8 ? "text-warn" : "text-danger")}>{pct(h.score)}</span>
      <span className="text-fg-muted tabular-nums">
        {h.passed} of {h.cases} passed
      </span>
      <span className="ml-auto text-[12px] text-fg-subtle">{dateTime(h.run_at)}</span>
    </div>
  );
  if (!h.failures.length) return <div className="px-4 py-3 pl-10">{head}</div>;
  return (
    <Disclosure summary={head}>
      <ul className="space-y-1.5 text-[13px]">
        {h.failures.map((f, i) => (
          <li key={i}>
            <span className="font-mono text-[12px]">{f.case}</span> <span className="text-fg-muted">{f.problem}</span>
          </li>
        ))}
      </ul>
    </Disclosure>
  );
}

function CaseRow({ c }: { c: EvalCase }) {
  return (
    <Disclosure
      summary={
        <div className="text-[13px]">
          <span className="font-mono text-[12px]">{c.id}</span>
          {c.input ? <div className="mt-0.5 truncate text-fg-muted">{c.input}</div> : null}
        </div>
      }
    >
      <div className="space-y-3">
        <KV
          rows={[
            ["From", c.sender ?? "—"],
            ["Subject", c.subject ?? "—"],
            ["Today", c.today ?? "—"],
            ["Set up first", c.setup_steps.length ? c.setup_steps.map((s) => humanize(s)).join(", ") : "—"],
          ]}
        />
        {c.input ? <div className="rounded-md border border-line bg-bg px-3 py-2 font-mono text-[12px] leading-relaxed whitespace-pre-wrap">{c.input}</div> : null}
        <div>
          <div className="mb-1 text-[12px] font-medium text-fg-muted">Expected</div>
          <pre className="overflow-x-auto rounded-md border border-line bg-bg px-3 py-2 font-mono text-[12px]">{JSON.stringify(c.expect, null, 2)}</pre>
        </div>
      </div>
    </Disclosure>
  );
}
