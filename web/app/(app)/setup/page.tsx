"use client";

import clsx from "clsx";
import { ArrowRight, CircleHelp } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { Note } from "@/components/books-actions";
import { ConfidenceHint, errorText, reportChange, settingValue, SetupTabs } from "@/components/config";
import { INBOX_CHANGED } from "@/components/shell";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, EmptyState, InlineError, PageHeader } from "@/components/ui";
import { applySetup, previewSetup, sendToSetupAgent } from "@/lib/api";
import { useSession } from "@/lib/session";
import type { RunResponse, SetupChoice, SetupPlan } from "@/lib/types";

const MIN = 30;
const MAX = 5000;

const PLACEHOLDER =
  "Eidaan Traders Pvt Ltd is a wholesale tea and coffee distributor in Pune. Stock is kept in Bhiwandi and Nagpur. " +
  "Turnover last year was Rs 18 crore. Any order above 3 lakh needs my approval.";

export default function SetupPage() {
  const { can } = useSession();
  const allowed = can("read:settings.config");
  const [text, setText] = useState("");
  const [plan, setPlan] = useState<SetupPlan | null>(null);
  const [planText, setPlanText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!allowed) {
    return (
      <div>
        <PageHeader title="Setup" />
        <EmptyState title="You don't have access to settings" hint="Ask an admin for a role that can read the company settings." />
      </div>
    );
  }

  const trimmed = text.trim();
  const preview = async (body = trimmed) => {
    setBusy(true);
    setError(null);
    try {
      const p = await previewSetup(body);
      setPlan(p);
      setPlanText(body);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div>
      <PageHeader title="Setup" subtitle="Describe the company in plain words. Helmos shows the settings it reads from them before anything changes.">
        <SetupTabs className="mt-4 -mb-1" />
      </PageHeader>

      <div className="space-y-6 px-5 py-6 md:px-8">
        <Card>
          <div className="p-4">
            <label className="block">
              <span className="mb-1 block text-[13px] font-medium text-fg-muted">Describe your company</span>
              <textarea
                className="input min-h-[140px] resize-y leading-relaxed"
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder={PLACEHOLDER}
                maxLength={MAX}
              />
            </label>
            <div className="mt-1 flex flex-wrap items-center justify-between gap-2 text-[12px] text-fg-subtle">
              <span>What it sells and to whom, where it is, its GSTIN, last year&apos;s turnover, where stock is kept and who approves large orders.</span>
              <span className={clsx("tabular-nums", trimmed.length > 0 && trimmed.length < MIN && "text-warn")}>
                {trimmed.length < MIN ? `${trimmed.length} of at least ${MIN} characters` : `${trimmed.length} characters`}
              </span>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2 border-t border-line bg-bg-subtle px-4 py-3">
            <Button variant="primary" loading={busy} disabled={trimmed.length < MIN} onClick={() => preview()}>
              Preview
            </Button>
            <span className="text-[13px] text-fg-muted">Nothing changes until you apply.</span>
          </div>
          {error ? (
            <div className="border-t border-line px-4 py-3">
              <InlineError>{error}</InlineError>
            </div>
          ) : null}
        </Card>

        {plan ? <PlanView plan={plan} text={planText} stale={planText !== trimmed} onApplied={() => preview(planText)} /> : null}
      </div>
    </div>
  );
}

function PlanView({ plan, text, stale, onApplied }: { plan: SetupPlan; text: string; stale: boolean; onApplied: () => void }) {
  const packChoice = plan.choices.find((c) => c.key === "pack");
  const currentPack = typeof packChoice?.current === "string" ? packChoice.current : plan.pack;
  const packBlocked = plan.pack_locked && plan.pack !== currentPack;
  const changing = plan.choices.filter((c) => c.changes && !(packBlocked && c.key === "pack"));
  const packInfo = plan.packs.find((p) => p.name === plan.pack);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h2 className="text-[16px] font-medium">
            Reads as a {plan.pack} company{packInfo?.industry ? <span className="font-normal text-fg-muted">, {packInfo.industry}</span> : null}
          </h2>
          <p className="mt-0.5 text-[13px] text-fg-muted">
            {changing.length ? `${changing.length} of ${plan.choices.length} settings would change.` : "Nothing would change."}{" "}
            <ConfidenceHint value={plan.confidence} />
          </p>
        </div>
        {stale ? <Badge tone="warn">The description changed since this preview</Badge> : null}
      </div>

      {packBlocked ? (
        <Note>
          The books already have entries, so the company stays on the {currentPack} pack. The pack can&apos;t change once books have entries. The other settings below still
          apply.
        </Note>
      ) : null}

      <Card title="Settings">
        <div className="overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th>Setting</th>
                <th>Now</th>
                <th>New</th>
                <th>Why</th>
                <th className="num">Confidence</th>
              </tr>
            </thead>
            <tbody>
              {plan.choices.map((c) => (
                <ChoiceRow key={c.key} c={c} blocked={packBlocked && c.key === "pack"} />
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      {plan.questions.length ? (
        <section className="rounded-xl border border-warn/30 bg-warn-soft">
          <header className="flex items-center gap-2 border-b border-warn/20 px-4 py-3">
            <CircleHelp className="size-4 text-warn" />
            <h2 className="text-[14px] font-medium">
              {plan.questions.length === 1 ? "One question the description doesn't answer" : `${plan.questions.length} questions the description doesn't answer`}
            </h2>
          </header>
          <ul className="space-y-1.5 px-4 py-3 text-[14px]">
            {plan.questions.map((q) => (
              <li key={q} className="flex gap-2">
                <span className="text-fg-subtle">·</span>
                <span>{q}</span>
              </li>
            ))}
          </ul>
          <div className="border-t border-warn/20 px-4 py-2.5 text-[13px] text-fg-muted">
            Add the answers to the description and preview again, or apply now and set them later.
          </div>
        </section>
      ) : null}

      <Actions plan={plan} text={text} stale={stale} pack={packBlocked ? currentPack : plan.pack} changes={changing.length} onApplied={onApplied} />
    </div>
  );
}

function ChoiceRow({ c, blocked }: { c: SetupChoice; blocked: boolean }) {
  const muted = !c.changes || blocked;
  return (
    <tr className={clsx(muted && "text-fg-subtle")}>
      <td className="align-top">
        <div className={clsx(!muted && "font-medium")}>{c.label}</div>
        <code className="font-mono text-[11px] text-fg-subtle">{c.key}</code>
      </td>
      <td className="max-w-[220px] align-top break-words">{settingValue(c.current)}</td>
      <td className="max-w-[220px] align-top break-words">
        {muted ? (
          <span>{blocked ? "Stays as it is" : "No change"}</span>
        ) : (
          <span className="inline-flex items-start gap-1.5">
            <ArrowRight className="mt-0.5 size-3.5 shrink-0 text-fg-subtle" />
            <span>{settingValue(c.value)}</span>
          </span>
        )}
      </td>
      <td className="max-w-[360px] align-top">
        <div className={clsx(!muted && "text-fg-muted")}>{c.reason}</div>
        {c.evidence ? <div className="mt-1 text-[12px] text-fg-subtle italic">&ldquo;{c.evidence}&rdquo;</div> : null}
      </td>
      <td className="num align-top">
        <ConfidenceHint value={c.confidence} />
      </td>
    </tr>
  );
}

function Actions({ plan, text, stale, pack, changes, onApplied }: { plan: SetupPlan; text: string; stale: boolean; pack: string; changes: number; onApplied: () => void }) {
  const { can } = useSession();
  const toast = useToast();
  const canApply = can("setup.apply");
  const canAgent = can("agents.run");
  const [confirming, setConfirming] = useState(false);
  const [reason, setReason] = useState("Setup from the company description");
  const [busy, setBusy] = useState<"apply" | "agent" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState<RunResponse | null>(null);

  if (!canApply && !canAgent) return null;

  const apply = async () => {
    setBusy("apply");
    setError(null);
    try {
      const out = await applySetup({ pack, overrides: plan.overrides, reason: reason.trim() });
      const r = out.result;
      const added = [r.accounts_added ? `${r.accounts_added} accounts` : "", r.warehouses_added ? `${r.warehouses_added} stock locations` : ""].filter(Boolean).join(" and ");
      if (reportChange(toast, out, { title: "Settings applied", body: added ? `Added ${added}. Recorded in the audit trail.` : "Recorded in the audit trail." })) onApplied();
      setConfirming(false);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  };

  const toAgent = async () => {
    setBusy("agent");
    setError(null);
    try {
      setSent(await sendToSetupAgent(text));
      window.dispatchEvent(new Event(INBOX_CHANGED));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  };

  const item = sent?.decisions.map((d) => d.inbox_item_id).find((x): x is string => typeof x === "string");

  return (
    <Card>
      <div className="flex flex-wrap items-center gap-2 px-4 py-3">
        {canApply ? (
          <Button variant="primary" disabled={stale || changes === 0 || confirming} onClick={() => setConfirming(true)}>
            Apply settings
          </Button>
        ) : null}
        {canAgent ? (
          <Button loading={busy === "agent"} disabled={stale} onClick={toAgent}>
            Send to Setup agent
          </Button>
        ) : null}
        <span className="text-[13px] text-fg-muted">
          {stale ? "Preview the new description first." : canAgent ? "The Setup agent puts the same plan in the Inbox for an admin to approve." : null}
        </span>
      </div>

      {confirming ? (
        <div className="border-t border-line bg-bg-subtle px-4 py-3 anim-fade">
          <p className="text-[13px]">
            Apply {changes} change{changes === 1 ? "" : "s"} to the company settings on the {pack} pack. This replaces those settings, is recorded in the audit trail, and
            may wait in the Inbox for an approval.
          </p>
          <div className="mt-3 flex flex-wrap items-end gap-2">
            <label className="block min-w-[240px] flex-1">
              <span className="mb-1 block text-[12px] text-fg-subtle">Reason (goes in the audit trail)</span>
              <input className="input" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />
            </label>
            <Button variant="primary" loading={busy === "apply"} disabled={reason.trim().length < 3} onClick={apply}>
              Apply {changes} change{changes === 1 ? "" : "s"}
            </Button>
            <Button variant="ghost" onClick={() => setConfirming(false)} disabled={busy === "apply"}>
              Cancel
            </Button>
          </div>
        </div>
      ) : null}

      {sent ? (
        <div className="border-t border-line px-4 py-3 text-[13px] anim-fade">
          <span className="text-fg-muted">{sent.summary || "The Setup agent read the description."} </span>
          <Link href={item ? `/?item=${item}` : "/"} className="inline-flex items-center gap-1 font-medium text-accent hover:underline">
            Review it in the Inbox <ArrowRight className="size-3.5" />
          </Link>
        </div>
      ) : null}

      {error ? (
        <div className="border-t border-line px-4 py-3">
          <InlineError>{error}</InlineError>
        </div>
      ) : null}
    </Card>
  );
}
