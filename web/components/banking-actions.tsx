"use client";

import { FileText, Link2, ListChecks } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { ApiError, autoMatchBank, ignoreBankLine, importBankStatement, matchBankLine, runAgent, unmatchBankLine } from "@/lib/api";
import { date, money } from "@/lib/format";
import { useSession } from "@/lib/session";
import type { BankAccount, BankCandidate, BankLine, DateOrder } from "@/lib/types";
import { reportOutcome } from "./books";
import { CAN_AUTO_MATCH, CAN_IMPORT_STATEMENT, CAN_MATCH, DATE_ORDER_LABEL, nonZero, statementHref } from "./banking";
import { Footer, useSubmit } from "./make-actions";
import { INBOX_CHANGED } from "./shell";
import { useToast } from "./toast";
import { Button, Field, InlineError, KV, Sheet, Spinner } from "./ui";

const MAX_STATEMENT_BYTES = 5 * 1024 * 1024;

/** The line's amount with its side: "₹1,200.00 in" or "₹1,200.00 out". */
export function lineAmount(l: Pick<BankLine, "in" | "out">): string {
  return nonZero(l.in) ? `${money(l.in)} in` : `${money(l.out)} out`;
}

/* ------------------------------------------------------------------ import a statement */

export function ImportStatementSheet({
  open,
  onClose,
  accounts,
  account: preset,
  onDone,
}: {
  open: boolean;
  onClose: () => void;
  accounts: BankAccount[];
  account?: string;
  onDone?: () => void;
}) {
  const toast = useToast();
  const router = useRouter();
  const { can } = useSession();
  const s = useSubmit();
  const input = useRef<HTMLInputElement>(null);
  const [account, setAccount] = useState("");
  const [order, setOrder] = useState<DateOrder>("dmy");
  const [file, setFile] = useState<{ name: string; content: string; size: number } | null>(null);
  const [readError, setReadError] = useState<string | null>(null);
  const [reading, setReading] = useState(false);

  useEffect(() => {
    if (!open) return;
    setAccount(preset ?? accounts[0]?.code ?? "");
    setOrder("dmy");
    setFile(null);
    setReadError(null);
    setReading(false);
    if (input.current) input.current.value = "";
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const onFile = async (f: File | undefined) => {
    setFile(null);
    setReadError(null);
    if (!f) return;
    if (f.size > MAX_STATEMENT_BYTES) {
      setReadError("This file is larger than 5 MB. Download a shorter period from the bank.");
      return;
    }
    setReading(true);
    try {
      const content = await f.text();
      if (content.trim().length < 10) throw new Error("This file is empty.");
      setFile({ name: f.name, content, size: f.size });
    } catch (e) {
      setReadError(e instanceof Error ? e.message : String(e));
    } finally {
      setReading(false);
    }
  };

  const allowed = can(CAN_IMPORT_STATEMENT);
  const why = !allowed ? "Your role can't import statements" : !account && accounts.length ? "Choose the account" : !file ? "Choose the CSV file" : null;
  const lineCount = file ? Math.max(0, file.content.split(/\r?\n/).filter((l) => l.trim()).length - 1) : 0;

  const submit = () =>
    s.run(async () => {
      if (!file) return;
      const out = await importBankStatement({
        ...(account ? { account } : {}),
        filename: file.name.slice(0, 200),
        content: file.content,
        date_order: order,
      });
      const r = out.result;
      const ran = reportOutcome(toast, out, {
        title: r ? `${r.lines} ${r.lines === 1 ? "line" : "lines"} imported into ${r.account}` : "Statement imported",
        body: r
          ? [
              `${date(r.from)} to ${date(r.to)}.`,
              r.already_imported ? `${r.already_imported} already imported and left out.` : "",
              r.balance_breaks.length ? `The running balance breaks on ${r.balance_breaks.length === 1 ? "line" : "lines"} ${r.balance_breaks.slice(0, 5).join(", ")}.` : "",
            ]
              .filter(Boolean)
              .join(" ")
          : undefined,
      });
      if (ran && can("agents.run") && can("o2c.record_payment")) await findPayments(toast).catch(() => undefined);
      onDone?.();
      onClose();
      if (ran && r?.id) router.push(statementHref(r.id));
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="Import bank statement"
      footer={<Footer why={reading ? null : why} onClose={onClose} busy={s.busy} disabled={reading} onSubmit={submit} label="Import" />}
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          Download the statement from the bank as CSV and choose it here. Helmos reads the date, narration, reference, amounts and running balance. Nothing posts; the lines are then matched to the books.
        </p>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Account" required error={s.errors.account}>
            {accounts.length ? (
              <select className="input" value={account} onChange={(e) => setAccount(e.target.value)} aria-invalid={!!s.errors.account}>
                {accounts.map((a) => (
                  <option key={a.code} value={a.code}>
                    {a.code} {a.name}
                  </option>
                ))}
              </select>
            ) : (
              <div className="pt-2 text-[13px] text-fg-subtle">The main bank account</div>
            )}
          </Field>
          <Field label="Dates read" error={s.errors.date_order}>
            <select className="input" value={order} onChange={(e) => setOrder(e.target.value as DateOrder)}>
              {(Object.keys(DATE_ORDER_LABEL) as DateOrder[]).map((k) => (
                <option key={k} value={k}>
                  {DATE_ORDER_LABEL[k]}
                </option>
              ))}
            </select>
          </Field>
        </div>
        <Field label="Statement file" required hint="A .csv file of at most 5 MB. Lines already imported for this account are left out." error={s.errors.content}>
          <input ref={input} className="input pt-1.5 text-[13px]" type="file" accept=".csv,text/csv,text/plain" onChange={(e) => onFile(e.target.files?.[0])} />
        </Field>
        {reading ? <Spinner /> : null}
        {readError ? <InlineError>{readError}</InlineError> : null}
        {file ? (
          <div className="rounded-md border border-line px-3 py-3">
            <div className="mb-2 flex items-center gap-2 text-[13px] font-medium">
              <FileText className="size-3.5 text-fg-subtle" />
              <span className="truncate">{file.name}</span>
            </div>
            <KV
              rows={[
                ["Size", `${(file.size / 1024).toLocaleString("en-IN", { maximumFractionDigits: 1 })} KB`],
                ["Rows", lineCount.toLocaleString("en-IN")],
              ]}
            />
          </div>
        ) : null}
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/** Look through the imported lines for customers' payments, and say what now waits for a person. */
export async function findPayments(toast: ReturnType<typeof useToast>): Promise<string[]> {
  const out = await runAgent("bank_reco", { type: "manual" });
  const items = out.decisions.filter((d) => d.command === "o2c.record_payment" && d.decision === "inbox").map((d) => String(d.inbox_item_id));
  if (items.length) {
    window.dispatchEvent(new Event(INBOX_CHANGED));
    toast.show({
      tone: "info",
      title: items.length === 1 ? "Found a customer's payment" : `Found ${items.length} customer payments`,
      body: "Check it in your Inbox, then approve it to settle the invoice.",
      href: `/?item=${items[0]}`,
      hrefLabel: "Open it",
    });
  }
  return items;
}

/* ------------------------------------------------------------------ match all clear ones */

export function AutoMatchButton({ statementId, open, onDone }: { statementId: string; open: number; onDone?: () => void }) {
  const toast = useToast();
  const { can } = useSession();
  const [busy, setBusy] = useState(false);
  if (!can(CAN_AUTO_MATCH) || !open) return null;

  const run = async () => {
    setBusy(true);
    try {
      const out = await autoMatchBank(statementId);
      const r = out.result;
      reportOutcome(toast, out, {
        title: r ? (r.matched ? `${r.matched} ${r.matched === 1 ? "line" : "lines"} matched` : "No clear matches found") : "Matching done",
        body: r ? (r.open ? `${r.open} ${r.open === 1 ? "line is" : "lines are"} still open.` : "Every line is settled.") : undefined,
      });
      onDone?.();
    } catch (e) {
      toast.error("Couldn't match the lines", e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Button variant="primary" loading={busy} onClick={run} title="Matches each open line that has exactly one book entry for the same amount, on the same side, dated close by">
      <ListChecks className="size-3.5" /> Match all clear ones
    </Button>
  );
}

/* ------------------------------------------------------------------ match one line */

export function MatchButton({ line, candidate, onDone }: { line: BankLine; candidate: BankCandidate; onDone?: () => void }) {
  const toast = useToast();
  const { can } = useSession();
  const [busy, setBusy] = useState(false);
  if (!can(CAN_MATCH) || line.status !== "open") return null;

  const run = async () => {
    setBusy(true);
    try {
      const out = await matchBankLine({ line_id: line.id, journal_line_id: candidate.journal_line_id });
      reportOutcome(toast, out, { title: `Line ${line.line_no} matched to ${candidate.number}`, body: `${lineAmount(line)} on ${date(line.date)}.` });
      onDone?.();
    } catch (e) {
      toast.error(`Couldn't match line ${line.line_no}`, e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Button size="sm" loading={busy} onClick={run}>
      <Link2 className="size-3.5" /> Match
    </Button>
  );
}

/* ------------------------------------------------------------------ ignore or reopen a line */

export type LineChange = "ignore" | "unmatch";

const CHANGE_COPY: Record<LineChange, { title: string; button: string; body: string; done: string }> = {
  ignore: {
    title: "Ignore line",
    button: "Ignore",
    body: "Takes the line off the list to match, for example a bank charge already booked in a lump sum. It stays on record with your reason.",
    done: "ignored",
  },
  unmatch: {
    title: "Reopen line",
    button: "Reopen",
    body: "Undoes the match so the line can be matched to another entry. The book entry itself is not changed.",
    done: "reopened",
  },
};

export function BankLineReasonSheet({ open, onClose, line, change, onDone }: { open: boolean; onClose: () => void; line: BankLine | null; change: LineChange; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (!open) return;
    setReason("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, line?.id, change]);

  if (!line) return null;
  const copy = CHANGE_COPY[change];
  const why = reason.trim().length < 3 ? "Say why, in a few words" : null;

  const submit = () =>
    s.run(async () => {
      const payload = { line_id: line.id, reason: reason.trim() };
      const out = change === "ignore" ? await ignoreBankLine(payload) : await unmatchBankLine(payload);
      reportOutcome(toast, out, { title: `Line ${line.line_no} ${copy.done}` });
      onDone?.();
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`${copy.title} ${line.line_no}`}
      footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label={copy.button} variant={change === "ignore" ? "danger" : "primary"} />}
    >
      <div className="space-y-4">
        <div className="rounded-md border border-line px-3 py-3">
          <KV
            rows={[
              ["Date", date(line.date)],
              ["Narration", line.narration || "—"],
              ["Amount", <span key="a" className="num">{lineAmount(line)}</span>],
              ...(line.entry ? ([["Matched to", <span key="e" className="font-mono text-[12px]">{line.entry.number}</span>]] as [string, ReactNode][]) : []),
            ]}
          />
        </div>
        <p className="text-[13px] text-fg-muted">{copy.body}</p>
        <Field label="Reason" required hint="At least 3 characters. Kept in the audit trail." error={s.errors.reason}>
          <input className="input" maxLength={300} value={reason} onChange={(e) => setReason(e.target.value)} aria-invalid={!!s.errors.reason} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}
