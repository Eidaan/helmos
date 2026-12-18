"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { recordSupplierRefund, refundCustomer } from "@/lib/api";
import { date, isoDay, money, toNumber } from "@/lib/format";
import { REFUND_MODES, type RefundMode, type RefundRow } from "@/lib/types";
import { reportOutcome } from "./books";
import { Note } from "./books-actions";
import { Footer, NumInput, positive, useSubmit } from "./make-actions";
import { useToast } from "./toast";
import { Card, Field, InlineError, KV, Sheet } from "./ui";

export interface RefundSource {
  kind: "payment" | "credit_note" | "debit_note";
  id: string;
  number: string;
  date: string;
  amount: string;
  refundable?: string;
}

const MODE_LABEL: Record<RefundMode, string> = { neft: "NEFT", rtgs: "RTGS", imps: "IMPS", upi: "UPI", cheque: "Cheque", bank: "Bank transfer", cash: "Cash" };
const SOURCE_LABEL: Record<RefundSource["kind"], string> = { payment: "Advance", credit_note: "Credit note", debit_note: "Debit note" };

/**
 * Pay a customer back out of an advance or credit note, or record money a supplier paid back.
 * The money leaves or reaches the bank, and the party's balance moves by the same amount.
 */
export function RefundSheet({
  open,
  onClose,
  party,
  partyId,
  partyName,
  source,
  onDone,
}: {
  open: boolean;
  onClose: () => void;
  party: "customer" | "supplier";
  partyId: string;
  partyName: string;
  source: RefundSource | null;
  onDone?: () => void;
}) {
  const toast = useToast();
  const s = useSubmit();
  const [amount, setAmount] = useState("");
  const [on, setOn] = useState(isoDay());
  const [mode, setMode] = useState<RefundMode>("neft");
  const [reference, setReference] = useState("");
  const [reason, setReason] = useState("");
  const cap = source ? toNumber(source.refundable ?? source.amount) : 0;

  useEffect(() => {
    if (!open || !source) return;
    s.reset();
    setAmount(String(cap));
    setOn(isoDay());
    setMode("neft");
    setReference("");
    setReason("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, source?.id]);

  if (!source) return null;
  const n = Number(amount);
  const why = !positive(amount) ? "Enter the amount" : n > cap + 0.005 ? `At most ${money(cap)} can be ${party === "customer" ? "paid back" : "received"} from this` : reason.trim().length < 3 ? "Say why" : on > isoDay() ? "The date can't be in the future" : null;
  const toCustomer = party === "customer";

  const submit = () =>
    s.run(async () => {
      const common = { amount, date: on, mode, reference: reference.trim(), reason: reason.trim() };
      const out = toCustomer
        ? await refundCustomer({ customer_id: partyId, ...(source.kind === "payment" ? { payment_id: source.id } : { credit_note_id: source.id }), ...common })
        : await recordSupplierRefund({ source: source.kind === "payment" ? "payment" : "debit_note", source_id: source.id, ...common });
      onDone?.();
      reportOutcome(toast, out, {
        title: out.result?.number ? `Refund ${out.result.number} posted` : "Refund posted",
        body: toCustomer ? `${money(amount)} paid back to ${partyName}.` : `${money(amount)} received from ${partyName}.`,
      });
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={toCustomer ? `Refund ${partyName}` : `Record a refund from ${partyName}`}
      footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label={toCustomer ? "Pay refund" : "Record refund"} />}
    >
      <div className="space-y-4">
        <KV
          rows={[
            [SOURCE_LABEL[source.kind], `${source.number} of ${date(source.date)}`],
            ["Not yet used", <span key="a" className="num">{money(source.amount)}</span>],
            ...(source.refundable !== undefined && toNumber(source.refundable) !== toNumber(source.amount)
              ? ([["Can be refunded", <span key="r" className="num">{money(source.refundable)}</span>]] as [string, React.ReactNode][])
              : []),
          ]}
        />
        {source.refundable !== undefined && toNumber(source.refundable) < toNumber(source.amount) ? (
          <Note tone="neutral">Tax the customer deducted at source never reached you, so that part is claimed from the TDS credit, not refunded.</Note>
        ) : null}
        <div className="grid grid-cols-2 gap-3">
          <Field label="Amount" required error={s.errors.amount}>
            <NumInput value={amount} onChange={setAmount} places={2} label="Amount" />
          </Field>
          <Field label="Date" required error={s.errors.date}>
            <input className="input" type="date" max={isoDay()} value={on} onChange={(e) => setOn(e.target.value)} />
          </Field>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Mode" required>
            <select className="input" value={mode} onChange={(e) => setMode(e.target.value as RefundMode)}>
              {REFUND_MODES.map((m) => (
                <option key={m} value={m}>
                  {MODE_LABEL[m]}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Reference" hint="UTR or cheque number">
            <input className="input" value={reference} maxLength={80} onChange={(e) => setReference(e.target.value)} />
          </Field>
        </div>
        <Field label="Reason" required error={s.errors.reason}>
          <input className="input" value={reason} maxLength={300} placeholder={toCustomer ? "Order cancelled, advance returned" : "Advance returned by the supplier"} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <p className="text-[12px] text-fg-subtle">
          {toCustomer ? "Posts Dr receivable, Cr bank. Large refunds go to a finance head first." : "Posts Dr bank, Cr payable."}
        </p>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/** Refunds paid to or received from a party, newest first. */
export function RefundsCard({ rows, party }: { rows: RefundRow[] | undefined; party: "customer" | "supplier" }) {
  if (!rows?.length) return null;
  return (
    <Card title={party === "customer" ? "Refunds paid" : "Refunds received"}>
      <div className="overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th>Refund</th>
              <th>Date</th>
              <th>From</th>
              <th>Mode</th>
              <th>Journal</th>
              <th className="num">Amount</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td>
                  <span className="font-medium">{r.number}</span>
                  <div className="max-w-[280px] truncate text-[12px] text-fg-subtle">{r.reason}</div>
                </td>
                <td className="whitespace-nowrap text-fg-muted">{date(r.date)}</td>
                <td className="whitespace-nowrap">
                  <span className="text-fg-subtle">{SOURCE_LABEL[r.source_kind]}</span> {r.source ?? "—"}
                </td>
                <td className="whitespace-nowrap">
                  {MODE_LABEL[r.mode] ?? r.mode}
                  {r.reference ? <span className="ml-1 font-mono text-[12px] text-fg-subtle">{r.reference}</span> : null}
                </td>
                <td>
                  {r.journal_entry_id ? (
                    <Link href={`/books/journals/${r.journal_entry_id}`} className="font-mono text-[12px] hover:underline">
                      {r.journal_entry}
                    </Link>
                  ) : (
                    "—"
                  )}
                </td>
                <td className="num">{money(r.amount)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}
