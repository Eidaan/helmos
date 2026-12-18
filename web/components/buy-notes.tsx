"use client";

import { useEffect, useMemo, useState } from "react";
import { applySupplierCredit, raiseSupplierDebitNote, returnGoods } from "@/lib/api";
import { date, isoDay, money, qty as fmtQty, toNumber } from "@/lib/format";
import type { DebitNoteReason, PurchaseBillDetail, PurchaseOrderDetail, PurchaseReturnReason, SupplierCredit, SupplierDetail } from "@/lib/types";
import { reportOutcome } from "./books";
import { Note } from "./books-actions";
import { Footer, NumInput, positive, useSubmit } from "./make-actions";
import { useToast } from "./toast";
import { Field, InlineError, KV, Sheet } from "./ui";

const CELL_NUM = "input h-7 text-right font-mono text-[13px] tabular-nums";

export const RETURN_REASON: Record<PurchaseReturnReason, string> = {
  damaged: "Damaged in transit",
  wrong_item: "Wrong item sent",
  excess: "More than ordered",
  quality: "Failed quality check",
  other: "Other",
};

export const NOTE_REASON: Record<string, string> = {
  price: "Price difference",
  discount: "Discount or rebate",
  other: "Other",
  return: "Goods returned",
  damaged: "Goods returned: damaged",
  wrong_item: "Goods returned: wrong item",
  excess: "Goods returned: excess",
  quality: "Goods returned: quality",
};

export const noteReason = (r: string) => NOTE_REASON[r] ?? r.replace(/_/g, " ");

const round2 = (n: number) => Math.round(n * 100) / 100;

/* ------------------------------------------------------------------ return goods to the supplier */

