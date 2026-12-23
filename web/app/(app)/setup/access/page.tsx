"use client";

import { Bot, ChevronDown, ChevronRight, ShieldAlert, ShieldCheck, UserPlus } from "lucide-react";
import { Fragment, useState } from "react";
import { AcceptRiskSheet, AddMemberSheet, RemoveMemberSheet, RevokeAcceptanceSheet, RolesSheet, SignOutMemberSheet } from "@/components/access-actions";
import { actorName } from "@/components/books";
import { SetupTabs } from "@/components/config";
import { Badge, Button, Card, EmptyState, ErrorState, LoadingRows, PageHeader, Skeleton, Stat } from "@/components/ui";
import { getAccessReview } from "@/lib/api";
import { agoText, date } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { AccessAgent, AccessPerson, AccessReview, SodClash } from "@/lib/types";

type Subject = AccessPerson | AccessAgent;

export default function AccessPage() {
  const { can, me } = useSession();
  const allowed = can("read:settings.access");
  const review = useApi(allowed ? getAccessReview : null, [allowed]);
  const d = review.data;
  const [sheet, setSheet] = useState<"add" | "roles" | "remove" | "signout" | "accept" | "revoke" | null>(null);
  const [who, setWho] = useState<Subject | null>(null);
  const [clash, setClash] = useState<SodClash | null>(null);
  const [open, setOpen] = useState<string | null>(null);

  const canManage = can("access.set_roles");
  const canAccept = can("access.accept_risk");
  const meId = me?.user?.id;

  const act = (kind: typeof sheet, s: Subject | null, c: SodClash | null = null) => {
    setWho(s);
    setClash(c);
    setSheet(kind);
  };

  return (
    <div>
      <PageHeader
        title="Settings"
        actions={
          canManage && d ? (
            <Button onClick={() => act("add", null)}>
              <UserPlus className="size-3.5" /> Give access
            </Button>
          ) : null
        }
      >
        <SetupTabs className="mt-4 -mb-1" />
      </PageHeader>
      {!allowed ? (
        <EmptyState title="You can't see access" hint="An admin or a finance head can." />
      ) : review.error && !d ? (
        <div className="px-5 py-6 md:px-8">
          <ErrorState error={review.error} onRetry={review.reload} />
        </div>
      ) : !d ? (
        <div className="space-y-6 px-5 py-6 md:px-8">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-[108px] rounded-xl" />
            ))}
          </div>
          <LoadingRows rows={6} />
        </div>
      ) : (
        <div className="space-y-6 px-5 py-6 md:px-8">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="People" value={String(d.summary.people)} hint={`${d.agents.length} agents beside them`} />
            <Stat
              label="Admins"
              value={String(d.summary.admins)}
              tone={d.summary.admins > d.summary.max_admins ? "warn" : undefined}
              hint={`Keep to ${d.summary.max_admins} at most`}
            />
            <Stat label="Open clashes" value={String(d.summary.open_conflicts)} tone={d.summary.open_conflicts ? "warn" : "ok"} hint="Duties one person shouldn't hold" />
            <Stat
              label="Accepted"
              value={String(d.summary.accepted)}
              tone={d.summary.overdue_reviews ? "danger" : undefined}
              hint={d.summary.overdue_reviews ? `${d.summary.overdue_reviews} past their review` : `Reviewed every ${d.summary.review_every_days} days`}
            />
          </div>

          <Card title="People">
            <div className="overflow-x-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th className="w-6" />
                    <th>Person</th>
                    <th>Roles</th>
                    <th>Can act in</th>
                    <th>Clashes</th>
                    <th>Last action</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {d.people.map((p) => (
                    <Fragment key={p.id}>
                      <tr className="cursor-pointer" onClick={() => setOpen(open === p.subject ? null : p.subject)}>
                        <td className="text-fg-subtle">{p.conflicts.length ? open === p.subject ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" /> : null}</td>
                        <td>
                          <span className="font-medium">{p.name}</span>
                          {p.id === meId ? <Badge className="ml-1.5">you</Badge> : null}
                          <div className="text-[12px] text-fg-subtle">{p.email}</div>
                        </td>
                        <td>
                          <span className="inline-flex flex-wrap gap-1">
                            {p.roles.map((r) => (
                              <Badge key={r} tone={r === "admin" ? "accent" : "neutral"}>
                                {r.replace(/_/g, " ")}
                              </Badge>
                            ))}
                          </span>
                        </td>
                        <td className="max-w-[240px] text-[12px] text-fg-muted">{p.scope.join(", ") || "Reads only"}</td>
                        <td>
                          <ClashCount subject={p} />
                        </td>
                        <td className="whitespace-nowrap text-[12px] text-fg-muted">{p.last_seen ? agoText(p.last_seen) : "—"}</td>
                        <td className="whitespace-nowrap text-right" onClick={(e) => e.stopPropagation()}>
                          {canManage && p.id !== meId ? (
                            <>
                              <Button size="sm" variant="ghost" onClick={() => act("roles", p)}>
                                Roles
                              </Button>
                              <Button size="sm" variant="ghost" onClick={() => act("signout", p)}>
                                Sign out
                              </Button>
                              <Button size="sm" variant="ghost" onClick={() => act("remove", p)}>
                                Remove
                              </Button>
                            </>
                          ) : null}
                        </td>
                      </tr>
                      {open === p.subject && p.conflicts.length ? (
                        <tr>
                          <td />
                          <td colSpan={6} className="bg-bg-subtle">
                            <ClashList subject={p} canAccept={canAccept && p.id !== meId} onAccept={(c) => act("accept", p, c)} onRevoke={(c) => act("revoke", p, c)} />
                          </td>
                        </tr>
                      ) : null}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>

          <Card title="Agents">
            <div className="divide-y divide-line">
              {d.agents.map((a) => (
                <div key={a.subject} className="px-4 py-3">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <span className="inline-flex items-baseline gap-2">
                      <Bot className="size-3.5 self-center text-fg-subtle" />
                      <span className="font-medium">{a.name.replace(/_/g, " ")}</span>
                      <span className="text-[12px] text-fg-subtle">{a.scope.join(", ") || "reads only"}</span>
                    </span>
                    <ClashCount subject={a} />
                  </div>
                  {a.conflicts.length ? (
                    <div className="mt-2">
                      <ClashList subject={a} canAccept={canAccept} onAccept={(c) => act("accept", a, c)} onRevoke={(c) => act("revoke", a, c)} />
                    </div>
                  ) : null}
                </div>
              ))}
            </div>
            <div className="border-t border-line px-4 py-2.5 text-[12px] text-fg-subtle">Agents never approve their own proposals; what they may do alone is set on the Trust page.</div>
          </Card>

          <div className="grid gap-6 xl:grid-cols-2">
            <RulesCard d={d} />
            <RolesCard d={d} />
          </div>
        </div>
      )}

      {d ? (
        <>
          <AddMemberSheet open={sheet === "add"} onClose={() => setSheet(null)} review={d} onDone={review.reload} />
          <RolesSheet open={sheet === "roles"} onClose={() => setSheet(null)} review={d} person={who && "id" in who ? who : null} onDone={review.reload} />
          <RemoveMemberSheet open={sheet === "remove"} onClose={() => setSheet(null)} person={who && "id" in who ? who : null} onDone={review.reload} />
          <SignOutMemberSheet open={sheet === "signout"} onClose={() => setSheet(null)} person={who && "id" in who ? who : null} onDone={review.reload} />
          <AcceptRiskSheet open={sheet === "accept"} onClose={() => setSheet(null)} subject={who} clash={clash} reviewDays={d.summary.review_every_days} onDone={review.reload} />
          <RevokeAcceptanceSheet open={sheet === "revoke"} onClose={() => setSheet(null)} clash={clash} name={who?.name ?? ""} onDone={review.reload} />
        </>
      ) : null}
    </div>
  );
}

function ClashCount({ subject: s }: { subject: Subject }) {
  if (!s.conflicts.length) {
    return (
      <span className="inline-flex items-center gap-1 text-[12px] text-ok">
        <ShieldCheck className="size-3.5" /> None
      </span>
    );
  }
  const accepted = s.conflicts.length - s.open_conflicts;
  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      {s.open_conflicts ? (
        <Badge tone="warn">
          <ShieldAlert className="mr-1 inline size-3" />
          {s.open_conflicts} open
        </Badge>
      ) : null}
      {accepted ? <Badge tone="neutral">{accepted} accepted</Badge> : null}
    </span>
  );
}

