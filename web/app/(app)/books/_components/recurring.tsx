"use client";

import { Plus } from "lucide-react";
import Link from "next/link";
import { Fragment, useState } from "react";
import { NewRecurringSheet } from "@/components/assets";
import { AccountLink, actorName, reportOutcome } from "@/components/books";
import { Note } from "@/components/books-actions";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, EmptyState, ErrorState, LoadingRows, type Tone } from "@/components/ui";
import { ApiError, getRecurringEntries, listRecurring, postDueJournals, updateRecurring } from "@/lib/api";
import { date, money } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { RecurringJournalRow } from "@/lib/types";

const STATUS_TONE: Record<RecurringJournalRow["status"], Tone> = { active: "ok", paused: "warn", ended: "neutral" };
const EVERY = { monthly: "Every month", quarterly: "Every quarter", yearly: "Every year" } as const;

function dayText(d: number): string {
  if (d === 31) return "on the last day";
  const suffix = d % 10 === 1 && d !== 11 ? "st" : d % 10 === 2 && d !== 12 ? "nd" : d % 10 === 3 && d !== 13 ? "rd" : "th";
  return `on the ${d}${suffix}`;
}

export function RecurringTab({ version, onChanged }: { version: number; onChanged: () => void }) {
  const toast = useToast();
  const { can } = useSession();
  const list = useApi(listRecurring, [version]);
  const [adding, setAdding] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const d = list.data;

  const runDue = async () => {
    setBusy("due");
    try {
      const out = await postDueJournals();
      onChanged();
      const r = out.result;
      reportOutcome(toast, out, {
        title: r ? `${r.posted.length} posted, ${r.reversed.length} reversed` : "Due entries posted",
        body: r?.held.length ? `Held back because the books are closed: ${r.held.join(", ")}.` : undefined,
      });
    } catch (e) {
      toast.error("Couldn't post the due entries", e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setBusy(null);
    }
  };

  const act = async (row: RecurringJournalRow, action: "pause" | "resume" | "end") => {
    setBusy(row.id);
    try {
      const out = await updateRecurring({ id: row.id, action });
      onChanged();
      reportOutcome(toast, out, {
        title: action === "pause" ? `${row.name} paused` : action === "resume" ? `${row.name} resumed` : `${row.name} ended`,
        body: action === "resume" && out.result?.next_date ? `Next posting on ${date(out.result.next_date)}. Missed dates are skipped.` : undefined,
      });
    } catch (e) {
      toast.error("Couldn't change it", e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setBusy(null);
    }
  };

  const canEdit = can("gl.update_recurring_journal");

  return (
    <div className="space-y-6 px-5 py-6 md:px-8">
      {list.error ? (
        <Card>
          <ErrorState error={list.error} onRetry={list.reload} />
        </Card>
      ) : !d ? (
        <Card>
          <LoadingRows rows={5} />
        </Card>
      ) : (
        <>
          {d.due || d.due_reversals.length ? (
            <Note>
              {d.due ? `${d.due} recurring ${d.due === 1 ? "entry is" : "entries are"} due` : ""}
              {d.due && d.due_reversals.length ? " and " : ""}
              {d.due_reversals.length ? `${d.due_reversals.length} ${d.due_reversals.length === 1 ? "accrual is" : "accruals are"} due to reverse` : ""}. The daily run posts them, or post them now.
            </Note>
          ) : null}
          <Card
            title="Recurring journals"
            actions={
              <div className="flex items-center gap-2">
                <Button onClick={runDue} loading={busy === "due"} disabled={!can("gl.post_due_journals") || (!d.due && !d.due_reversals.length)}>
                  Post due entries
                </Button>
                <Button variant="primary" onClick={() => setAdding(true)} disabled={!can("gl.create_recurring_journal")} title={can("gl.create_recurring_journal") ? undefined : "Your role can't set these up"}>
                  <Plus className="size-3.5" /> New recurring journal
                </Button>
              </div>
            }
          >
            {!d.rows.length ? (
              <EmptyState title="No recurring journals" hint="Rent, retainers and monthly accruals post themselves once set up here." />
            ) : (
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Name</th>
                      <th>Schedule</th>
                      <th className="num">Amount</th>
                      <th>Next</th>
                      <th className="num">Posted</th>
                      <th>Status</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {d.rows.map((r) => (
                      <Fragment key={r.id}>
                        <tr className="cursor-pointer hover:bg-bg-hover" onClick={() => setOpen(open === r.id ? null : r.id)}>
                          <td>
                            <div className="font-medium">{r.name}</div>
                            <div className="max-w-[320px] truncate text-[12px] text-fg-subtle">{r.memo}</div>
                          </td>
                          <td className="whitespace-nowrap text-fg-muted">
                            {EVERY[r.frequency]} {dayText(r.day)}
                            {r.auto_reverse ? <div className="text-[12px] text-fg-subtle">accrual, reverses on the 1st</div> : null}
                          </td>
                          <td className="num">{money(r.total)}</td>
                          <td className="whitespace-nowrap">
                            {r.next_date ? date(r.next_date) : "—"}
                            {r.due ? (
                              <Badge tone="warn" className="ml-2">
                                due
                              </Badge>
                            ) : null}
                          </td>
                          <td className="num text-fg-muted">{r.posted_count}</td>
                          <td>
                            <Badge tone={STATUS_TONE[r.status]}>{r.status}</Badge>
                          </td>
                          <td className="whitespace-nowrap text-right" onClick={(e) => e.stopPropagation()}>
                            {canEdit && r.status === "active" ? (
                              <Button size="sm" variant="ghost" loading={busy === r.id} onClick={() => act(r, "pause")}>
                                Pause
                              </Button>
                            ) : null}
                            {canEdit && r.status === "paused" ? (
                              <Button size="sm" variant="ghost" loading={busy === r.id} onClick={() => act(r, "resume")}>
                                Resume
                              </Button>
                            ) : null}
                            {canEdit && r.status !== "ended" ? (
                              <Button size="sm" variant="ghost" disabled={busy === r.id} onClick={() => act(r, "end")}>
                                End
                              </Button>
                            ) : null}
                          </td>
                        </tr>
                        {open === r.id ? (
                          <tr>
                            <td colSpan={7} className="bg-bg-subtle">
                              <RecurringDetail row={r} />
                            </td>
                          </tr>
                        ) : null}
                      </Fragment>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </>
      )}
      <NewRecurringSheet open={adding} onClose={() => setAdding(false)} onDone={onChanged} />
    </div>
  );
}

function RecurringDetail({ row }: { row: RecurringJournalRow }) {
  const entries = useApi(() => getRecurringEntries(row.id), [row.id, row.posted_count]);
  return (
    <div className="grid gap-6 py-2 lg:grid-cols-2">
      <div>
        <div className="mb-1 text-[12px] font-medium text-fg-muted">Each posting</div>
        <table className="table">
          <tbody>
            {row.lines.map((l, i) => (
              <tr key={i}>
                <td>
                  <AccountLink code={l.account} name={l.name} className={Number(l.credit) > 0 ? "ml-6" : undefined} />
                  {l.note ? <div className="text-[12px] text-fg-subtle">{l.note}</div> : null}
                </td>
                <td className="num">{Number(l.debit) > 0 ? money(l.debit) : ""}</td>
                <td className="num">{Number(l.credit) > 0 ? money(l.credit) : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="mt-2 text-[12px] text-fg-subtle">
          From {date(row.start_date)}
          {row.end_date ? ` to ${date(row.end_date)}` : ", no end date"}. Set up by {actorName(row.created_by)}.
        </div>
      </div>
      <div>
        <div className="mb-1 text-[12px] font-medium text-fg-muted">Posted so far</div>
        {entries.loading ? (
          <LoadingRows rows={3} />
        ) : !entries.data?.length ? (
          <div className="py-4 text-[13px] text-fg-muted">Nothing posted yet.</div>
        ) : (
          <table className="table">
            <tbody>
              {entries.data.slice(0, 12).map((j) => (
                <tr key={j.id}>
                  <td className="whitespace-nowrap">{date(j.date)}</td>
                  <td>
                    <Link href={`/books/journals/${j.id}`} className="font-mono text-[12px] hover:underline">
                      {j.number}
                    </Link>
                    {j.reversed_by ? (
                      <Badge tone="neutral" className="ml-2">
                        reversed
                      </Badge>
                    ) : j.auto_reverse_on ? (
                      <span className="ml-2 text-[12px] text-fg-subtle">reverses {date(j.auto_reverse_on)}</span>
                    ) : null}
                  </td>
                  <td className="num">{money(j.total)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