export function ReturnGoodsSheet({ open, onClose, po, onDone }: { open: boolean; onClose: () => void; po: PurchaseOrderDetail; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const receipts = useMemo(() => po.receipts.filter((g) => g.lines.some((l) => toNumber(l.qty) > toNumber(l.returned_qty))), [po.receipts]);
  const [receiptId, setReceiptId] = useState("");
  const [qtys, setQtys] = useState<Record<string, string>>({});
  const [reason, setReason] = useState<PurchaseReturnReason>("damaged");
  const [on, setOn] = useState("");
  const [noteNo, setNoteNo] = useState("");
  const [transporter, setTransporter] = useState("");
  const [vehicle, setVehicle] = useState("");
  const [notes, setNotes] = useState("");

  useEffect(() => {
    if (!open) return;
    setReceiptId(receipts.length === 1 ? receipts[0].id : "");
    setQtys({});
    setReason("damaged");
    setOn("");
    setNoteNo("");
    setTransporter("");
    setVehicle("");
    setNotes("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, po.id]);

  const grn = receipts.find((g) => g.id === receiptId);
  const left = (l: { qty: string; returned_qty: string }) => toNumber(l.qty) - toNumber(l.returned_qty);
  const chosen = (grn?.lines ?? []).filter((l) => positive(qtys[l.id] ?? ""));
  const value = chosen.reduce((t, l) => t + toNumber(qtys[l.id]) * toNumber(l.rate), 0);
  const over = chosen.some((l) => toNumber(qtys[l.id]) > left(l));

  const why = useMemo((): string | null => {
    if (!receipts.length) return "Nothing received on this order can go back";
    if (!grn) return "Choose the goods receipt";
    if (!chosen.length) return "Enter what goes back on at least one line";
    if (over) return "A line goes back more than was received";
    if (on && on > isoDay()) return "The date can't be in the future";
    if (on && on < grn.date) return "The return can't be dated before the receipt";
    return null;
  }, [receipts, grn, chosen, over, on]);

  const submit = () =>
    s.run(async () => {
      const out = await returnGoods({
        receipt_id: receiptId,
        reason,
        ...(on ? { date: on } : {}),
        ...(noteNo.trim() ? { supplier_note_no: noteNo.trim() } : {}),
        ...(transporter.trim() ? { transporter: transporter.trim() } : {}),
        ...(vehicle.trim() ? { vehicle_no: vehicle.trim() } : {}),
        ...(notes.trim() ? { notes: notes.trim() } : {}),
        lines: chosen.map((l) => ({ receipt_line_id: l.id, qty: qtys[l.id].trim() })),
      });
      const r = out.result;
      const notesRaised = r?.debit_notes ?? [];
      reportOutcome(toast, out, {
        title: r?.number ? `Return ${r.number} recorded` : "Goods returned",
        body: r
          ? `${money(r.value)} of stock went back.${notesRaised.length ? ` Debit ${notesRaised.length === 1 ? "note" : "notes"} ${notesRaised.map((n) => n.number).join(", ")} reduced what is owed.` : " Nothing had been billed, so the received-not-billed balance came down."}`
          : undefined,
      });
      onDone?.();
      onClose();
    });

  return (
    <Sheet open={open} onClose={onClose} width="max-w-2xl" title={`Return goods on ${po.number}`} footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Record return" />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          Stock goes out at what it cost. Goods not yet billed come off the received-not-billed balance. Goods already billed raise a debit note on the bill, with the GST reversed, so you owe the supplier less.
        </p>
        {receipts.length ? (
          <Field label="Goods receipt" required>
            <select className="input" value={receiptId} onChange={(e) => { setReceiptId(e.target.value); setQtys({}); }}>
              <option value="">Choose a receipt</option>
              {receipts.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.number} of {date(g.date)}{g.challan ? `, challan ${g.challan}` : ""}
                </option>
              ))}
            </select>
          </Field>
        ) : (
          <Note tone="neutral">Everything received on this order has already gone back.</Note>
        )}
        {grn ? (
          <div className="overflow-x-auto rounded-md border border-line">
            <table className="table">
              <thead>
                <tr>
                  <th>Item</th>
                  <th className="num">Received</th>
                  <th className="num">Sent back</th>
                  <th className="num w-32">Return now</th>
                </tr>
              </thead>
              <tbody>
                {grn.lines.map((l) => {
                  const v = qtys[l.id] ?? "";
                  const bad = toNumber(v) > left(l);
                  return (
                    <tr key={l.id}>
                      <td className="max-w-[240px]">
                        <div className="truncate">{l.description}</div>
                        <div className="font-mono text-[12px] text-fg-subtle">
                          {l.sku}
                          {l.batch_no ? ` · batch ${l.batch_no}` : ""}
                        </div>
                      </td>
                      <td className="num text-fg-muted">{fmtQty(l.qty)}</td>
                      <td className="num text-fg-muted">{toNumber(l.returned_qty) ? fmtQty(l.returned_qty) : <span className="text-fg-subtle">—</span>}</td>
                      <td className="py-1.5">
                        {left(l) > 0 ? (
                          <>
                            <NumInput className={CELL_NUM} value={v} onChange={(x) => setQtys((q) => ({ ...q, [l.id]: x }))} label={`Return now of ${l.description}`} invalid={bad} />
                            {bad ? <div className="mt-0.5 text-right text-[11px] text-warn">Only {fmtQty(left(l))} left</div> : null}
                          </>
                        ) : (
                          <span className="block text-right text-[12px] text-fg-subtle">All sent back</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : null}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Why it goes back" required error={s.errors.reason}>
            <select className="input" value={reason} onChange={(e) => setReason(e.target.value as PurchaseReturnReason)}>
              {(Object.keys(RETURN_REASON) as PurchaseReturnReason[]).map((r) => (
                <option key={r} value={r}>
                  {RETURN_REASON[r]}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Returned on" hint="Today if left empty" error={s.errors.date}>
            <input className="input" type="date" max={isoDay()} min={grn?.date} value={on} onChange={(e) => setOn(e.target.value)} />
          </Field>
          <Field label="Supplier's credit note number" hint="Goes into the purchase register" error={s.errors.supplier_note_no}>
            <input className="input font-mono" maxLength={40} value={noteNo} onChange={(e) => setNoteNo(e.target.value)} />
          </Field>
          <Field label="Transporter" error={s.errors.transporter}>
            <input className="input" maxLength={120} value={transporter} onChange={(e) => setTransporter(e.target.value)} />
          </Field>
          <Field label="Vehicle number" error={s.errors.vehicle_no}>
            <input className="input font-mono uppercase" maxLength={20} value={vehicle} onChange={(e) => setVehicle(e.target.value)} />
          </Field>
        </div>
        <Field label="Notes" error={s.errors.notes}>
          <textarea className="input min-h-16" maxLength={500} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
        {chosen.length ? (
          <div className="flex justify-end text-[13px] text-fg-muted">
            Value at the receipt rate <span className="num ml-2 text-fg">{money(value)}</span>
          </div>
        ) : null}
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ debit note on a bill */

export function RaiseDebitNoteSheet({ open, onClose, bill, onDone }: { open: boolean; onClose: () => void; bill: PurchaseBillDetail; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const lines = useMemo(() => bill.lines.filter((l) => toNumber(l.left_to_reduce) > 0), [bill.lines]);
  const [rows, setRows] = useState<Record<string, { qty: string; rate: string }>>({});
  const [reason, setReason] = useState<DebitNoteReason>("price");
  const [on, setOn] = useState("");
  const [noteNo, setNoteNo] = useState("");
  const [notes, setNotes] = useState("");

  useEffect(() => {
    if (!open) return;
    setRows(Object.fromEntries(lines.map((l) => [l.id, { qty: String(toNumber(l.qty)), rate: "" }])));
    setReason("price");
    setOn("");
    setNoteNo("");
    setNotes("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, bill.id]);

  const picked = lines
    .map((l) => {
      const r = rows[l.id] ?? { qty: "", rate: "" };
      const taxable = round2(toNumber(r.qty) * toNumber(r.rate));
      return { l, r, taxable, tax: round2((taxable * toNumber(l.gst_rate)) / 100) };
    })
    .filter((x) => positive(x.r.qty) && positive(x.r.rate));
  const taxable = picked.reduce((t, x) => t + x.taxable, 0);
  const tax = bill.reverse_charge ? 0 : picked.reduce((t, x) => t + x.tax, 0);
  const tooMuch = picked.find((x) => x.taxable > toNumber(x.l.left_to_reduce));
  const qtyOver = picked.find((x) => toNumber(x.r.qty) > toNumber(x.l.qty));

  const why = useMemo((): string | null => {
    if (!lines.length) return "Every line has already been reduced in full";
    if (!picked.length) return "Enter a quantity and a reduction per unit on at least one line";
    if (qtyOver) return `Line ${qtyOver.l.line_no} has only ${fmtQty(qtyOver.l.qty)} on the bill`;
    if (tooMuch) return `Line ${tooMuch.l.line_no} can come down by ${money(tooMuch.l.left_to_reduce)} at most`;
    if (on && on > isoDay()) return "The date can't be in the future";
    if (on && on < bill.date) return "The note can't be dated before the bill";
    return null;
  }, [lines, picked, qtyOver, tooMuch, on, bill.date]);

  const submit = () =>
    s.run(async () => {
      const out = await raiseSupplierDebitNote({
        bill_id: bill.id,
        reason,
        ...(on ? { date: on } : {}),
        ...(noteNo.trim() ? { supplier_note_no: noteNo.trim() } : {}),
        ...(notes.trim() ? { notes: notes.trim() } : {}),
        lines: picked.map((x) => ({ bill_line_id: x.l.id, qty: x.r.qty.trim(), rate: x.r.rate.trim() })),
      });
      const r = out.result;
      reportOutcome(toast, out, {
        title: r?.number ? `Debit note ${r.number} raised` : "Debit note raised",
        body: r ? `${money(r.amount)} less owed to the supplier${toNumber(r.unapplied) ? `; ${money(r.unapplied)} waits to be set against another bill` : `, taken off ${bill.number}`}.` : undefined,
      });
      onDone?.();
      onClose();
    });

  const set = (id: string, k: "qty" | "rate", v: string) => setRows((m) => ({ ...m, [id]: { ...(m[id] ?? { qty: "", rate: "" }), [k]: v } }));

  return (
    <Sheet open={open} onClose={onClose} width="max-w-3xl" title={`Debit note on ${bill.number}`} footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Raise debit note" />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          For a price the supplier agreed to lower, or a discount given after the bill. The input GST comes back down with it. For goods sent back, record a return on the order instead, so stock goes out too.
        </p>
        <div className="overflow-x-auto rounded-md border border-line">
          <table className="table">
            <thead>
              <tr>
                <th>Line</th>
                <th className="num">On bill</th>
                <th className="num">Can reduce</th>
                <th className="num w-24">Qty</th>
                <th className="num w-28">Less per unit</th>
                <th className="num">Taxable</th>
              </tr>
            </thead>
            <tbody>
              {lines.map((l) => {
                const r = rows[l.id] ?? { qty: "", rate: "" };
                const t = round2(toNumber(r.qty) * toNumber(r.rate));
                return (
                  <tr key={l.id}>
                    <td className="max-w-[220px]">
                      <div className="truncate">{l.description}</div>
                      <div className="text-[12px] text-fg-subtle">
                        Line {l.line_no} · GST {toNumber(l.gst_rate)}%
                      </div>
                    </td>
                    <td className="num text-fg-muted">
                      {fmtQty(l.qty)} × {money(l.rate)}
                    </td>
                    <td className="num text-fg-muted">{money(l.left_to_reduce)}</td>
                    <td className="py-1.5">
                      <NumInput className={CELL_NUM} value={r.qty} onChange={(v) => set(l.id, "qty", v)} label={`Quantity on line ${l.line_no}`} invalid={toNumber(r.qty) > toNumber(l.qty)} />
                    </td>
                    <td className="py-1.5">
                      <NumInput className={CELL_NUM} places={2} value={r.rate} onChange={(v) => set(l.id, "rate", v)} label={`Reduction per unit on line ${l.line_no}`} invalid={t > toNumber(l.left_to_reduce)} />
                    </td>
                    <td className="num">{t ? money(t) : <span className="text-fg-subtle">—</span>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Reason" required error={s.errors.reason}>
            <select className="input" value={reason} onChange={(e) => setReason(e.target.value as DebitNoteReason)}>
              <option value="price">Price difference</option>
              <option value="discount">Discount or rebate</option>
              <option value="other">Other</option>
            </select>
          </Field>
          <Field label="Dated" hint="Today if left empty" error={s.errors.date}>
            <input className="input" type="date" max={isoDay()} min={bill.date} value={on} onChange={(e) => setOn(e.target.value)} />
          </Field>
          <Field label="Supplier's credit note number" hint="Goes into the purchase register" error={s.errors.supplier_note_no}>
            <input className="input font-mono" maxLength={40} value={noteNo} onChange={(e) => setNoteNo(e.target.value)} />
          </Field>
        </div>
        <Field label="Notes" error={s.errors.notes}>
          <textarea className="input min-h-16" maxLength={500} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
        {picked.length ? (
          <div className="rounded-md border border-line px-3 py-3">
            <KV
              rows={[
                ["Taxable", <span key="t" className="num">{money(taxable)}</span>],
                [bill.reverse_charge ? "GST (reverse charge)" : "GST back", <span key="g" className="num">{bill.reverse_charge ? "Reverses the self-assessed tax" : money(tax)}</span>],
                ["Owed less by", <span key="a" className="num font-medium">{money(round2(taxable + tax))}</span>],
              ]}
            />
          </div>
        ) : null}
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ set an advance or open note against bills */

export function ApplySupplierCreditSheet({ open, onClose, supplier, credit, onDone }: { open: boolean; onClose: () => void; supplier: SupplierDetail; credit: SupplierCredit | null; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [amounts, setAmounts] = useState<Record<string, string>>({});
  const [on, setOn] = useState("");
  const bills = supplier.open_bills;

  useEffect(() => {
    if (!open || !credit) return;
    // Earliest due first, as the books would do it on their own.
    let left = toNumber(credit.amount);
    const plan: Record<string, string> = {};
    for (const b of bills) {
      const a = round2(Math.min(left, toNumber(b.outstanding)));
      if (a > 0) plan[b.id] = String(a);
      left = round2(left - a);
    }
    setAmounts(plan);
    setOn("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, credit?.id]);

  const total = round2(Object.values(amounts).reduce((t, v) => t + toNumber(v), 0));
  const over = bills.find((b) => toNumber(amounts[b.id]) > toNumber(b.outstanding));

  const why = useMemo((): string | null => {
    if (!credit) return "Choose a credit";
    if (!bills.length) return "No open bills to set it against";
    if (total <= 0) return "Enter an amount on at least one bill";
    if (over) return `${over.number} owes ${money(over.outstanding)} at most`;
    if (total > toNumber(credit.amount)) return `Only ${money(credit.amount)} is free to use`;
    if (on && on > isoDay()) return "The date can't be in the future";
    return null;
  }, [credit, bills, total, over, on]);

  const submit = () =>
    s.run(async () => {
      if (!credit) return;
      const out = await applySupplierCredit({
        source: credit.kind,
        source_id: credit.id,
        ...(on ? { date: on } : {}),
        allocations: bills.filter((b) => positive(amounts[b.id] ?? "")).map((b) => ({ bill_id: b.id, amount: amounts[b.id] })),
      });
      const r = out.result;
      reportOutcome(toast, out, {
        title: `${credit.number} set against bills`,
        body: r ? `${r.applied.map((a) => `${money(a.amount)} on ${a.bill}`).join(", ")}${toNumber(r.left) ? `; ${money(r.left)} stays free` : ""}.` : undefined,
      });
      onDone?.();
      onClose();
    });

  return (
    <Sheet open={open} onClose={onClose} title={credit ? `Use ${credit.number}` : "Use a credit"} footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Set against bills" />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          {credit?.kind === "payment" ? "An advance already sits against the supplier's account." : "An open debit note already reduced what is owed."} Setting it against bills only closes them; it posts nothing new.
        </p>
        {credit ? (
          <div className="rounded-md border border-line px-3 py-3">
            <KV rows={[[credit.kind === "payment" ? "Advance" : "Debit note", credit.number], ["Dated", date(credit.date)], ["Free to use", <span key="f" className="num">{money(credit.amount)}</span>]]} />
          </div>
        ) : null}
        {bills.length ? (
          <div className="overflow-x-auto rounded-md border border-line">
            <table className="table">
              <thead>
                <tr>
                  <th>Bill</th>
                  <th>Due</th>
                  <th className="num">Outstanding</th>
                  <th className="num w-32">Set off</th>
                </tr>
              </thead>
              <tbody>
                {bills.map((b) => (
                  <tr key={b.id}>
                    <td>
                      <div>{b.number}</div>
                      <div className="font-mono text-[12px] text-fg-subtle">{b.invoice}</div>
                    </td>
                    <td className="text-fg-muted">{date(b.due_date)}</td>
                    <td className="num text-fg-muted">{money(b.outstanding)}</td>
                    <td className="py-1.5">
                      <NumInput className={CELL_NUM} places={2} value={amounts[b.id] ?? ""} onChange={(v) => setAmounts((m) => ({ ...m, [b.id]: v }))} label={`Set off on ${b.number}`} invalid={toNumber(amounts[b.id]) > toNumber(b.outstanding)} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Note tone="neutral">{supplier.name} has no open bills. The credit waits until the next bill is booked.</Note>
        )}
        <Field label="Dated" hint="Today if left empty" error={s.errors.date}>
          <input className="input" type="date" max={isoDay()} value={on} onChange={(e) => setOn(e.target.value)} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}
