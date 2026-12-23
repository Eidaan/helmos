"use client";

import clsx from "clsx";
import { ArrowLeft, Bot, CheckCircle2, MessageSquareText, CircleDot, Flag, Pencil, ScrollText, ShieldAlert, ShieldCheck, X } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Fragment, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { EvidenceView, WhyWaiting } from "@/components/evidence";
import { SchemaForm, type Lookups } from "@/components/schema-form";
import { INBOX_CHANGED } from "@/components/shell";
import { useToast } from "@/components/toast";
import { statusLabel, Button, EmptyState, ErrorState, InlineError, Kbd, LoadingRows, Section, Spinner, Tabs } from "@/components/ui";
import { ApiError, approveInboxItem, getInboxItem, listInbox, rejectInboxItem } from "@/lib/api";
import { ago, agoText, date, dateTime, humanize, money, pct } from "@/lib/format";
import { useApi, useHotkeys } from "@/lib/hooks";
import { invalidateLookups, loadLookups } from "@/lib/lookups";
import { diff, validate, type Change } from "@/lib/schema";
import { useSession } from "@/lib/session";
import type { InboxItem, InboxItemDetail } from "@/lib/types";

type Filter = "open" | "mine" | "all";
type Mode = "view" | "edit" | "review" | "reject";

function isInjection(i: Pick<InboxItem, "kind" | "title" | "evidence">): boolean {
  return i.kind === "flag" && (!!i.evidence?.findings?.length || /prompt injection/i.test(i.title));
}

function waitingReason(i: InboxItem): string | undefined {
  if (i.evidence?.why_waiting) return i.evidence.why_waiting;
  const m = /Waiting because (.+?)\.?$/.exec(i.summary ?? "");
  if (m) return m[1];
  if (i.source_type === "rule" && i.required_roles.length) return `an approval rule needs ${i.required_roles.map(humanize).join(" or ")}`;
  return undefined;
}

function blockedReason(i: InboxItem, userKey: string): string | null {
  if (i.can_decide) return null;
  if (i.status !== "open") return `Already ${i.status}`;
  if (i.requested_by === userKey) return "You raised this, so someone else has to decide it.";
  if (i.approvals.some((a) => `user:${a.user_id}` === userKey)) return "You've approved this already; it needs another approver.";
  if (i.source_type === "rule" && i.required_roles.length) return `Needs role ${i.required_roles.map((r) => r.replace(/_/g, " ")).join(" or ")}.`;
  if (i.command) return `Your role can't run ${i.command}.`;
  return "You can't decide this one.";
}

/** A proposal from a person's AI assistant: requested_by is mcp:<user id>, source the client's name. */
const isAssistant = (i: Pick<InboxItem, "source_type">) => i.source_type === "mcp";
const assistantLabel = (i: Pick<InboxItem, "source">) => (i.source ? `Assistant (${i.source})` : "Assistant");

function clone<T>(v: T): T {
  return JSON.parse(JSON.stringify(v ?? {})) as T;
}

