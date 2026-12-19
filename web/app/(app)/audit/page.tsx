"use client";

import clsx from "clsx";
import { ShieldCheck, ShieldX } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { actorIcon, describe, docHref, midSentence } from "@/components/activity";
import { KeyControlsCard } from "@/components/key-controls";
import { Button, Card, EmptyState, ErrorState, LoadingRows, PageHeader, Tabs } from "@/components/ui";
import { ApiError, listAudit, verifyAudit } from "@/lib/api";
import { date, humanize } from "@/lib/format";
import type { AuditEvent, AuditVerify } from "@/lib/types";

type ActorFilter = "all" | "user" | "agent";
const PAGE = 50;

export default function AuditPage() {
  const [actor, setActor] = useState<ActorFilter>("all");
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [loading, setLoading] = useState(true);
  const [more, setMore] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [verify, setVerify] = useState<AuditVerify | null>(null);
  const [verifying, setVerifying] = useState(false);
  const [verifyError, setVerifyError] = useState<string | null>(null);

  const load = async (before?: number) => {
    setLoading(true);
    setError(null);
    try {
      const page = await listAudit({ limit: PAGE, before, actor_type: actor === "all" ? undefined : actor });
      setEvents((cur) => (before ? [...cur, ...page] : page));
      setMore(page.length === PAGE);
    } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError(0, { error: "client", message: String(e) }));
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    setEvents([]);
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [actor]);

  const runVerify = async () => {
    setVerifying(true);
    setVerifyError(null);
    try {
      setVerify(await verifyAudit());
    } catch (e) {
      setVerifyError(e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setVerifying(false);
    }
  };

  const byDay = useMemo(() => {
    const groups: { day: string; events: AuditEvent[] }[] = [];
    for (const e of events) {
      const day = e.at.slice(0, 10);
      const g = groups[groups.length - 1];
      if (g && g.day === day) g.events.push(e);
      else groups.push({ day, events: [e] });
    }
    return groups;
  }, [events]);

  return (
    <div>
      <PageHeader
        title="Audit trail"
        subtitle="Every command, by a person or an agent, in a hash-chained log."
        actions={
          <Button onClick={runVerify} loading={verifying}>
            <ShieldCheck className="size-3.5" /> Verify chain
          </Button>
        }
      >
        <Tabs<ActorFilter>
          className="mt-4 -mb-1"
          value={actor}
          onChange={setActor}
          tabs={[
            { value: "all", label: "Everyone" },
            { value: "user", label: "People" },
            { value: "agent", label: "Agents" },
          ]}
        />
      </PageHeader>

      <div className="space-y-6 px-5 py-6 md:px-8">
        <KeyControlsCard />
        {verify ? (
          <div
            className={clsx(
              "flex items-start gap-3 rounded-lg border px-4 py-3 anim-fade",
              verify.ok ? "border-ok/30 bg-ok-soft" : "border-danger/40 bg-danger-soft",
            )}
          >
            {verify.ok ? <ShieldCheck className="mt-0.5 size-5 text-ok" /> : <ShieldX className="mt-0.5 size-5 text-danger" />}
            <div className="min-w-0 text-[13px]">
              <div className={clsx("font-medium", verify.ok ? "text-ok" : "text-danger")}>
                {verify.ok ? "Chain intact" : `Chain broken${verify.broken_at !== undefined ? ` at event #${String(verify.broken_at)}` : ""}`}
              </div>
              <div className="mt-0.5 text-fg-muted">
                {verify.ok
                  ? `All ${verify.events} events hash-link correctly. Nothing has been edited or removed.`
                  : `Checked ${verify.events} events. An event was changed or removed after it was written.`}
              </div>
              {verify.head ? <div className="mt-1 truncate font-mono text-[12px] text-fg-subtle">head {verify.head}</div> : null}
            </div>
          </div>
        ) : verifyError ? (
          <div className="rounded-lg border border-danger/30 bg-danger-soft px-4 py-3 text-[13px] text-danger">{verifyError}</div>
        ) : null}

        {error && !events.length ? (
          <Card>
            <ErrorState error={error} onRetry={() => load()} />
          </Card>
        ) : loading && !events.length ? (
          <Card>
            <LoadingRows rows={10} />
          </Card>
        ) : !events.length ? (
          <Card>
            <EmptyState title="No events yet" />
          </Card>
        ) : (
          <div className="space-y-6">
            {byDay.map((g) => (
              <section key={g.day}>
                <h3 className="mb-2 text-[12px] font-medium text-fg-muted">{date(g.day)}</h3>
                <Card>
                  <ol className="divide-y divide-line">
                    {g.events.map((e) => (
                      <EventRow key={e.seq} e={e} />
                    ))}
                  </ol>
                </Card>
              </section>
            ))}
            {more ? (
              <div className="flex justify-center">
                <Button loading={loading} onClick={() => load(events[events.length - 1]?.seq)}>
                  Load older events
                </Button>
              </div>
            ) : (
              <div className="text-center text-[12px] text-fg-subtle">Start of the trail.</div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

const timeFmt = new Intl.DateTimeFormat("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit" });

function EventRow({ e }: { e: AuditEvent }) {
  const Icon = actorIcon(e.actor_type);
  const href = docHref(e.doc_type, e.doc_id);
  return (
    <li className="flex items-center gap-3 px-4 py-2.5">
      <span className={clsx("flex size-6 shrink-0 items-center justify-center rounded-full border border-line", e.actor_type === "agent" && "text-accent")}>
        <Icon className="size-3.5" />
      </span>
      <div className="min-w-0 flex-1">
        <div className="truncate text-[13px]">
          <span className="font-medium">{e.actor_label}</span> <span className="text-fg-muted">{midSentence(describe(e))}</span>
        </div>
        <div className="mt-0.5 flex flex-wrap items-center gap-x-2 text-[12px] text-fg-subtle">
          <code className="font-mono">{e.command}</code>
          {e.doc_type ? (
            href ? (
              <Link href={href} className="hover:text-fg hover:underline">
                {humanize(e.doc_type)}
              </Link>
            ) : (
              <span>{humanize(e.doc_type)}</span>
            )
          ) : null}
          {e.on_behalf_of ? <span>for {e.on_behalf_of}</span> : null}
        </div>
      </div>
      <div className="shrink-0 text-right">
        <div className="text-[12px] text-fg-muted tabular-nums">{timeFmt.format(new Date(e.at))}</div>
        <div className="font-mono text-[11px] text-fg-subtle" title={e.hash}>
          #{e.seq} · {e.hash.slice(0, 8)}
        </div>
      </div>
    </li>
  );
}
