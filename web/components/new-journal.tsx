"use client";

import clsx from "clsx";
import { Plus, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { ApiError, listGlAccounts, postJournal } from "@/lib/api";
import { addDays, date, isoDay, money } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { AccountSelect, CostCentreSelect, postable, reportOutcome, takesCentre, useCostCentres } from "./books";
import { useToast } from "./toast";
import { Button, Field, InlineError, Sheet, Spinner } from "./ui";

interface Line {
  account: string;
  debit: string;
  credit: string;
  note: string;
  centre: string;
}

const emptyLine = (): Line => ({ account: "", debit: "", credit: "", note: "", centre: "" });

/** Rupees typed by a person, as whole paise. NaN when it isn't an amount. */
function paise(v: string): number {
  if (!v.trim()) return 0;
  if (!/^\d+(\.\d{0,2})?$/.test(v.trim())) return NaN;
  return Math.round(Number(v) * 100);
}

/** Digits and one decimal point, at most two places. */
function cleanAmount(v: string): string {
  const s = v.replace(/[^0-9.]/g, "");
  const [whole, ...rest] = s.split(".");
  return rest.length ? `${whole}.${rest.join("").slice(0, 2)}` : whole;
}

export function NewJournalSheet({ open, onClose, onPosted }: { open: boolean; onClose: () => void; onPosted?: () => void }) {
  const toast = useToast();
  const accounts = useApi(open ? () => listGlAccounts() : null, [open]);
  const [day, setDay] = useState("");
  const [memo, setMemo] = useState("");
  const [reference, setReference] = useState("");
  const [reverseOn, setReverseOn] = useState("");
  const [lines, setLines] = useState<Line[]>([emptyLine(), emptyLine()]);
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setDay("");
    setMemo("");
    setReference("");
    setReverseOn("");
    setLines([emptyLine(), emptyLine()]);
    setErrors({});
    setFormError(null);
  }, [open]);

  const choices = useMemo(() => postable(accounts.data), [accounts.data]);
  const byCode = useMemo(() => new Map((accounts.data ?? []).map((a) => [a.code, a])), [accounts.data]);
  const centres = useCostCentres(open);
  const centreFor = (l: Line) => (takesCentre(byCode.get(l.account)?.type) ? l.centre || null : null);

  const check = useMemo(() => {
    let dr = 0;
    let cr = 0;
    let used = 0;
    let lineProblem = false;
    for (const l of lines) {
      const d = paise(l.debit);
      const c = paise(l.credit);
      const blank = !l.account && !d && !c;
      if (blank) continue;
      used += 1;
      if (!l.account || Number.isNaN(d) || Number.isNaN(c) || (d > 0) === (c > 0)) lineProblem = true;
      if (Number.isFinite(d)) dr += d;
      if (Number.isFinite(c)) cr += c;
    }
    const balanced = dr === cr && dr > 0;
    const ready = balanced && used >= 2 && !lineProblem && memo.trim().length >= 3;
    return { dr, cr, used, balanced, ready, lineProblem };
  }, [lines, memo]);

  const touchesGst = lines.some((l) => /gst/i.test(byCode.get(l.account)?.system_role ?? ""));

  const setLine = (i: number, patch: Partial<Line>) => setLines((ls) => ls.map((l, j) => (j === i ? { ...l, ...patch } : l)));

  const why = !check.dr && !check.cr
    ? "Enter the amounts"
    : !check.balanced
      ? `Debits and credits differ by ${money(Math.abs(check.dr - check.cr) / 100)}`
      : check.used < 2
        ? "A journal needs at least two lines"
        : check.lineProblem
          ? "Each line needs an account and either a debit or a credit"
          : memo.trim().length < 3
            ? "Add a memo of at least 3 characters"
            : null;

  const submit = async () => {
    if (!check.ready) return;
    setBusy(true);
    setFormError(null);
    setErrors({});
    const used = lines.map((l, i) => ({ l, i })).filter(({ l }) => l.account || paise(l.debit) || paise(l.credit));
    try {
      const out = await postJournal({
        date: day || null,
        memo: memo.trim(),
        reference: reference.trim(),
        reverse_on: reverseOn || null,
        lines: used.map(({ l }) => ({ account: l.account, debit: l.debit || "0", credit: l.credit || "0", note: l.note.trim(), cost_centre: centreFor(l) })),
      });
      onPosted?.();
      reportOutcome(toast, out, {
        title: out.result?.number ? `Journal ${out.result.number} posted` : "Journal posted",
        body: reverseOn ? `${money(check.dr / 100)} on each side. Reverses by itself on ${date(reverseOn)}.` : `${money(check.dr / 100)} on each side.`,
        href: out.result?.id ? `/books/journals/${out.result.id}` : undefined,
        hrefLabel: "Open the journal",
      });
      onClose();
    } catch (e) {
      if (e instanceof ApiError) {
        const mapped: Record<string, string> = {};
        for (const [k, v] of Object.entries(e.fieldErrors)) {
          const m = /^lines\.(\d+)\.(.+)$/.exec(k);
          mapped[m ? `lines.${used[Number(m[1])]?.i ?? m[1]}.${m[2]}` : k] = v;
        }
        setErrors(mapped);
        setFormError(e.friendly);
      } else setFormError(String(e));
    } finally {
      setBusy(false);
    }
  };

  const lineError = (i: number) => errors[`lines.${i}`] ?? errors[`lines.${i}.account`] ?? errors[`lines.${i}.debit`] ?? errors[`lines.${i}.credit`];

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="New journal"
      width="max-w-2xl"
      footer={
        <>
          <span className="mr-auto text-[12px] text-fg-subtle">{why}</span>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={busy} onClick={submit} disabled={!check.ready || accounts.loading || !!accounts.error}>
            Post journal
          </Button>
        </>
      }
    >
      {accounts.loading ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : accounts.error ? (
        <InlineError>{accounts.error.friendly}</InlineError>
      ) : (
        <div className="space-y-5">
          <div className="grid gap-4 sm:grid-cols-[160px_1fr_160px]">
            <Field label="Date" hint="Today if left empty" error={errors.date}>
              <input className="input" type="date" max={isoDay()} value={day} onChange={(e) => setDay(e.target.value)} aria-invalid={!!errors.date} />
            </Field>
            <Field label="Reference" hint="Bill or voucher number, if any" error={errors.reference}>
              <input className="input" maxLength={80} value={reference} onChange={(e) => setReference(e.target.value)} />
            </Field>
            <Field label="Reverse on" hint="For an accrual. Leave empty otherwise" error={errors.reverse_on}>
              <input
                className="input"
                type="date"
                min={addDays(day || isoDay(), 1)}
                value={reverseOn}
                onChange={(e) => setReverseOn(e.target.value)}
                aria-invalid={!!errors.reverse_on}
              />
            </Field>
          </div>
          <Field label="Memo" required error={errors.memo}>
            <input
              className="input"
              maxLength={500}
              placeholder="Office rent for December, paid to Mansi"
              value={memo}
              onChange={(e) => setMemo(e.target.value)}
              aria-invalid={!!errors.memo}
            />
          </Field>

          <div>
            <div className="mb-1.5 flex items-center justify-between">
              <span className="text-[13px] font-medium text-fg-muted">
                Lines<span className="text-accent"> *</span>
              </span>
              {errors.lines ? <span className="text-[12px] text-danger">{errors.lines}</span> : null}
            </div>
            <div className="overflow-x-auto rounded-md border border-line">
              <table className="table">
                <thead>
                  <tr>
                    <th>Account</th>
                    <th className="num w-32">Debit</th>
                    <th className="num w-32">Credit</th>
                    <th className="w-8" />
                  </tr>
                </thead>
                <tbody>
                  {lines.map((l, i) => {
                    const err = lineError(i);
                    return (
                      <tr key={i}>
                        <td className="min-w-[220px] py-1.5">
                          <AccountSelect
                            accounts={choices}
                            value={l.account}
                            onChange={(code) => setLine(i, { account: code })}
                            className="h-7 text-[13px]"
                            invalid={!!err}
                            label={`Account for line ${i + 1}`}
                          />
                          <input
                            className="input mt-1 h-6 text-[12px]"
                            maxLength={200}
                            placeholder="Line note"
                            aria-label={`Note for line ${i + 1}`}
                            value={l.note}
                            onChange={(e) => setLine(i, { note: e.target.value })}
                          />
                          {centres.length && takesCentre(byCode.get(l.account)?.type) ? (
                            <CostCentreSelect centres={centres} value={l.centre} onChange={(c) => setLine(i, { centre: c })} className="mt-1 h-6 text-[12px]" label={`Cost centre for line ${i + 1}`} />
                          ) : null}
                          {err ? <div className="mt-0.5 text-[11px] text-danger">{err}</div> : null}
                        </td>
                        <td className="py-1.5">
                          <input
                            className="input h-7 text-right font-mono text-[13px] tabular-nums"
                            inputMode="decimal"
                            aria-label={`Debit for line ${i + 1}`}
                            value={l.debit}
                            onChange={(e) => {
                              const v = cleanAmount(e.target.value);
                              setLine(i, v ? { debit: v, credit: "" } : { debit: v });
                            }}
                          />
                        </td>
                        <td className="py-1.5">
                          <input
                            className="input h-7 text-right font-mono text-[13px] tabular-nums"
                            inputMode="decimal"
                            aria-label={`Credit for line ${i + 1}`}
                            value={l.credit}
                            onChange={(e) => {
                              const v = cleanAmount(e.target.value);
                              setLine(i, v ? { credit: v, debit: "" } : { credit: v });
                            }}
                          />
                        </td>
                        <td className="py-1.5">
                          <button
                            type="button"
                            onClick={() => setLines((ls) => (ls.length > 2 ? ls.filter((_, j) => j !== i) : ls.map((x, j) => (j === i ? emptyLine() : x))))}
                            className="rounded p-1 text-fg-subtle hover:bg-bg-hover hover:text-danger"
                            aria-label={`Remove line ${i + 1}`}
                          >
                            <Trash2 className="size-3.5" />
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
                <tfoot>
                  <tr>
                    <td className="border-t border-line px-3 py-2 text-[13px] font-medium">Total</td>
                    <td className="num border-t border-line px-3 py-2 font-medium">{money(check.dr / 100)}</td>
                    <td className="num border-t border-line px-3 py-2 font-medium">{money(check.cr / 100)}</td>
                    <td className="border-t border-line" />
                  </tr>
                </tfoot>
              </table>
            </div>
            <div className="mt-2 flex items-center justify-between gap-4">
              <button type="button" onClick={() => setLines((ls) => [...ls, emptyLine()])} className="inline-flex items-center gap-1 text-[13px] font-medium text-fg-muted hover:text-fg">
                <Plus className="size-3.5" /> Add line
              </button>
              <span className={clsx("text-[13px]", check.balanced ? "text-ok" : check.dr || check.cr ? "text-warn" : "text-fg-subtle")} aria-live="polite">
                {check.balanced ? (
                  "Balanced"
                ) : (
                  <>
                    Difference <span className="num">{money(Math.abs(check.dr - check.cr) / 100)}</span>
                  </>
                )}
              </span>
            </div>
          </div>

          <p className="text-[12px] text-fg-subtle">
            Accounts kept by a sub-ledger (customers, suppliers, goods receipts, fixed assets) are not offered here. Posted journals are never edited; a mistake is fixed by reversing the entry.
            {touchesGst ? " Entries to GST accounts go to a finance head for approval." : ""}
          </p>
          <InlineError>{formError}</InlineError>
        </div>
      )}
    </Sheet>
  );
}