export default function InboxPage() {
  const toast = useToast();
  const { userKey } = useSession();
  const [filter, setFilter] = useState<Filter>("open");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [showDetail, setShowDetail] = useState(false); // phone layout
  const [lookups, setLookups] = useState<Lookups>({});
  const initial = useRef<string | null>(null);
  const wanted = useSearchParams().get("item");

  const list = useApi(() => listInbox({ status: filter === "all" ? "all" : "open", mine: filter === "mine" }), [filter]);
  // Decisions first, then heads-ups; the list keeps the server's order inside each group.
  const items = useMemo(() => {
    const all = list.data ?? [];
    return [...all.filter((i) => i.kind !== "flag"), ...all.filter((i) => i.kind === "flag")];
  }, [list.data]);
  const firstFlag = items.findIndex((i) => i.kind === "flag");

  useEffect(() => {
    initial.current = new URLSearchParams(window.location.search).get("item");
    loadLookups()
      .then(setLookups)
      .catch(() => undefined);
  }, []);

  // Pick something to show once the list arrives.
  useEffect(() => {
    if (!list.data) return;
    if (initial.current) {
      setSelectedId(initial.current);
      setShowDetail(true);
      initial.current = null;
      return;
    }
    if (selectedId && list.data.some((i) => i.id === selectedId)) return;
    const wide = window.matchMedia("(min-width: 768px)").matches;
    setSelectedId(wide ? (list.data[0]?.id ?? null) : null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [list.data]);

  // A link to another item while the Inbox is open (from a message, or the guided tour).
  const loaded = list.data;
  useEffect(() => {
    if (!wanted || !loaded || initial.current) return;
    setSelectedId((cur) => (cur === wanted ? cur : wanted));
    setShowDetail(true);
    if (!loaded.some((i) => i.id === wanted) && filter !== "all") list.reload();
    loadLookups()
      .then(setLookups)
      .catch(() => undefined);
    // Only when the address asks for something new: the list changes after every decision.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wanted]);

  const select = useCallback((id: string | null) => {
    setSelectedId(id);
    setShowDetail(!!id);
    const url = new URL(window.location.href);
    if (id) url.searchParams.set("item", id);
    else url.searchParams.delete("item");
    window.history.replaceState(null, "", url.toString());
  }, []);

  const move = useCallback(
    (delta: number) => {
      if (!items.length) return;
      const idx = items.findIndex((i) => i.id === selectedId);
      const next = items[Math.max(0, Math.min(items.length - 1, (idx < 0 ? -1 : idx) + delta))];
      if (next) {
        select(next.id);
        document.querySelector(`[data-item="${next.id}"]`)?.scrollIntoView({ block: "nearest" });
      }
    },
    [items, select, selectedId],
  );

  /** Remove (or restore) an item locally, keeping the selection on a neighbour. */
  const removeLocal = useCallback(
    (id: string): (() => void) => {
      const before = list.data ?? [];
      const idx = before.findIndex((i) => i.id === id);
      const removed = before[idx];
      if (filter === "all") return () => undefined;
      const after = before.filter((i) => i.id !== id);
      list.setData(after);
      const neighbour = after[Math.min(idx, after.length - 1)];
      setSelectedId(neighbour?.id ?? null);
      if (!neighbour) setShowDetail(false);
      return () => {
        if (!removed) return;
        list.setData((cur) => {
          const arr = [...(cur ?? [])];
          arr.splice(Math.min(idx, arr.length), 0, removed);
          return arr;
        });
        setSelectedId(id);
      };
    },
    [filter, list],
  );

  const onDecided = useCallback(() => {
    window.dispatchEvent(new Event(INBOX_CHANGED));
    invalidateLookups();
    if (filter === "all") list.reload();
  }, [filter, list]);

  useHotkeys({
    j: () => move(1),
    k: () => move(-1),
    ArrowDown: (e) => {
      e.preventDefault();
      move(1);
    },
    ArrowUp: (e) => {
      e.preventDefault();
      move(-1);
    },
  });

  const counts = { open: filter === "open" && list.data ? items.length : undefined };

  return (
    <div className="flex h-[calc(100dvh-3.5rem-var(--tour-h,0px))] min-h-0">
      {/* List */}
      <section className={clsx("flex w-full min-w-0 flex-col border-r border-line md:w-[380px] md:shrink-0 lg:w-[420px]", showDetail && "hidden md:flex")}>
        <div className="flex items-end justify-between gap-2 px-4 pt-6 pb-4">
          <div>
            <h1 className="text-[22px] leading-7 font-medium">Inbox</h1>
            <p className="mt-1 text-[13px] text-fg-subtle">{list.data ? (filter === "all" ? `${items.length} items` : items.length ? `${items.length} waiting for a person` : "Nothing waiting") : "\u00a0"}</p>
          </div>
          <Tabs<Filter>
            value={filter}
            onChange={(f) => {
              setFilter(f);
              setSelectedId(null);
            }}
            tabs={[
              { value: "open", label: "Open", count: counts.open },
              { value: "mine", label: "Mine" },
              { value: "all", label: "All" },
            ]}
          />
        </div>
        <div className="scroll-thin flex-1 overflow-y-auto">
          {list.loading && !list.data ? (
            <LoadingRows rows={8} />
          ) : list.error ? (
            <ErrorState error={list.error} onRetry={list.reload} />
          ) : items.length === 0 ? (
            <EmptyState
              icon={<CheckCircle2 className="size-4" />}
              title={filter === "all" ? "Nothing here yet" : "Inbox zero"}
              hint={filter === "mine" ? "Nothing is waiting on you. Agents and rules will put work here when they need a person." : "Nothing is waiting for a person right now."}
            />
          ) : (
            <ul>
              {items.map((i, n) => (
                <Fragment key={i.id}>
                  {n === 0 && i.kind !== "flag" ? <GroupLabel>To approve</GroupLabel> : null}
                  {n === firstFlag ? <GroupLabel>Heads-ups</GroupLabel> : null}
                  <InboxRow item={i} active={i.id === selectedId} onClick={() => select(i.id)} />
                </Fragment>
              ))}
            </ul>
          )}
        </div>
        <div className="hidden h-10 items-center gap-4 border-t border-line px-4 text-[12px] text-fg-subtle md:flex">
          <span className="flex items-center gap-1">
            <Kbd>J</Kbd>
            <Kbd>K</Kbd> move
          </span>
          <span className="flex items-center gap-1">
            <Kbd>A</Kbd> approve
          </span>
          <span className="flex items-center gap-1">
            <Kbd>E</Kbd> edit
          </span>
          <span className="flex items-center gap-1">
            <Kbd>R</Kbd> reject
          </span>
          <span className="flex items-center gap-1">
            <Kbd>Esc</Kbd> close
          </span>
        </div>
      </section>

      {/* Detail */}
      <section className={clsx("min-w-0 flex-1 flex-col bg-bg", showDetail ? "flex" : "hidden md:flex")}>
        {selectedId ? (
          <Detail
            key={selectedId}
            id={selectedId}
            listItem={items.find((i) => i.id === selectedId)}
            lookups={lookups}
            userKey={userKey}
            onClose={() => select(null)}
            onDecide={async (kind, item, opts) => {
              // Plain decisions vanish at once; edited approvals stay put until the server
              // accepts them, so field errors can be shown against the edited form.
              const restore = opts.payload ? null : removeLocal(item.id);
              try {
                const res = kind === "reject" ? await rejectInboxItem(item.id, opts.note) : await approveInboxItem(item.id, { note: opts.note || null, payload: opts.payload ?? null });
                if (res.status === "awaiting_more_approvals") {
                  toast.ok("Approval recorded", `Needs ${res.required} approvals; ${res.approvals} so far.`);
                } else if (res.outcome?.status === "pending_approval") {
                  toast.show({
                    tone: "info",
                    title: "Approved, now waiting on a rule",
                    body: res.outcome.rules.join("; ") || "Another approval is needed.",
                    href: res.outcome.inbox_item_id ? `/?item=${res.outcome.inbox_item_id}` : undefined,
                    hrefLabel: "Open the new item",
                  });
                } else if (kind === "approve" && item.command && AFTER[item.command] && res.outcome?.status === "done") {
                  const next = AFTER[item.command](item, res.outcome.result);
                  toast.show({ tone: "ok", title: next.title, body: next.body, href: next.href, hrefLabel: next.label });
                } else {
                  const verb = res.status === "dismissed" ? "Dismissed" : res.status === "rejected" ? "Rejected" : opts.payload ? "Approved with changes" : "Approved";
                  toast.ok(verb, item.title);
                }
                if (!restore) removeLocal(item.id);
                onDecided();
                return null;
              } catch (e) {
                const err = e instanceof ApiError ? e : null;
                if (err?.status === 409) {
                  toast.info("Already decided", "Someone else decided this item first.");
                  if (!restore) removeLocal(item.id);
                  onDecided();
                  return null;
                }
                restore?.();
                if (err?.status !== 422) toast.error("Couldn't record the decision", err?.friendly ?? String(e));
                return err;
              }
            }}
          />
        ) : !list.data ? null : (
          <EmptyState
            icon={<ScrollText className="size-4" />}
            title={items.length ? "Pick an item" : "All clear"}
            hint={items.length ? "Use J and K to move through the list." : "When an agent needs a person, it shows up here with its evidence."}
          />
        )}
      </section>
    </div>
  );
}

function InboxRow({ item: i, active, onClick }: { item: InboxItem; active: boolean; onClick: () => void }) {
  const injection = isInjection(i);
  const Icon = injection ? ShieldAlert : i.kind === "flag" ? Flag : CircleDot;
  const conf = i.confidence !== null ? Number(i.confidence) : null;
  return (
    <li data-item={i.id} className="relative">
      {active ? <span aria-hidden className="absolute inset-y-0 left-0 w-[5px] border-x-2 border-rule" /> : null}
      <button onClick={onClick} className={clsx("flex min-h-[68px] w-full items-start gap-3 border-b border-line py-3 pr-4 pl-5 text-left transition-colors duration-150", active ? "bg-bg-muted" : "hover:bg-bg-hover")} aria-current={active}>
        <Icon strokeWidth={1.5} className={clsx("mt-0.5 size-4 shrink-0", injection ? "text-danger" : i.kind === "flag" ? "text-warn" : "text-fg-subtle")} />
        <div className="min-w-0 flex-1">
          <div className={clsx("truncate text-[14px]", i.status === "open" ? "text-fg" : "text-fg-muted")}>{i.title}</div>
          <div className="mt-1 flex items-center gap-1.5 text-[12px] text-fg-subtle">
            {injection ? (
              <span className="shrink-0 text-danger">Possible injection</span>
            ) : (
              <span className="truncate">{i.source_type === "rule" ? `Rule, ${humanize(i.source)}` : isAssistant(i) ? assistantLabel(i) : humanize(i.source)}</span>
            )}
            <span aria-hidden>·</span>
            <span className="shrink-0">{ago(i.created_at)}</span>
            {i.status !== "open" ? (
              <>
                <span aria-hidden>·</span>
                <span className="shrink-0">{statusLabel(i.status)}</span>
              </>
            ) : null}
          </div>
        </div>
        <div className="flex shrink-0 flex-col items-end gap-1 font-mono">
          <span className="text-[13px] text-fg tabular-nums">{i.amount ? money(i.amount) : "\u00a0"}</span>
          {conf !== null && i.kind !== "flag" ? (
            <span className={clsx("text-[12px] tabular-nums", conf < 0.6 ? "text-warn" : "text-fg-subtle")} title="How sure the agent is">
              {pct(conf)} sure
            </span>
          ) : null}
        </div>
      </button>
    </li>
  );
}

type DecideFn = (kind: "approve" | "reject", item: InboxItem, opts: { note?: string; payload?: Record<string, unknown> }) => Promise<ApiError | null>;

function Detail({ id, listItem, lookups, userKey, onClose, onDecide }: { id: string; listItem?: InboxItem; lookups: Lookups; userKey: string; onClose: () => void; onDecide: DecideFn }) {
  const detail = useApi(() => getInboxItem(id), [id]);
  const item: InboxItemDetail | undefined = detail.data ?? listItem;
  const [mode, setMode] = useState<Mode>("view");
  const [draft, setDraft] = useState<Record<string, unknown>>({});
  const [note, setNote] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [stamp, setStamp] = useState<Stamp | null>(null);
  const { me } = useSession();
  const noteRef = useRef<HTMLTextAreaElement>(null);

  const isFlag = item?.kind === "flag" || !item?.command;
  const schema = detail.data?.schema;
  const blocked = item ? blockedReason(item, userKey) : null;
  const canAct = !!item && item.status === "open" && !blocked;
  const canEdit = canAct && !isFlag && !!schema && item?.source_type !== "rule";
  const changes: Change[] = useMemo(() => (item && mode !== "view" ? diff(item.payload, draft) : []), [item, draft, mode]);

  useEffect(() => {
    if (mode === "reject") window.setTimeout(() => noteRef.current?.focus(), 20);
  }, [mode]);

  const startEdit = () => {
    if (!canEdit || !item) return;
    setDraft(clone(item.payload));
    setErrors({});
    setFormError(null);
    setMode("edit");
  };

  const decide = async (kind: "approve" | "reject", payload?: Record<string, unknown>) => {
    if (!item || busy) return;
    setBusy(true);
    setFormError(null);
    // Stamp the voucher first, so the decision is seen before the item leaves the list.
    setStamp(kind === "reject" ? "rejected" : isFlag ? "dismissed" : payload ? "approved with changes" : "approved");
    if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) await new Promise((r) => window.setTimeout(r, 520));
    const err = await onDecide(kind, item, { note: note.trim() || undefined, payload });
    setBusy(false);
    if (err) setStamp(null);
    if (err && err.status === 422) {
      setErrors(err.fieldErrors);
      setFormError(err.friendly);
      if (payload) setMode("edit");
    }
  };

  const review = () => {
    if (!schema) return;
    const errs = validate(draft, schema);
    setErrors(errs);
    if (Object.keys(errs).length) {
      setFormError("Fix the highlighted fields first.");
      return;
    }
    setFormError(null);
    setMode("review");
  };

  useHotkeys({
    a: () => {
      if (mode === "view" && canAct && !isFlag) void decide("approve");
    },
    e: () => {
      if (mode === "view") startEdit();
    },
    r: (e) => {
      if (mode === "view" && canAct) {
        e.preventDefault();
        setMode("reject");
      }
    },
    d: (e) => {
      if (mode === "view" && canAct && isFlag) {
        e.preventDefault();
        setMode("reject");
      }
    },
    Escape: () => {
      if (mode !== "view") {
        setMode(mode === "review" ? "edit" : "view");
        setErrors({});
        setFormError(null);
      } else onClose();
    },
  });

  if (!item) {
    return detail.error ? <ErrorState error={detail.error} onRetry={detail.reload} /> : <LoadingRows rows={10} />;
  }

  const injection = isInjection(item);
  const conf = item.confidence !== null ? Number(item.confidence) : null;
  const why = waitingReason(item);

  return (
    <div className="flex min-h-0 flex-1 flex-col anim-fade">
      <div className="flex h-12 shrink-0 items-center gap-2 border-b border-line px-4 md:px-8">
        <button onClick={onClose} className="-ml-1 rounded p-1 text-fg-subtle hover:bg-bg-hover hover:text-fg md:hidden" aria-label="Back to list">
          <ArrowLeft className="size-4" />
        </button>
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5 text-[13px] text-fg-muted">
          {item.source_type === "agent" ? (
            <Link href={`/agents/${item.source}`} className="inline-flex items-center gap-1 hover:text-fg">
              <Bot className="size-3.5" /> {humanize(item.source)} agent
            </Link>
          ) : isAssistant(item) ? (
            <span className="inline-flex items-center gap-1">
              <MessageSquareText className="size-3.5" /> {assistantLabel(item)}
            </span>
          ) : (
            <span className="inline-flex items-center gap-1">
              <ShieldCheck className="size-3.5" /> Rule {humanize(item.source)}
            </span>
          )}
          <span>·</span>
          <span title={dateTime(item.created_at)}>{agoText(item.created_at)}</span>
          {item.run_id ? (
            <>
              <span>·</span>
              <Link href={`/agents/runs/${item.run_id}`} className="hover:text-fg">
                view run
              </Link>
            </>
          ) : null}
        </div>
        {detail.loading ? <Spinner className="size-3.5" /> : null}
        <button onClick={onClose} className="hidden rounded p-1 text-fg-subtle hover:bg-bg-hover hover:text-fg md:block" aria-label="Close">
          <X className="size-4" />
        </button>
      </div>

      <div className="scroll-thin flex-1 overflow-y-auto px-4 py-6 md:px-8">
        <div className="mx-auto max-w-[760px]">
          {injection ? (
            <div className="mb-4 flex items-start gap-3 rounded-xl border border-danger/30 bg-danger-soft px-4 py-3">
              <ShieldAlert strokeWidth={1.5} className="mt-0.5 size-5 shrink-0 text-danger" />
              <div>
                <div className="text-[14px] font-medium text-danger">Possible prompt injection</div>
                <div className="mt-0.5 text-[13px] text-fg-muted">An incoming message tried to give the agent instructions. The agent did not follow them. Nothing was changed; dismiss once you&apos;ve had a look.</div>
              </div>
            </div>
          ) : null}

          <Voucher item={item} conf={conf} injection={injection} checker={item.status === "open" ? (stamp ? me.user.name : null) : null} stamp={stamp ?? (item.status !== "open" ? (item.status as Stamp) : null)} />

          {item.status === "open" ? <WhyWaiting text={why} /> : null}

          {item.status !== "open" && item.decision_note ? (
            <Section title="Decision">
              <div className="text-[14px]">
                {humanize(item.status)} {item.decided_at ? `on ${dateTime(item.decided_at)}` : ""}
                {item.decision_note ? <span className="text-fg-muted"> · &ldquo;{item.decision_note}&rdquo;</span> : null}
              </div>
            </Section>
          ) : null}

          {item.approvals.length ? (
            <Section title="Approvals so far">
              <ul className="space-y-1 text-[13px]">
                {item.approvals.map((a) => (
                  <li key={a.user_id}>
                    {a.label} <span className="text-fg-subtle">({a.roles.join(", ")})</span>
                    {a.note ? <span className="text-fg-muted"> · {a.note}</span> : null}
                  </li>
                ))}
              </ul>
            </Section>
          ) : null}

          <Section title="What it is based on">
            <EvidenceView evidence={item.evidence} />
          </Section>

          {item.command ? (
            <Section
              title={mode === "edit" ? "Change the details" : mode === "review" ? "Your changes" : "Details"}
              aside={
                mode === "view" && canEdit ? (
                  <button onClick={startEdit} className="inline-flex items-center gap-1 text-[13px] text-fg-muted hover:text-fg">
                    <Pencil className="size-3" /> Edit
                  </button>
                ) : null
              }
            >
              {!schema && detail.loading ? (
                <LoadingRows rows={3} />
              ) : mode === "review" ? (
                <DiffView changes={changes} lookups={lookups} />
              ) : schema ? (
                <div className={clsx(mode === "edit" && "rounded-lg border border-accent/30 p-4")}>
                  <SchemaForm schema={schema} value={mode === "edit" ? draft : item.payload} editing={mode === "edit"} onChange={setDraft} lookups={lookups} errors={errors} />
                </div>
              ) : (
                <pre className="overflow-x-auto rounded-md border border-line bg-bg-subtle p-3 text-[12px]">{JSON.stringify(item.payload, null, 2)}</pre>
              )}
              {mode === "edit" ? <p className="mt-2 text-[12px] text-fg-subtle">The agent learns from your edits; they also count toward its override rate on the Trust page.</p> : null}
            </Section>
          ) : null}
        </div>
      </div>

      {/* Decision bar */}
      {item.status === "open" ? (
        <div className="border-t border-line bg-bg px-4 py-3 md:px-8">
          {formError ? (
            <div className="mb-2.5">
              <InlineError>{formError}</InlineError>
            </div>
          ) : null}
          {blocked ? (
            <div className="flex items-center justify-between gap-3">
              <span className="text-[13px] text-fg-muted">{blocked}</span>
              <div className="flex gap-2">
                <Button disabled>{isFlag ? "Dismiss" : "Approve"}</Button>
              </div>
            </div>
          ) : mode === "reject" ? (
            <div className="space-y-2.5">
              <textarea
                ref={noteRef}
                className="input"
                rows={2}
                placeholder={isFlag ? "Optional note (what you did about it)" : "Optional note for the agent and the audit trail"}
                value={note}
                onChange={(e) => setNote(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) void decide(isFlag ? "approve" : "reject");
                }}
              />
              <div className="flex justify-end gap-2">
                <Button variant="ghost" onClick={() => setMode("view")} kbd="Esc">
                  Cancel
                </Button>
                {isFlag ? (
                  <Button variant="primary" loading={busy} onClick={() => decide("approve")} kbd="⌘↵">
                    Dismiss
                  </Button>
                ) : (
                  <Button variant="danger" loading={busy} onClick={() => decide("reject")} kbd="⌘↵">
                    Reject
                  </Button>
                )}
              </div>
            </div>
          ) : mode === "edit" ? (
            <div className="flex flex-wrap items-center justify-end gap-2">
              <span className="mr-auto text-[13px] text-fg-subtle">{changes.length ? `${changes.length} change${changes.length > 1 ? "s" : ""}` : "No changes yet"}</span>
              <Button variant="ghost" onClick={() => setMode("view")} kbd="Esc">
                Cancel
              </Button>
              <Button variant="primary" onClick={review} disabled={!changes.length}>
                Review changes
              </Button>
            </div>
          ) : mode === "review" ? (
            <div className="space-y-2.5">
              <input className="input" placeholder="Optional note: why you changed it" value={note} onChange={(e) => setNote(e.target.value)} />
              <div className="flex justify-end gap-2">
                <Button variant="ghost" onClick={() => setMode("edit")} kbd="Esc">
                  Back to editing
                </Button>
                <Button variant="primary" loading={busy} onClick={() => decide("approve", draft)}>
                  Approve with changes
                </Button>
              </div>
            </div>
          ) : (
            <div className="flex flex-wrap items-center justify-end gap-2">
              {isFlag ? (
                <Button variant="primary" onClick={() => setMode("reject")} kbd="D">
                  Dismiss
                </Button>
              ) : (
                <>
                  <Button variant="danger" onClick={() => setMode("reject")} kbd="R">
                    Reject
                  </Button>
                  <Button onClick={startEdit} disabled={!canEdit} kbd="E" title={item.source_type === "rule" ? "Rule approvals approve exactly what was requested" : undefined}>
                    Change it first
                  </Button>
                  <Button
                    variant="primary"
                    loading={busy}
                    onClick={() => decide("approve")}
                    kbd="A"
                    data-tour-for={item.command === "o2c.record_payment" ? "approve_payment" : item.command === "o2c.submit_sales_order" ? "approve" : undefined}
                  >
                    Approve
                  </Button>
                </>
              )}
            </div>
          )}
        </div>
      ) : null}
    </div>
  );
}

function GroupLabel({ children }: { children: ReactNode }) {
  return <li className="sticky top-0 z-[1] border-b border-line bg-bg-subtle/95 px-4 py-1.5 text-[12px] font-medium text-fg-subtle backdrop-blur">{children}</li>;
}

type Stamp = "approved" | "approved with changes" | "rejected" | "dismissed" | string;

const STAMP_TONE: Record<string, string> = {
  approved: "text-ok",
  "approved with changes": "text-ok",
  rejected: "text-danger",
  dismissed: "text-ink",
};

/** The proposal, set like a voucher slip: who prepared it, what it commits, who checks it. */
function Voucher({ item, conf, injection, checker, stamp }: { item: InboxItemDetail; conf: number | null; injection: boolean; checker: string | null; stamp: Stamp | null }) {
  const preparer = item.source_type === "agent" ? `${humanize(item.source)} agent` : isAssistant(item) ? assistantLabel(item) : `Rule: ${humanize(item.source)}`;
  const lines: [string, ReactNode, string?][] = [];
  if (item.command) lines.push(["If you approve", actionText(item.command)]);
  if (conf !== null) lines.push(["How sure the agent is", pct(conf), conf < 0.6 ? "text-warn" : undefined]);
  if (item.required_count > 1 || item.approvals.length) lines.push(["Approvals", `${item.approvals.length} of ${item.required_count}`]);
  return (
    <article className="relative overflow-hidden rounded-xl border border-line bg-bg-elevated anim-rise" aria-label={item.kind === "flag" ? "Heads-up" : "Proposal"}>
      <div className="p-5 md:p-6">
        <div className="flex items-center justify-between gap-3 text-[13px] text-fg-subtle">
          <span>{injection ? "Security warning" : item.kind === "flag" ? "Heads-up" : "Needs your approval"}</span>
          <span title={dateTime(item.created_at)}>{agoText(item.created_at)}</span>
        </div>
        <h2 className="mt-2 text-[20px] leading-7 font-medium text-pretty">{item.title}</h2>
        {item.summary ? <p className="mt-2 max-w-[62ch] text-[14px] leading-6 text-fg-muted">{item.summary}</p> : null}
        {item.amount ? <div className="mt-5 text-[30px] leading-none font-medium tracking-tight tabular-nums">{money(item.amount)}</div> : null}
        {lines.length ? (
          <dl className="mt-5 border-t border-line">
            {lines.map(([k, v, tone]) => (
              <div key={k} className="flex min-h-10 items-center justify-between gap-4 border-b border-line py-2 text-[14px]">
                <dt className="text-fg-subtle">{k}</dt>
                <dd className={clsx("text-right tabular-nums", tone ?? "text-fg")}>{v}</dd>
              </div>
            ))}
          </dl>
        ) : null}
        <div className="mt-5 grid grid-cols-2 gap-6 text-[13px]">
          <div>
            <div className="text-fg-subtle">Prepared by</div>
            <div className="mt-0.5 truncate">{preparer}</div>
          </div>
          <div>
            <div className="text-fg-subtle">Checked by</div>
            <div className="mt-0.5 truncate">{checker ?? (item.status === "open" ? <span className="text-fg-subtle">You, once you decide</span> : item.approvals.map((a) => a.label).join(", ") || "—")}</div>
          </div>
        </div>
      </div>
      {stamp ? (
        <div
          key={stamp}
          aria-label={`Stamped ${stamp}`}
          className={clsx(
            "pointer-events-none absolute top-14 right-5 rounded-md border-2 border-current px-3 py-1.5 text-center font-mono opacity-85 mix-blend-multiply anim-stamp dark:mix-blend-screen md:right-8",
            STAMP_TONE[stamp] ?? "text-fg-muted",
          )}
        >
          <div className="text-[16px] leading-5 font-medium">{stamp.charAt(0).toUpperCase() + stamp.slice(1)}</div>
          <div className="mt-0.5 text-[11px] leading-4">{item.decided_at ? date(item.decided_at) : date(new Date().toISOString())}</div>
        </div>
      ) : null}
    </article>
  );
}

/** After an approval that moves an order on: what happened, and the way to the next step. */
const AFTER: Record<string, (item: InboxItem, result: Record<string, unknown>) => { title: string; body: string; href: string; label: string }> = {
  "o2c.submit_sales_order": (_, r) => ({ title: `Order ${String(r.number ?? "")} confirmed`, body: "Next, send the goods.", href: `/sales/sales_orders/${String(r.id)}`, label: "Open the order" }),
  "o2c.record_payment": (item, r) => {
    const paid = (item.payload.allocations as { invoice_id: string }[] | undefined)?.[0]?.invoice_id;
    return {
      title: `Payment ${String(r.number ?? "")} recorded`,
      body: r.bank_line_matched ? "The invoice is settled and the bank line is ticked off." : "It is set against what the customer owes.",
      href: paid ? `/sales/invoices/${paid}` : `/sales/customers/${String(item.payload.customer_id)}`,
      label: paid ? "Open the invoice" : "Open the customer",
    };
  },
};

/** What a command does, in a few plain words, for the person deciding. */
const ACTIONS: Record<string, string> = {
  "o2c.record_payment": "Records the money received against the customer's invoices",
  "o2c.create_sales_order": "Creates the sales order",
  "o2c.submit_sales_order": "Confirms the order, so the goods can be sent",
  "o2c.send_quote": "Emails the quote to the customer",
  "o2c.send_reminder": "Emails a payment reminder to the customer",
  "o2c.set_credit_hold": "Puts the customer on credit hold",
  "o2c.set_credit_limit": "Changes the customer's credit limit",
  "p2p.submit_bill": "Books the supplier bill",
  "p2p.pay_bills": "Records the supplier payments made at the bank",
  "p2p.record_payment": "Records the supplier payment made at the bank",
  "gst.generate_irn": "Sends the invoice to the government's e-invoice portal, which returns its number",
  "gst.prepare_einvoice": "Prepares the e-invoice",
  "gst.resolve_2b_line": "Matches the bill with the supplier's GSTR-2B entry",
  "gl.lock_period": "Locks the month so no one can post into it",
  "o2c.create_quote": "Drafts the quote",
  "o2c.create_customer": "Adds the customer",
  "o2c.create_item": "Adds the item",
  "p2p.create_bill": "Drafts the supplier bill",
  "p2p.create_purchase_order": "Drafts the purchase order",
  "p2p.create_supplier": "Adds the supplier",
  "p2p.set_supplier_bank": "Changes the supplier's bank details",
  "inv.submit_stock_entry": "Posts the stock entry",
  "hr.create_payroll_run": "Prepares this month's payroll",
  "proj.create_invoice": "Drafts the project invoice",
  "conn.auto_match_bank": "Ticks off bank lines that match the books",
  "gl.post_journal": "Posts the journal",
  "inv.create_stock_entry": "Drafts the stock entry",
  "mfg.create_work_order": "Drafts the work order",
  "conn.match_bank_line": "Ticks off the bank line against the books",
};

function actionText(command: string): string {
  if (ACTIONS[command]) return ACTIONS[command];
  const words = command.split(".").pop()!.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function show(v: unknown, lookups: Lookups): string {
  if (v === undefined || v === null || v === "") return "(empty)";
  if (typeof v === "string") return lookups.refs?.[v]?.label ?? v;
  if (typeof v === "object") {
    const o = v as Record<string, unknown>;
    if ("qty" in o)
      return Object.entries(o)
        .map(([k, x]) => `${k} ${String(x)}`)
        .join(", ");
    return JSON.stringify(v);
  }
  return String(v);
}

function DiffView({ changes, lookups }: { changes: Change[]; lookups: Lookups }) {
  if (!changes.length) return <div className="text-[13px] text-fg-subtle">No changes.</div>;
  return (
    <div className="overflow-hidden rounded-lg border border-line">
      {changes.map((c) => {
        const long = String(c.before ?? "").length > 80 || String(c.after ?? "").length > 80;
        return (
          <div key={c.path} className="border-b border-line px-4 py-3 last:border-0">
            <div className="mb-1.5 font-mono text-[12px] text-fg-subtle">{c.path.replace(/_/g, " ")}</div>
            {long ? (
              <div className="grid gap-2 md:grid-cols-2">
                <pre className="rounded-md bg-danger-soft px-3 py-2 text-[13px] whitespace-pre-wrap text-fg">{show(c.before, lookups)}</pre>
                <pre className="rounded-md bg-ok-soft px-3 py-2 text-[13px] whitespace-pre-wrap text-fg">{show(c.after, lookups)}</pre>
              </div>
            ) : (
              <div className="flex flex-wrap items-center gap-2 text-[13px]">
                <span className="rounded bg-danger-soft px-1.5 py-0.5 text-danger line-through decoration-danger/50">{show(c.before, lookups)}</span>
                <span className="text-fg-subtle">→</span>
                <span className="rounded bg-ok-soft px-1.5 py-0.5 font-medium text-ok">{show(c.after, lookups)}</span>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
