"use client";

import { Undo2 } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { ActivityTimeline } from "@/components/activity";
import { AccountLink, actorName, AgreeBadge, Amt, canReverseHere, sourceHref, sourceLabel, SourceBadge } from "@/components/books";
import { ReverseJournalSheet } from "@/components/books-actions";
import { Badge, Button, Card, ErrorState, KV, LoadingRows, PageHeader, Section } from "@/components/ui";
import { getJournal, listJournals } from "@/lib/api";
import { date, money, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { JournalDetail } from "@/lib/types";

export default function JournalPage() {
  const { id } = useParams<{ id: string }>();
  const { can } = useSession();
  const journal = useApi(() => getJournal(id), [id]);
  const [reversing, setReversing] = useState(false);
  const j = journal.data;

  if (journal.loading && !j) return <LoadingRows rows={12} />;
  if (journal.error || !j) return <ErrorState error={journal.error} onRetry={journal.reload} />;

  const reversible = canReverseHere(j.source_type) && !j.is_reversal && !j.reversed_by;
  const dr = j.lines.reduce((s, l) => s + toNumber(l.debit), 0);
  const cr = j.lines.reduce((s, l) => s + toNumber(l.credit), 0);
  const docHref = sourceHref(j.source_type, j.source_id);

  return (
    <div>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            {j.number}
            <SourceBadge source={j.source_type} />
            {j.is_reversal ? <Badge>reversal</Badge> : null}
            {j.reversed_by ? <Badge tone="warn">reversed</Badge> : null}
          </span>
        }
        subtitle={j.memo}
        actions={
          reversible && can("gl.reverse_journal") ? (
            <Button variant="danger" onClick={() => setReversing(true)}>
              <Undo2 className="size-3.5" /> Reverse
            </Button>
          ) : null
        }
        back={{ href: "/books?tab=journals", label: "All journals" }}
      />

      <div className="grid gap-6 px-5 py-6 md:px-8 xl:grid-cols-[1fr_320px]">
        <div className="min-w-0 space-y-6">
          <Card>
            <div className="p-4">
              <KV
                rows={[
                  ["Date", date(j.date)],
                  [
                    "Source",
                    docHref ? (
                      <Link key="src" href={docHref} className="hover:underline">
                        {sourceLabel(j.source_type)}
                      </Link>
                    ) : (
                      sourceLabel(j.source_type)
                    ),
                  ],
                  ["Posted by", actorName(j.created_by)],
                  ["Amount", <span key="amt" className="num">{money(j.total)}</span>],
                  ...(j.auto_reverse_on && !j.reversed_by ? ([["Reverses on", <span key="aro">{date(j.auto_reverse_on)}, by itself</span>]] as [string, React.ReactNode][]) : []),
                  ...(j.reverses || j.reversed_by ? ([["Reversal", <ReversalLinks key="rev" journal={j} />]] as [string, React.ReactNode][]) : []),
                ]}
              />
              {!reversible && !j.is_reversal && !j.reversed_by && j.source_type && !canReverseHere(j.source_type) ? (
                <p className="mt-4 text-[12px] text-fg-subtle">This entry comes from a {sourceLabel(j.source_type).toLowerCase()}. To undo it, cancel the document itself.</p>
              ) : null}
            </div>
          </Card>

          <Card title={`Lines (${j.lines.length})`} actions={<AgreeBadge difference={dr - cr} />}>
            <div className="overflow-x-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th className="w-8">#</th>
                    <th>Account</th>
                    <th>Party</th>
                    <th className="num">Debit</th>
                    <th className="num">Credit</th>
                  </tr>
                </thead>
                <tbody>
                  {j.lines.map((l) => (
                    <tr key={l.line_no}>
                      <td className="text-fg-subtle tabular-nums">{l.line_no}</td>
                      <td>
                        <AccountLink code={l.account} name={l.name} className={toNumber(l.credit) > 0 ? "ml-6" : undefined} />
                        {l.note ? <div className={toNumber(l.credit) > 0 ? "ml-6 text-[12px] text-fg-subtle" : "text-[12px] text-fg-subtle"}>{l.note}</div> : null}
                        {l.cost_centre ? (
                          <div className={toNumber(l.credit) > 0 ? "ml-6 font-mono text-[11px] text-fg-subtle" : "font-mono text-[11px] text-fg-subtle"}>Cost centre {l.cost_centre}</div>
                        ) : null}
                      </td>
                      <td className="text-fg-muted">
                        {l.party_type === "customer" && l.party_id ? (
                          <Link href={`/sales/customers/${l.party_id}`} className="hover:underline">
                            Customer
                          </Link>
                        ) : l.party_type ? (
                          l.party_type
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="num">
                        <Amt value={l.debit} />
                      </td>
                      <td className="num">
                        <Amt value={l.credit} />
                      </td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr>
                    <td colSpan={3} className="border-t border-line-strong px-3 py-2.5 font-medium">
                      Total
                    </td>
                    <td className="num border-t border-line-strong px-3 py-2.5 font-medium">{money(dr)}</td>
                    <td className="num border-t border-line-strong px-3 py-2.5 font-medium">{money(cr)}</td>
                  </tr>
                </tfoot>
              </table>
            </div>
          </Card>
        </div>

        <aside className="min-w-0">
          <Section title="Activity" className="mt-0">
            <ActivityTimeline events={[...(j.activity ?? [])].sort((a, b) => b.seq - a.seq)} />
          </Section>
        </aside>
      </div>

      <ReverseJournalSheet open={reversing} onClose={() => setReversing(false)} entry={j} onDone={journal.reload} />
    </div>
  );
}

/** The entry this one reverses, or the one that reversed it, as links when they can be found. */
function ReversalLinks({ journal: j }: { journal: JournalDetail }) {
  const wanted = j.reverses ?? j.reversed_by;
  const found = useApi(
    wanted
      ? () =>
          listJournals(
            j.reverses
              ? { end: j.date, source: j.source_type ?? undefined, limit: 1000 }
              : { start: j.date, source: j.source_type ?? undefined, limit: 1000 },
          )
      : null,
    [j.id, wanted],
  );
  const hit = found.data?.find((x) => x.number === wanted);
  const label = hit ? (
    <Link href={`/books/journals/${hit.id}`} className="font-medium hover:underline">
      {wanted}
    </Link>
  ) : (
    <span className="font-medium">{wanted}</span>
  );
  return j.reverses ? <span>Reverses {label}</span> : <span>Reversed by {label}</span>;
}
