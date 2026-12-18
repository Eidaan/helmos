"use client";

import { AlertTriangle } from "lucide-react";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { ApiError, createAccount, listGlAccounts, lockPeriod, reverseJournal, settleGst } from "@/lib/api";
import { addDays, date, isoDay, money, previousMonthEnd, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { ACCOUNT_TYPES, type AccountType, type GstSummary, type JournalDetail } from "@/lib/types";
import { AccountSelect, FigureRow, HEAD_LABEL, TYPE_LABEL, reportOutcome } from "./books";
import { useToast } from "./toast";
import { Button, Field, InlineError, Sheet, Spinner } from "./ui";

/** Shared submit state for the small finance forms. */
function useSubmit() {
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const reset = () => {
    setBusy(false);
    setErrors({});
    setFormError(null);
  };
  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setErrors({});
    setFormError(null);
    try {
      await fn();
    } catch (e) {
      if (e instanceof ApiError) {
        setErrors(e.fieldErrors);
        setFormError(e.friendly);
      } else setFormError(String(e));
    } finally {
      setBusy(false);
    }
  };
  return { busy, errors, formError, reset, run };
}

export function Note({ children, tone = "warn" }: { children: ReactNode; tone?: "warn" | "neutral" }) {
  return (
    <div className={tone === "warn" ? "flex items-start gap-2 rounded-md border border-warn/30 bg-warn-soft px-3 py-2 text-[13px]" : "rounded-md border border-line bg-bg-subtle px-3 py-2 text-[13px] text-fg-muted"}>
      {tone === "warn" ? <AlertTriangle className="mt-0.5 size-3.5 shrink-0 text-warn" /> : null}
      <span>{children}</span>
    </div>
  );
}

/* ------------------------------------------------------------------ reverse a journal */