function ClashList({ subject: s, canAccept, onAccept, onRevoke }: { subject: Subject; canAccept: boolean; onAccept: (c: SodClash) => void; onRevoke: (c: SodClash) => void }) {
  return (
    <ul className="space-y-2 py-1">
      {s.conflicts.map((c) => (
        <li key={c.rule_id} className="rounded-md border border-line bg-bg-elevated px-3 py-2 text-[13px]">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <span className="inline-flex items-baseline gap-2">
              <span className="font-medium">{c.name}</span>
              <Badge tone={c.risk === "high" ? "danger" : "warn"}>{c.risk} risk</Badge>
              {c.accepted ? <Badge tone={c.accepted.overdue ? "danger" : "ok"}>{c.accepted.overdue ? "Review overdue" : `Accepted to ${date(c.accepted.review_by)}`}</Badge> : null}
            </span>
            {canAccept ? (
              c.accepted ? (
                <Button size="sm" variant="ghost" onClick={() => onRevoke(c)}>
                  Withdraw
                </Button>
              ) : (
                <Button size="sm" variant="secondary" onClick={() => onAccept(c)}>
                  Accept with a control
                </Button>
              )
            ) : null}
          </div>
          <div className="mt-1 text-[12px] text-fg-muted">{c.why}</div>
          <div className="mt-1 text-[12px] text-fg-subtle">
            {c.left_label} and {c.right_label.toLowerCase()}
          </div>
          {c.accepted ? (
            <div className="mt-1.5 border-t border-line pt-1.5 text-[12px] text-fg-muted">
              Control: {c.accepted.mitigation} <span className="text-fg-subtle">({actorName(c.accepted.accepted_by)})</span>
            </div>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

function RulesCard({ d }: { d: AccessReview }) {
  return (
    <Card title="Duties to keep apart">
      <ul className="divide-y divide-line">
        {d.rules.map((r) => (
          <li key={r.id} className="px-4 py-2.5 text-[13px]">
            <div className="flex items-baseline justify-between gap-2">
              <span className="font-medium">{r.name}</span>
              <span className="text-[12px] text-fg-subtle">
                {r.holders ? `${r.holders} hold both` : "nobody holds both"}
              </span>
            </div>
            <div className="text-[12px] text-fg-muted">
              {r.left_label} · {r.right_label}
            </div>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function RolesCard({ d }: { d: AccessReview }) {
  return (
    <Card title="Roles">
      <ul className="divide-y divide-line">
        {d.roles.map((r) => (
          <li key={r.key} className="px-4 py-2.5 text-[13px]">
            <div className="flex items-baseline justify-between gap-2">
              <span className="font-medium">{r.key.replace(/_/g, " ")}</span>
              <span className="text-[12px] text-fg-subtle">
                {r.members} {r.members === 1 ? "person" : "people"}
              </span>
            </div>
            <div className="text-[12px] text-fg-muted">{r.description}</div>
            {r.conflicts.length ? <div className="text-[12px] text-warn">Clashes on its own: {r.conflicts.join(", ")}</div> : null}
          </li>
        ))}
      </ul>
    </Card>
  );
}
