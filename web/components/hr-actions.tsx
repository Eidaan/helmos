"use client";

import { Ban, HandCoins, Landmark } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { cancelAdvance, getCostCentres, giveAdvance, payFullFinal, previewFullFinal, settleFullFinal, updateEmployee } from "@/lib/api";
import { date, isoDay, money, monthLabel, monthStart, qty, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { AdvanceKind, AdvanceRow, CostCentreRow, EmployeeDetail, FullFinalPreview, FullFinalRow } from "@/lib/types";
import { journalHref } from "./banking";
import { FigureRow, reportOutcome } from "./books";
import { Note } from "./books-actions";
import { Footer, isNum, NumInput, positive, useSubmit } from "./make-actions";
import { useToast } from "./toast";
import { Badge, Button, Card, Field, InlineError, Sheet, Spinner, TextLink, type Tone } from "./ui";

/* ------------------------------------------------------------------ cost centre */

export function CostCentreSelect({ centres, value, onChange }: { centres: CostCentreRow[]; value: string; onChange: (v: string) => void }) {
  return (
    <select className="input" value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">None</option>
      {centres
        .filter((c) => c.is_active || c.code === value)
        .map((c) => (
          <option key={c.code} value={c.code}>
            {c.code} · {c.name}
          </option>
        ))}
    </select>
  );
}

export function CostCentreSheet({ open, onClose, employee: e, onDone }: { open: boolean; onClose: () => void; employee: EmployeeDetail; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const centres = useApi(open ? () => getCostCentres() : null, [open]);
  const [cc, setCc] = useState("");

  useEffect(() => {
    if (!open) return;
    setCc(e.cost_centre ?? "");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const why = cc === (e.cost_centre ?? "") ? "Pick another cost centre" : null;
  const submit = () =>
    s.run(async () => {
      const out = await updateEmployee({ code: e.code, cost_centre: cc });
      onDone?.();
      reportOutcome(toast, out, { title: cc ? `${e.name}'s pay goes to ${cc}` : `${e.name} has no cost centre now`, body: "Payrolls from now on are charged there." });
      onClose();
    });

  return (
    <Sheet open={open} onClose={onClose} title={`Cost centre: ${e.name}`} footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Save" />}>
      {centres.loading ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : (
        <div className="space-y-4">
          <p className="text-[13px] text-fg-muted">Their gross pay and the employer&apos;s PF and ESI are charged to this centre, so the profit and loss by centre carries payroll. Posted payrolls stay where they are.</p>
          <Field label="Cost centre" error={s.errors.cost_centre}>
            <CostCentreSelect centres={centres.data?.rows ?? []} value={cc} onChange={setCc} />
          </Field>
          <InlineError>{s.formError}</InlineError>
        </div>
      )}
    </Sheet>
  );
}

/* ------------------------------------------------------------------ advances */

const ADVANCE_STATUS: Record<string, { label: string; tone: Tone }> = {
  open: { label: "Recovering", tone: "warn" },
  closed: { label: "Recovered", tone: "ok" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};

export function AdvanceStatusBadge({ status }: { status: string }) {
  const s = ADVANCE_STATUS[status] ?? { label: status, tone: "neutral" as Tone };
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

export function GiveAdvanceSheet({ open, onClose, employee: e, onDone }: { open: boolean; onClose: () => void; employee: EmployeeDetail; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const gross = toNumber(e.salary_history?.[0]?.gross ?? 0);
  const [kind, setKind] = useState<AdvanceKind>("advance");
  const [amount, setAmount] = useState("");
  const [emi, setEmi] = useState("");
  const [given, setGiven] = useState("");
  const [start, setStart] = useState("");
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (!open) return;
    setKind("advance");
    setAmount("");
    setEmi("");
    const today = isoDay();
    setGiven(today);
    setStart(monthStart(today).slice(0, 7));
    setReason("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const a = toNumber(amount);
  const m = toNumber(emi);
  const months = a > 0 && m > 0 ? Math.ceil(a / m) : 0;
  const why = useMemo((): string | null => {
    if (!positive(amount)) return "Enter the amount";
    if (!positive(emi)) return "Enter the monthly instalment";
    if (m > a) return "The instalment is more than the amount";
    if (gross && m > gross / 2) return `Keep the instalment within half the monthly gross (${money(gross / 2)})`;
    if (!given) return "Enter the date it is paid";
    if (!start) return "Choose the first month to recover in";
    if (start < given.slice(0, 7)) return "Recovery can't start before it is given";
    if (reason.trim().length < 3) return "Say what it is for";
    return null;
  }, [amount, emi, a, m, gross, given, start, reason]);

  const submit = () =>
    s.run(async () => {
      const out = await giveAdvance({ code: e.code, kind, amount, emi, given_on: given, start_period: `${start}-01`, reason: reason.trim() });
      onDone?.();
      const r = out.result;
      reportOutcome(toast, out, {
        title: r?.number ? `${r.number}: ${money(a)} to ${e.name}` : `Advance for ${e.name}`,
        body: `${money(m)} a month from ${monthLabel(start)} payroll, ${months} ${months === 1 ? "month" : "months"}.`,
      });
      onClose();
    });

  return (
    <Sheet open={open} onClose={onClose} title={`Salary advance: ${e.name}`} footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Pay advance" />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          Paid from the bank now and taken back from payroll by a fixed instalment each month. If they leave first, what is left comes out of their full and final settlement.
        </p>
        <Field label="Kind">
          <div className="flex gap-2">
            {(["advance", "loan"] as const).map((k) => (
              <Button key={k} size="sm" variant={kind === k ? "primary" : "secondary"} onClick={() => setKind(k)}>
                {k === "advance" ? "Salary advance" : "Loan"}
              </Button>
            ))}
          </div>
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Amount" required error={s.errors.amount}>
            <NumInput value={amount} onChange={setAmount} places={2} label="Amount" invalid={!!s.errors.amount} placeholder="0.00" />
          </Field>
          <Field label="Monthly instalment" required error={s.errors.emi} hint={months ? `${months} ${months === 1 ? "month" : "months"}` : undefined}>
            <NumInput value={emi} onChange={setEmi} places={2} label="Monthly instalment" invalid={!!s.errors.emi} placeholder="0.00" />
          </Field>
          <Field label="Paid on" required error={s.errors.given_on}>
            <input className="input" type="date" max={isoDay()} min={e.join_date} value={given} onChange={(ev) => setGiven(ev.target.value)} />
          </Field>
          <Field label="Recover from" required error={s.errors.start_period}>
            <input className="input" type="month" min={given.slice(0, 7)} value={start} onChange={(ev) => setStart(ev.target.value)} />
          </Field>
        </div>
        <Field label="Purpose" required error={s.errors.reason}>
          <input className="input" maxLength={500} placeholder="Rent deposit" value={reason} onChange={(ev) => setReason(ev.target.value)} />
        </Field>
        <p className="text-[12px] text-fg-subtle">Above ₹25,000 it waits for a finance head.</p>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

export function CancelAdvanceSheet({ open, onClose, advance, onDone }: { open: boolean; onClose: () => void; advance: AdvanceRow | null; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [reason, setReason] = useState("");
  useEffect(() => {
    if (!open) return;
    setReason("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  if (!advance) return null;
  const submit = () =>
    s.run(async () => {
      const out = await cancelAdvance({ loan_id: advance.id, reason: reason.trim() });
      onDone?.();
      reportOutcome(toast, out, { title: `${advance.number} cancelled`, body: "Its bank entry is reversed." });
      onClose();
    });
  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Cancel ${advance.number}`}
      footer={<Footer why={reason.trim().length < 3 ? "Say why" : null} onClose={onClose} busy={s.busy} onSubmit={submit} label="Cancel advance" variant="danger" />}
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">For an advance booked in error. Its entry is reversed. Once an instalment is in a payroll, it can no longer be cancelled.</p>
        <Field label="Reason" required error={s.errors.reason}>
          <input className="input" maxLength={500} value={reason} onChange={(ev) => setReason(ev.target.value)} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

export function AdvancesCard({ employee: e, onGive, onCancel }: { employee: EmployeeDetail; onGive?: () => void; onCancel: (a: AdvanceRow) => void }) {
  const { can } = useSession();
  const rows = e.advances ?? [];
  return (
    <Card
      title="Advances and loans"
      actions={
        onGive ? (
          <Button size="sm" variant="secondary" onClick={onGive}>
            <HandCoins className="size-3.5" /> Give advance
          </Button>
        ) : null
      }
    >
      {!rows.length ? (
        <div className="px-4 py-6 text-center text-[13px] text-fg-muted">No advances.</div>
      ) : (
        <div className="divide-y divide-line">
          {rows.map((a) => (
            <div key={a.id} className="space-y-2 px-4 py-3">
              <div className="flex flex-wrap items-baseline justify-between gap-2">
                <div className="flex items-baseline gap-2">
                  <span className="font-medium">{a.number}</span>
                  <AdvanceStatusBadge status={a.status} />
                  <span className="text-[12px] text-fg-subtle">{a.kind === "loan" ? "Loan" : "Salary advance"} · {a.reason.split("\n")[0]}</span>
                </div>
                {a.status === "open" && !toNumber(a.recovered) && !a.recoveries.length && can("hr.cancel_advance") ? (
                  <Button size="sm" variant="ghost" onClick={() => onCancel(a)}>
                    <Ban className="size-3.5" /> Cancel
                  </Button>
                ) : null}
              </div>
              <div className="grid gap-x-6 gap-y-1 text-[13px] sm:grid-cols-2">
                <FigureRow label="Paid" value={money(a.amount)} hint={date(a.given_on)} />
                <FigureRow label="Instalment" value={money(a.emi)} hint={`from ${a.start_month}`} />
                <FigureRow label="Recovered" value={money(a.recovered)} muted />
                <FigureRow label="Left" value={money(a.balance)} strong hint={a.months_left ? `${a.months_left} ${a.months_left === 1 ? "month" : "months"}` : undefined} />
              </div>
              {a.recoveries.length ? (
                <div className="flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-fg-subtle">
                  {a.recoveries.map((r) => (
                    <span key={r.run}>
                      {r.run_id ? <TextLink href={`/people/payroll/${r.run_id}`}>{r.month}</TextLink> : r.month}: <span className="num">{money(r.amount)}</span>
                    </span>
                  ))}
                </div>
              ) : null}
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

/* ------------------------------------------------------------------ full and final settlement */

function Breakdown({ f, loanNumber }: { f: Pick<FullFinalPreview, "leave_days" | "leave_encashment" | "service_years" | "gratuity" | "notice_short_days" | "notice_recovery" | "loan_recovery" | "net" | "last_basic">; loanNumber?: string }) {
  return (
    <div className="space-y-1.5 text-[13px]">
      <FigureRow label="Leave encashment" hint={`${qty(f.leave_days)} days at basic ÷ 26`} value={money(f.leave_encashment)} />
      <FigureRow label="Gratuity" hint={toNumber(f.gratuity) ? `${f.service_years} years × 15 days' basic` : "under five years"} value={money(f.gratuity)} />
      {toNumber(f.notice_recovery) ? <FigureRow label="Notice pay short" hint={`${f.notice_short_days} days at gross ÷ 30`} value={`− ${money(f.notice_recovery)}`} /> : null}
      {toNumber(f.loan_recovery) ? <FigureRow label="Advance recovered" hint={loanNumber} value={`− ${money(f.loan_recovery)}`} /> : null}
      <div className="border-t border-line pt-1.5">
        <FigureRow label="Payable to them" value={money(f.net)} strong />
      </div>
    </div>
  );
}

export function SettleFullFinalSheet({ open, onClose, employee: e, onDone }: { open: boolean; onClose: () => void; employee: EmployeeDetail; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [carried, setCarried] = useState("0");
  const [notice, setNotice] = useState("0");
  const [on, setOn] = useState("");
  const [notes, setNotes] = useState("");
  const noticeN = /^\d{1,3}$/.test(notice) ? Number(notice) : -1;
  const carriedOk = isNum(carried) && toNumber(carried) >= 0 && toNumber(carried) <= 300;
  const preview = useApi(
    open && carriedOk && noticeN >= 0 ? () => previewFullFinal(e.code, { carried_leave_days: carried || "0", notice_short_days: noticeN }) : null,
    [open, carried, noticeN, e.code],
  );

  useEffect(() => {
    if (!open) return;
    setCarried("0");
    setNotice("0");
    setOn(isoDay());
    setNotes("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const p = preview.data;
  const why = !carriedOk ? "Carried leave is 0 to 300 days" : noticeN < 0 || noticeN > 180 ? "Notice days short is 0 to 180" : !on ? "Enter the settlement date" : p && toNumber(p.net) < 0 ? "They owe more than they are due" : !p ? "Working it out" : null;

  const submit = () =>
    s.run(async () => {
      const out = await settleFullFinal({ code: e.code, date: on, carried_leave_days: carried || "0", notice_short_days: noticeN, notes: notes.trim() });
      onDone?.();
      reportOutcome(toast, out, { title: `${e.name} settled`, body: p ? `${money(p.net)} is owed to them until it is paid.` : undefined });
      onClose();
    });

  return (
    <Sheet open={open} onClose={onClose} title={`Full and final: ${e.name}`} width="max-w-xl" footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Post settlement" />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          Their last salary came with the payroll for {e.exit_date ? monthLabel(e.exit_date) : "their last month"}. This settles the rest: earned leave left, gratuity once service reaches five years, less notice
          pay short and any advance still due. A finance head signs it off.
        </p>
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Leave carried in" hint="Earlier years, as per records" error={s.errors.carried_leave_days}>
            <NumInput value={carried} onChange={setCarried} places={1} label="Leave carried in" />
          </Field>
          <Field label="Notice days short" error={s.errors.notice_short_days}>
            <input className="input text-right font-mono tabular-nums" inputMode="numeric" value={notice} onChange={(ev) => setNotice(ev.target.value.replace(/\D/g, "").slice(0, 3))} />
          </Field>
          <Field label="Settled on" required error={s.errors.date}>
            <input className="input" type="date" min={e.exit_date ?? undefined} max={isoDay()} value={on} onChange={(ev) => setOn(ev.target.value)} />
          </Field>
        </div>
        <Card>
          <div className="p-4">
            {preview.loading && !p ? (
              <div className="flex justify-center py-4">
                <Spinner />
              </div>
            ) : preview.error ? (
              <InlineError>{preview.error.message}</InlineError>
            ) : p ? (
              <>
                <Breakdown f={p} loanNumber={p.loan?.number} />
                <ul className="mt-3 list-disc space-y-0.5 pl-4 text-[12px] text-fg-subtle">
                  {p.notes.map((n) => (
                    <li key={n}>{n}</li>
                  ))}
                </ul>
              </>
            ) : null}
          </div>
        </Card>
        <Field label="Notes">
          <input className="input" maxLength={500} value={notes} onChange={(ev) => setNotes(ev.target.value)} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

export function PayFullFinalSheet({ open, onClose, settlement: f, name, onDone }: { open: boolean; onClose: () => void; settlement: FullFinalRow; name: string; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [on, setOn] = useState("");
  const [ref, setRef] = useState("");
  useEffect(() => {
    if (!open) return;
    setOn(isoDay());
    setRef("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  const submit = () =>
    s.run(async () => {
      const out = await payFullFinal({ settlement_id: f.id, paid_on: on, reference: ref.trim() });
      onDone?.();
      reportOutcome(toast, out, { title: `${f.number} paid`, body: `${money(f.net)} to ${name}.` });
      onClose();
    });
  return (
    <Sheet open={open} onClose={onClose} title={`Pay ${f.number}`} footer={<Footer why={!on ? "Enter the payment date" : null} onClose={onClose} busy={s.busy} onSubmit={submit} label={`Pay ${money(f.net)}`} />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">Records the bank transfer to {name}. A finance head signs it off.</p>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Paid on" required error={s.errors.paid_on}>
            <input className="input" type="date" min={f.date} max={isoDay()} value={on} onChange={(ev) => setOn(ev.target.value)} />
          </Field>
          <Field label="Bank reference" error={s.errors.reference}>
            <input className="input font-mono" maxLength={60} value={ref} onChange={(ev) => setRef(ev.target.value)} />
          </Field>
        </div>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

export function FullFinalCard({ employee: e, onSettle, onPay }: { employee: EmployeeDetail; onSettle?: () => void; onPay?: () => void }) {
  const f = e.full_final;
  const pre = e.full_final_preview;
  if (!f && !pre) return null;
  if (f) {
    return (
      <Card
        title={
          <span className="flex items-center gap-2">
            Full and final settlement
            <Badge tone={f.status === "paid" ? "ok" : "warn"}>{f.status === "paid" ? "Paid" : "To pay"}</Badge>
          </span>
        }
        actions={
          onPay && f.status === "settled" ? (
            <Button size="sm" onClick={onPay}>
              <Landmark className="size-3.5" /> Record payment
            </Button>
          ) : null
        }
      >
        <div className="space-y-3 p-4">
          <Breakdown f={f} />
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-fg-subtle">
            <span>
              {f.number}, {date(f.date)}
            </span>
            {f.journal_entry_id ? <TextLink href={journalHref(f.journal_entry_id)}>Settlement entry</TextLink> : null}
            {f.paid_journal_id ? <TextLink href={journalHref(f.paid_journal_id)}>Paid {f.paid_on ? date(f.paid_on) : ""}</TextLink> : null}
          </div>
        </div>
      </Card>
    );
  }
  if (pre && "error" in pre) {
    return (
      <Card title="Full and final settlement">
        <div className="p-4 text-[13px] text-fg-muted">{pre.error}</div>
      </Card>
    );
  }
  return (
    <Card
      title="Full and final settlement"
      actions={
        onSettle && e.last_payroll_posted ? (
          <Button size="sm" onClick={onSettle}>
            Settle
          </Button>
        ) : null
      }
    >
      <div className="space-y-3 p-4">
        {!e.last_payroll_posted ? <Note tone="neutral">Post the payroll for {e.exit_date ? monthLabel(e.exit_date) : "their last month"} first; it pays their last salary.</Note> : null}
        {pre ? <Breakdown f={pre} loanNumber={pre.loan?.number} /> : null}
        <p className="text-[12px] text-fg-subtle">An estimate with no notice shortfall; you can adjust both when you settle.</p>
      </div>
    </Card>
  );
}