export function ReverseJournalSheet({ open, onClose, entry, onDone }: { open: boolean; onClose: () => void; entry: JournalDetail; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [day, setDay] = useState("");
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (!open) return;
    setDay("");
    setReason("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const ok = reason.trim().length >= 3;
  const submit = () =>
    s.run(async () => {
      const out = await reverseJournal({ entry_id: entry.id, date: day || null, reason: reason.trim() });
      onDone?.();
      reportOutcome(toast, out, {
        title: `${entry.number} reversed`,
        body: out.result?.number ? `Reversal entry ${out.result.number} posted.` : undefined,
        href: out.result?.id ? `/books/journals/${out.result.id}` : undefined,
        hrefLabel: "Open the reversal",
      });
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Reverse ${entry.number}`}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="danger" loading={s.busy} disabled={!ok} onClick={submit}>
            Reverse entry
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          Helmos posts an equal and opposite entry for <span className="num text-fg">{money(entry.total)}</span>. The original stays in the books, marked as reversed.
        </p>
        <Field label="Reason" required error={s.errors.reason}>
          <input className="input" maxLength={300} placeholder="Posted to the wrong expense account" value={reason} onChange={(e) => setReason(e.target.value)} aria-invalid={!!s.errors.reason} />
        </Field>
        <Field label="Reversal date" hint={`Today if left empty. Not before ${date(entry.date)}.`} error={s.errors.date}>
          <input className="input" type="date" min={entry.date} max={isoDay()} value={day} onChange={(e) => setDay(e.target.value)} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ pay GST */

export function PayGstSheet({ open, onClose, summary, onDone }: { open: boolean; onClose: () => void; summary: GstSummary; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const accounts = useApi(open ? () => listGlAccounts() : null, [open]);
  const [day, setDay] = useState("");
  const [bank, setBank] = useState("");
  const [reference, setReference] = useState("");

  useEffect(() => {
    if (!open) return;
    setDay("");
    setBank("");
    setReference("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const banks = useMemo(() => (accounts.data ?? []).filter((a) => a.type === "asset" && a.is_active && !a.control), [accounts.data]);
  const p = summary.position_at_end;
  const used = p.used.filter((u) => Number(u.amount) > 0);

  const submit = () =>
    s.run(async () => {
      const out = await settleGst({ period_end: summary.end, date: day || null, bank_account: bank || null, reference: reference.trim() });
      onDone?.();
      reportOutcome(toast, out, {
        title: `GST for ${date(summary.end)} paid`,
        body: out.result?.paid_from_bank !== undefined ? `${money(out.result.paid_from_bank)} paid from the bank.` : undefined,
        href: out.result?.id ? `/books/journals/${out.result.id}` : undefined,
        hrefLabel: "Open the journal",
      });
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="Pay GST"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={s.busy} onClick={submit} disabled={accounts.loading}>
            Pay {money(summary.to_pay_from_bank)}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <div className="rounded-md border border-line px-3 py-3 text-[13px]">
          <div className="space-y-1.5">
            <FigureRow label="Period" value={<span className="font-sans">{`${date(summary.start)} to ${date(summary.end)}`}</span>} />
            {used.map((u, i) => (
              <FigureRow key={i} label={`${HEAD_LABEL[u.credit]} credit against ${HEAD_LABEL[u.against]}`} value={money(u.amount)} muted />
            ))}
            {toNumber(summary.reverse_charge ?? 0) > 0 ? <FigureRow label="Reverse charge, in cash" value={money(summary.reverse_charge)} muted /> : null}
            <div className="border-t border-line pt-1.5">
              <FigureRow label="Paid from the bank" value={money(summary.to_pay_from_bank)} strong />
            </div>
          </div>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Payment date" hint="Today if left empty" error={s.errors.date}>
            <input className="input" type="date" min={summary.end} max={isoDay()} value={day} onChange={(e) => setDay(e.target.value)} />
          </Field>
          <Field label="Reference" hint="Challan or CPIN number" error={s.errors.reference}>
            <input className="input" maxLength={80} value={reference} onChange={(e) => setReference(e.target.value)} />
          </Field>
        </div>
        <Field label="Paid from" error={s.errors.bank_account}>
          {accounts.loading ? (
            <Spinner />
          ) : (
            <AccountSelect accounts={banks} value={bank} onChange={setBank} placeholder="The usual bank account" />
          )}
        </Field>
        <p className="text-[12px] text-fg-subtle">Input credit is used first, in the order the CGST Act sets. Credit left over carries forward to the next period.</p>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ close the books */

export function CloseBooksSheet({ open, onClose, lockedThrough, onDone }: { open: boolean; onClose: () => void; lockedThrough: string | null; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [through, setThrough] = useState("");
  const [reason, setReason] = useState("");
  const yesterday = addDays(isoDay(), -1);

  useEffect(() => {
    if (!open) return;
    setThrough(previousMonthEnd());
    setReason("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const reopens = !!lockedThrough && !!through && through < lockedThrough;
  const same = !!lockedThrough && through === lockedThrough;
  const valid = !!through && through <= yesterday && !same;

  const submit = () =>
    s.run(async () => {
      const out = await lockPeriod({ through, reason: reason.trim() });
      onDone?.();
      reportOutcome(toast, out, {
        title: reopens ? `Books reopened after ${date(through)}` : `Books closed through ${date(through)}`,
        body: reopens ? undefined : "Nothing can be posted on or before that date now.",
      });
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="Close books through"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant={reopens ? "danger" : "primary"} loading={s.busy} disabled={!valid} onClick={submit}>
            {reopens ? "Reopen books" : "Close books"}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          {lockedThrough ? (
            <>
              The books are closed through <span className="text-fg">{date(lockedThrough)}</span>.
            </>
          ) : (
            "The books have not been closed yet."
          )}{" "}
          Once closed, nothing can be posted or reversed on or before the closing date.
        </p>
        <Field label="Close through" required hint="Usually a month end. Yesterday at the latest." error={s.errors.through}>
          <input className="input" type="date" max={yesterday} value={through} onChange={(e) => setThrough(e.target.value)} aria-invalid={!!s.errors.through} />
        </Field>
        <Field label="Reason" error={s.errors.reason}>
          <input className="input" maxLength={300} placeholder="November reconciled by Eidaan" value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        {reopens ? <Note>This is earlier than the current closing date, so it reopens the books after {date(through)}. Reopening needs an administrator.</Note> : null}
        {same ? <Note tone="neutral">The books are already closed through this date.</Note> : null}
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ add an account */

export function NewAccountSheet({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const accounts = useApi(open ? () => listGlAccounts() : null, [open]);
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [parent, setParent] = useState("");
  const [kind, setKind] = useState<AccountType | "">("");

  useEffect(() => {
    if (!open) return;
    setCode("");
    setName("");
    setParent("");
    setKind("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const parentAcc = accounts.data?.find((a) => a.code === parent);
  const groups = useMemo(() => (accounts.data ?? []).filter((a) => a.is_active), [accounts.data]);
  const valid = /^[0-9A-Za-z][0-9A-Za-z._-]{0,19}$/.test(code.trim()) && name.trim().length >= 2 && (!!parent || !!kind);

  const submit = () =>
    s.run(async () => {
      const out = await createAccount({ code: code.trim(), name: name.trim(), parent: parent || null, type: parent ? null : kind || null });
      onDone?.();
      reportOutcome(toast, out, {
        title: `Account ${code.trim()} added`,
        href: `/books/accounts/${encodeURIComponent(code.trim())}`,
        hrefLabel: "Open the ledger",
      });
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="New account"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={s.busy} disabled={!valid} onClick={submit}>
            Add account
          </Button>
        </>
      }
    >
      {accounts.loading ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : (
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-[140px_1fr]">
            <Field label="Code" required error={s.errors.code}>
              <input className="input font-mono" maxLength={20} value={code} onChange={(e) => setCode(e.target.value)} aria-invalid={!!s.errors.code} />
            </Field>
            <Field label="Name" required error={s.errors.name}>
              <input className="input" maxLength={200} value={name} onChange={(e) => setName(e.target.value)} aria-invalid={!!s.errors.name} />
            </Field>
          </div>
          <Field label="Sits under" hint="A sub-account takes its type from its group" error={s.errors.parent}>
            <AccountSelect accounts={groups} value={parent} onChange={setParent} placeholder="Nothing, it's a top-level account" />
          </Field>
          {parent ? (
            <p className="text-[13px] text-fg-muted">Type: {parentAcc ? TYPE_LABEL[parentAcc.type].toLowerCase() : "from the group"}</p>
          ) : (
            <Field label="Type" required error={s.errors.type}>
              <select className="input" value={kind} onChange={(e) => setKind(e.target.value as AccountType | "")}>
                <option value="">Choose a type</option>
                {ACCOUNT_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {TYPE_LABEL[t]}
                  </option>
                ))}
              </select>
            </Field>
          )}
          <InlineError>{s.formError}</InlineError>
        </div>
      )}
    </Sheet>
  );
}
