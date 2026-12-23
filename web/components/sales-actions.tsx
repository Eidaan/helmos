"use client";

import clsx from "clsx";
import { Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { ApiError, applyCredit, createCreditNote, createDebitNote, createDelivery, createInvoice, listWarehouses, submitCreditNote, submitDelivery, submitInvoice, type ChargeInput, type NoteLineInput } from "@/lib/api";
import { date, money, qty as fmtQty, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { invalidateLookups } from "@/lib/lookups";
import type { CommandOutcome, CustomerDetail, DocDetail, DocRef } from "@/lib/types";
import { INBOX_CHANGED } from "./shell";
import { MoreDetails } from "./master-actions";
import { useToast } from "./toast";
import { Button, Field, InlineError, Sheet } from "./ui";

/* ------------------------------------------------------------------ shared */

type Toast = ReturnType<typeof useToast>;

/** Toast for a command outcome: done, or waiting in the inbox for someone to approve. */
export function announce(toast: Toast, out: CommandOutcome<DocRef>, done: string, body?: string): boolean {
  if (out.status === "pending_approval") {
    window.dispatchEvent(new Event(INBOX_CHANGED));
    toast.show({
      tone: "info",
      title: "Waiting for approval",
      body: out.rules.join(" ") || undefined,
      href: out.inbox_item_id ? `/?item=${out.inbox_item_id}` : undefined,
      hrefLabel: "Open the inbox item",
    });
    return false;
  }
  toast.ok(done, body);
  return true;
}

function useForm() {
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const reset = () => {
    setErrors({});
    setFormError(null);
  };
  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setFormError(null);
    try {
      await fn();
    } catch (err) {
      if (err instanceof ApiError) {
        setErrors(err.fieldErrors);
        setFormError(err.friendly);
      } else setFormError(String(err));
    } finally {
      setBusy(false);
    }
  };
  return { busy, errors, setErrors, formError, setFormError, reset, run };
}

const num = (v: string) => v.replace(/[^0-9.]/g, "");

function useWarehouses(open: boolean) {
  const w = useApi(open ? () => listWarehouses() : null, [open]);
  return { list: (w.data ?? []).filter((x) => x.is_active), on: !w.error && (w.data?.length ?? 0) > 0 };
}

/* ------------------------------------------------------------------ charges */

const CHARGE_KINDS: { value: ChargeInput["kind"]; label: string }[] = [
  { value: "freight", label: "Freight" },
  { value: "packing", label: "Packing" },
  { value: "insurance", label: "Insurance" },
  { value: "other", label: "Other charge" },
];

function ChargesEditor({ rows, onChange }: { rows: ChargeInput[]; onChange: (r: ChargeInput[]) => void }) {
  const set = (i: number, patch: Partial<ChargeInput>) => onChange(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  return (
    <div className="rounded-md border border-line">
      <div className="flex items-center justify-between border-b border-line px-3 py-2">
        <span className="text-[12px] font-medium text-fg-subtle">Add freight or packing</span>
        <Button size="sm" variant="ghost" onClick={() => onChange([...rows, { kind: "freight", amount: "", description: "" }])} disabled={rows.length >= 10}>
          <Plus className="size-3.5" /> Add charge
        </Button>
      </div>
      {rows.length === 0 ? (
        <div className="px-3 py-2.5 text-[12px] text-fg-muted">None. A charge takes the same GST rate as the goods.</div>
      ) : (
        <ul className="divide-y divide-line">
          {rows.map((r, i) => (
            <li key={i} className="grid grid-cols-[110px_1fr_110px_28px] items-center gap-2 px-3 py-2">
              <select className="input" value={r.kind} onChange={(e) => set(i, { kind: e.target.value as ChargeInput["kind"] })} aria-label="Charge">
                {CHARGE_KINDS.map((k) => (
                  <option key={k.value} value={k.value}>
                    {k.label}
                  </option>
                ))}
              </select>
              <input className="input" placeholder="Description" maxLength={120} value={r.description ?? ""} onChange={(e) => set(i, { description: e.target.value })} />
              <input className="input text-right tabular-nums" inputMode="decimal" placeholder="Amount" value={r.amount} onChange={(e) => set(i, { amount: num(e.target.value) })} aria-label="Amount before GST" />
              <button className="rounded p-1 text-fg-subtle hover:bg-bg-hover hover:text-danger" onClick={() => onChange(rows.filter((_, j) => j !== i))} aria-label="Remove charge">
                <Trash2 className="size-3.5" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

const cleanCharges = (rows: ChargeInput[]) => rows.filter((r) => toNumber(r.amount) > 0).map((r) => ({ ...r, description: r.description?.trim() ?? "" }));

/* ------------------------------------------------------------------ delivery */

export function CreateDeliverySheet({ open, onClose, order, onDone }: { open: boolean; onClose: () => void; order: DocDetail; onDone: () => void }) {
  const toast = useToast();
  const f = useForm();
  const wh = useWarehouses(open);
  const pending = useMemo(() => order.lines.map((l) => ({ line: l, left: Math.max(0, toNumber(l.qty) - toNumber(l.delivered_qty)) })).filter((x) => x.left > 0), [order.lines]);
  const [qtys, setQtys] = useState<Record<string, string>>({});
  const [day, setDay] = useState("");
  const [warehouse, setWarehouse] = useState("");
  const [transporter, setTransporter] = useState("");
  const [vehicle, setVehicle] = useState("");

  useEffect(() => {
    if (!open) return;
    setQtys(Object.fromEntries(pending.map((p) => [p.line.id, String(p.left)])));
    setDay("");
    setWarehouse("");
    setTransporter("");
    setVehicle("");
    f.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const submit = () =>
    f.run(async () => {
      const lines = pending.map((p) => ({ so_line_id: p.line.id, qty: qtys[p.line.id] ?? "" })).filter((l) => toNumber(l.qty) > 0);
      const over = pending.find((p) => toNumber(qtys[p.line.id]) > p.left);
      if (!lines.length) return f.setFormError("Enter how many to send on at least one line.");
      if (over) return f.setFormError(`Line ${over.line.line_no} has only ${fmtQty(over.left)} left to send.`);
      const dn = await createDelivery({
        sales_order_id: order.id,
        date: day || null,
        lines,
        transporter: transporter.trim(),
        vehicle_no: vehicle.trim().toUpperCase(),
        warehouse: warehouse || null,
      });
      const out = await submitDelivery(dn.result.id);
      invalidateLookups();
      onDone();
      announce(toast, out, `Goods sent on delivery ${String(out.result.number ?? dn.result.number ?? "")}`, "They have left your stock.");
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Send the goods for ${order.number}`}
      width="max-w-2xl"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={f.busy} onClick={submit} disabled={!pending.length} data-tour-for="deliver">
            Send goods
          </Button>
        </>
      }
    >
      {pending.length === 0 ? (
        <div className="py-8 text-center text-[13px] text-fg-muted">Everything on this order has been delivered.</div>
      ) : (
        <div className="space-y-4">
          <div className="overflow-x-auto rounded-md border border-line">
            <table className="table">
              <thead>
                <tr>
                  <th>Item</th>
                  <th className="num">Ordered</th>
                  <th className="num">Sent before</th>
                  <th className="num w-32">Send now</th>
                </tr>
              </thead>
              <tbody>
                {pending.map(({ line, left }) => (
                  <tr key={line.id}>
                    <td>
                      <div className="font-medium">{line.description}</div>
                      <div className="text-[12px] text-fg-subtle">{line.sku}</div>
                    </td>
                    <td className="num">{fmtQty(line.qty)}</td>
                    <td className="num text-fg-muted">{fmtQty(line.delivered_qty)}</td>
                    <td className="num">
                      <input
                        className={clsx("input text-right tabular-nums", toNumber(qtys[line.id]) > left && "border-danger")}
                        inputMode="decimal"
                        value={qtys[line.id] ?? ""}
                        onChange={(e) => setQtys({ ...qtys, [line.id]: num(e.target.value) })}
                        aria-label={`Quantity to send for line ${line.line_no}`}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-[13px] text-fg-muted">Everything left on the order is filled in. Change a number only if you send less today.</p>
          <MoreDetails label="Date, warehouse and transport" open={!!(f.errors.date || f.errors.warehouse || f.errors.transporter || f.errors.vehicle_no)}>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Date" hint="Today if left empty" error={f.errors.date}>
                <input className="input" type="date" value={day} onChange={(e) => setDay(e.target.value)} />
              </Field>
              {wh.on ? (
                <Field label="Ship from" error={f.errors.warehouse}>
                  <select className="input" value={warehouse} onChange={(e) => setWarehouse(e.target.value)}>
                    <option value="">Default warehouse</option>
                    {wh.list.map((w) => (
                      <option key={w.id} value={w.code}>
                        {w.name} ({w.code})
                      </option>
                    ))}
                  </select>
                </Field>
              ) : null}
              <Field label="Transporter" error={f.errors.transporter}>
                <input className="input" maxLength={120} value={transporter} onChange={(e) => setTransporter(e.target.value)} />
              </Field>
              <Field label="Vehicle number" hint="Needed later for the e-way bill" error={f.errors.vehicle_no}>
                <input className="input font-mono uppercase" maxLength={20} value={vehicle} onChange={(e) => setVehicle(e.target.value.toUpperCase())} spellCheck={false} />
              </Field>
            </div>
          </MoreDetails>
          <InlineError>{f.formError}</InlineError>
        </div>
      )}
    </Sheet>
  );
}

/* ------------------------------------------------------------------ invoice from an order */

export function CreateInvoiceSheet({ open, onClose, order }: { open: boolean; onClose: () => void; order: DocDetail }) {
  const toast = useToast();
  const router = useRouter();
  const f = useForm();
  const delivered = order.lines.some((l) => toNumber(l.delivered_qty) > toNumber(l.invoiced_qty));
  const [basis, setBasis] = useState<"delivered" | "ordered">("delivered");
  const [day, setDay] = useState("");
  const [charges, setCharges] = useState<ChargeInput[]>([]);
  const [notes, setNotes] = useState("");
  const [post, setPost] = useState(true);

  useEffect(() => {
    if (!open) return;
    setBasis(delivered ? "delivered" : "ordered");
    setDay("");
    setCharges([]);
    setNotes("");
    setPost(true);
    f.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const billable = order.lines.map((l) => ({ l, q: Math.max(0, (basis === "delivered" ? toNumber(l.delivered_qty) : toNumber(l.qty)) - toNumber(l.invoiced_qty)) })).filter((x) => x.q > 0);
  const goods = billable.reduce((s, x) => s + (toNumber(x.l.taxable) / Math.max(toNumber(x.l.qty), 1e-9)) * x.q, 0);
  const gst = billable.reduce((s, x) => s + ((toNumber(x.l.taxable) / Math.max(toNumber(x.l.qty), 1e-9)) * x.q * toNumber(x.l.gst_rate)) / 100, 0);
  const extra = cleanCharges(charges).reduce((s, c) => s + toNumber(c.amount), 0);
  const extraGst = goods > 0 ? (gst / goods) * extra : 0;

  const submit = () =>
    f.run(async () => {
      if (!billable.length) return f.setFormError(basis === "delivered" ? "Nothing delivered is waiting to be billed. Send the goods first, or choose the whole order under Date, notes and draft." : "Everything on this order is billed.");
      const inv = await createInvoice({ sales_order_id: order.id, basis, charges: cleanCharges(charges), date: day || null, notes: notes.trim() });
      let label = "Draft invoice created";
      if (post) {
        const out = await submitInvoice(inv.result.id);
        if (announce(toast, out, `Invoice ${String(out.result.number ?? "")} made`, "The sale, its GST and what the customer owes are in your accounts.")) label = "";
      }
      if (label) toast.ok(label, post ? undefined : "Check it, then finish it from its page.");
      invalidateLookups();
      onClose();
      router.push(`/sales/invoices/${inv.result.id}`);
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Invoice for ${order.number}`}
      width="max-w-2xl"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={f.busy} onClick={submit} data-tour-for="invoice">
            {post ? "Make the invoice" : "Save a draft"}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <div className="rounded-md border border-line">
          <div className="border-b border-line px-3 py-2 text-[12px] font-medium text-fg-subtle">On this invoice</div>
          {billable.length === 0 ? (
            <div className="px-3 py-3 text-[13px] text-fg-muted">Nothing sent is waiting to be billed.</div>
          ) : (
            <ul className="divide-y divide-line text-[13px]">
              {billable.map(({ l, q }) => (
                <li key={l.id} className="flex items-center gap-3 px-3 py-2">
                  <span className="font-medium">{l.description}</span>
                  <span className="text-fg-subtle tabular-nums">× {fmtQty(q)}</span>
                  <span className="ml-auto tabular-nums">{money((toNumber(l.taxable) / Math.max(toNumber(l.qty), 1e-9)) * q)}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="space-y-1.5 text-[13px]">
          <SumRow label="Price before GST" value={money(goods + extra)} />
          <SumRow label="GST" value={money(gst + extraGst)} />
          <div className="border-t border-line pt-1.5">
            <SumRow label={`${order.customer_name} pays`} value={money(Math.round(goods + extra + gst + extraGst))} strong />
          </div>
        </div>
        <ChargesEditor rows={charges} onChange={setCharges} />
        <MoreDetails label="Date, notes and draft" open={!!(f.errors.basis || f.errors.date || f.errors.notes)}>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Bill for" error={f.errors.basis}>
              <select className="input" value={basis} onChange={(e) => setBasis(e.target.value as "delivered" | "ordered")}>
                <option value="delivered">What was sent</option>
                <option value="ordered">The whole order, before sending</option>
              </select>
            </Field>
            <Field label="Invoice date" hint="Today if left empty" error={f.errors.date}>
              <input className="input" type="date" value={day} onChange={(e) => setDay(e.target.value)} />
            </Field>
          </div>
          <Field label="Notes" error={f.errors.notes}>
            <textarea className="input min-h-16" maxLength={2000} value={notes} onChange={(e) => setNotes(e.target.value)} />
          </Field>
          <label className="flex items-center gap-2 text-[13px]">
            <input type="checkbox" checked={!post} onChange={(e) => setPost(!e.target.checked)} /> Only save a draft for now
          </label>
        </MoreDetails>
        <InlineError>{f.formError}</InlineError>
      </div>
    </Sheet>
  );
}

function SumRow({ label, value, strong }: { label: string; value: string; strong?: boolean }) {
  return (
    <div className="flex items-center justify-between gap-4">
      <span className={strong ? "font-medium" : "text-fg-muted"}>{label}</span>
      <span className={clsx("tabular-nums", strong && "text-[15px] font-medium")}>{value}</span>
    </div>
  );
}

/* ------------------------------------------------------------------ credit note */

const CN_REASONS = [
  { value: "return", label: "Goods returned" },
  { value: "price", label: "Price reduced" },
  { value: "discount", label: "Discount after sale" },
  { value: "damaged", label: "Damaged, not taken back" },
  { value: "other", label: "Other" },
] as const;
type CnReason = (typeof CN_REASONS)[number]["value"];

export function CreditNoteSheet({ open, onClose, invoice, onDone }: { open: boolean; onClose: () => void; invoice: DocDetail; onDone: () => void }) {
  const toast = useToast();
  const router = useRouter();
  const f = useForm();
  const wh = useWarehouses(open);
  const [reason, setReason] = useState<CnReason>("return");
  const [qtys, setQtys] = useState<Record<string, string>>({});
  const [rates, setRates] = useState<Record<string, string>>({});
  const [restock, setRestock] = useState(true);
  const [warehouse, setWarehouse] = useState("");
  const [day, setDay] = useState("");
  const [notes, setNotes] = useState("");
  const isReturn = reason === "return";

  useEffect(() => {
    if (!open) return;
    setReason("return");
    setQtys({});
    setRates({});
    setRestock(true);
    setWarehouse("");
    setDay("");
    setNotes("");
    f.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const unit = (l: DocDetail["lines"][number]) => toNumber(l.taxable) / Math.max(toNumber(l.qty), 1e-9);
  const rows = invoice.lines.map((l) => {
    const left = Math.max(0, toNumber(l.qty) - toNumber(l.returned_qty));
    const q = toNumber(qtys[l.id]);
    const r = isReturn ? unit(l) : toNumber(rates[l.id]);
    return { l, left, q, r, value: q * r, gst: (q * r * toNumber(l.gst_rate)) / 100 };
  });
  const taxable = rows.reduce((s, x) => s + x.value, 0);
  const gst = rows.reduce((s, x) => s + x.gst, 0);

  const submit = () =>
    f.run(async () => {
      const picked = rows.filter((x) => x.q > 0);
      if (!picked.length) return f.setFormError("Enter a quantity on at least one line.");
      const bad = picked.find((x) => (isReturn ? x.q > x.left : x.q > toNumber(x.l.qty)));
      if (bad) return f.setFormError(`Line ${bad.l.line_no}: ${isReturn ? `only ${fmtQty(bad.left)} left to return` : `the invoice billed only ${fmtQty(bad.l.qty)}`}.`);
      if (!isReturn && picked.some((x) => !(x.r > 0))) return f.setFormError("Enter the amount per unit to credit on each line.");
      const lines: NoteLineInput[] = picked.map((x) => ({ invoice_line_id: x.l.id, qty: String(x.q), ...(isReturn ? {} : { rate: rates[x.l.id] }) }));
      const cn = await createCreditNote({
        invoice_id: invoice.id,
        reason,
        lines,
        restock: isReturn ? restock : null,
        warehouse: isReturn && restock && warehouse ? warehouse : null,
        date: day || null,
        notes: notes.trim(),
      });
      const out = await submitCreditNote(cn.result.id);
      invalidateLookups();
      onDone();
      announce(toast, out, `Credit note ${String(out.result.number ?? "")} posted`, isReturn && restock ? "Sale and GST reversed, goods back in stock at their original cost." : "Sale and GST reversed.");
      onClose();
      router.push(`/sales/credit_notes/${cn.result.id}`);
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Credit note against ${invoice.number}`}
      width="max-w-2xl"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={f.busy} onClick={submit}>
            Post credit note
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Reason" required error={f.errors.reason}>
            <select className="input" value={reason} onChange={(e) => setReason(e.target.value as CnReason)}>
              {CN_REASONS.map((r) => (
                <option key={r.value} value={r.value}>
                  {r.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Date" hint={invoice.note_deadline ? `GST allows notes on this invoice until ${date(invoice.note_deadline)}` : "Today if left empty"} error={f.errors.date}>
            <input className="input" type="date" value={day} onChange={(e) => setDay(e.target.value)} />
          </Field>
        </div>
        <div className="overflow-x-auto rounded-md border border-line">
          <table className="table">
            <thead>
              <tr>
                <th>Item</th>
                <th className="num">Billed</th>
                {isReturn ? <th className="num">Returned</th> : <th className="num">Billed rate</th>}
                <th className="num w-28">{isReturn ? "Return qty" : "Qty"}</th>
                {isReturn ? null : <th className="num w-28">Credit per unit</th>}
                <th className="num">Value</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(({ l, left, value }) => (
                <tr key={l.id}>
                  <td>
                    <div className="font-medium">{l.description}</div>
                    <div className="text-[12px] text-fg-subtle">
                      {l.sku} · GST {toNumber(l.gst_rate)}%
                    </div>
                  </td>
                  <td className="num">{fmtQty(l.qty)}</td>
                  {isReturn ? <td className="num text-fg-muted">{fmtQty(l.returned_qty)}</td> : <td className="num text-fg-muted">{money(unit(l))}</td>}
                  <td className="num">
                    <input
                      className="input text-right tabular-nums"
                      inputMode="decimal"
                      placeholder={isReturn ? `max ${fmtQty(left)}` : ""}
                      value={qtys[l.id] ?? ""}
                      onChange={(e) => setQtys({ ...qtys, [l.id]: num(e.target.value) })}
                      aria-label={`Quantity for line ${l.line_no}`}
                      disabled={isReturn && left <= 0}
                    />
                  </td>
                  {isReturn ? null : (
                    <td className="num">
                      <input
                        className="input text-right tabular-nums"
                        inputMode="decimal"
                        value={rates[l.id] ?? ""}
                        onChange={(e) => setRates({ ...rates, [l.id]: num(e.target.value) })}
                        aria-label={`Credit per unit for line ${l.line_no}`}
                      />
                    </td>
                  )}
                  <td className="num">{value ? money(value) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {isReturn ? (
          <div className="grid items-end gap-4 sm:grid-cols-2">
            <label className="flex items-center gap-2 text-[13px]">
              <input type="checkbox" checked={restock} onChange={(e) => setRestock(e.target.checked)} /> Goods came back in saleable condition, put them back in stock
            </label>
            {restock && wh.on ? (
              <Field label="Receive into" error={f.errors.warehouse}>
                <select className="input" value={warehouse} onChange={(e) => setWarehouse(e.target.value)}>
                  <option value="">Default warehouse</option>
                  {wh.list.map((w) => (
                    <option key={w.id} value={w.code}>
                      {w.name} ({w.code})
                    </option>
                  ))}
                </select>
              </Field>
            ) : null}
          </div>
        ) : null}
        <div className="space-y-1 rounded-md bg-bg-muted px-3 py-2 text-[13px]">
          <div className="flex justify-between">
            <span className="text-fg-muted">Taxable value</span>
            <span className="tabular-nums">{money(taxable)}</span>
          </div>
          <div className="flex justify-between">
            <span className="text-fg-muted">GST reversed (about)</span>
            <span className="tabular-nums">{money(gst)}</span>
          </div>
          <div className="flex justify-between font-medium">
            <span>Credit to the customer</span>
            <span className="tabular-nums">{money(taxable + gst)}</span>
          </div>
        </div>
        <Field label="Notes" error={f.errors.notes}>
          <textarea className="input min-h-16" maxLength={2000} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
        <p className="text-[12px] text-fg-muted">
          If the invoice is still unpaid the credit comes off it straight away. Otherwise it waits as credit you can set against the next invoice. Credit notes above ₹50,000 go to a finance head first.
        </p>
        <InlineError>{f.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ debit note */

const DN_REASONS = [
  { value: "short_billed", label: "Billed too little" },
  { value: "price", label: "Price raised" },
  { value: "charges", label: "Charges left off" },
  { value: "other", label: "Other" },
] as const;
type DnReason = (typeof DN_REASONS)[number]["value"];

export function DebitNoteSheet({ open, onClose, invoice, onDone }: { open: boolean; onClose: () => void; invoice: DocDetail; onDone: () => void }) {
  const toast = useToast();
  const router = useRouter();
  const f = useForm();
  const [reason, setReason] = useState<DnReason>("short_billed");
  const [qtys, setQtys] = useState<Record<string, string>>({});
  const [rates, setRates] = useState<Record<string, string>>({});
  const [charges, setCharges] = useState<ChargeInput[]>([]);
  const [day, setDay] = useState("");
  const [notes, setNotes] = useState("");

  useEffect(() => {
    if (!open) return;
    setReason("short_billed");
    setQtys({});
    setRates({});
    setCharges([]);
    setDay("");
    setNotes("");
    f.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const lines = invoice.lines.map((l) => ({ l, q: toNumber(qtys[l.id] ?? String(toNumber(l.qty))), r: toNumber(rates[l.id]) })).filter((x) => x.r > 0 && x.q > 0);
  const extra = lines.reduce((s, x) => s + x.q * x.r, 0) + cleanCharges(charges).reduce((s, c) => s + toNumber(c.amount), 0);

  const submit = () =>
    f.run(async () => {
      if (!lines.length && !cleanCharges(charges).length) return f.setFormError("Enter an extra amount per unit on a line, or add a charge.");
      const over = lines.find((x) => x.q > toNumber(x.l.qty));
      if (over) return f.setFormError(`Line ${over.l.line_no}: the invoice billed only ${fmtQty(over.l.qty)}.`);
      const dn = await createDebitNote({
        invoice_id: invoice.id,
        reason,
        lines: lines.map((x) => ({ invoice_line_id: x.l.id, qty: String(x.q), rate: rates[x.l.id] })),
        charges: cleanCharges(charges),
        date: day || null,
        notes: notes.trim(),
      });
      const out = await submitInvoice(dn.result.id);
      invalidateLookups();
      onDone();
      announce(toast, out, `Debit note ${String(out.result.number ?? "")} posted`, "The extra amount and its GST are now due from the customer.");
      onClose();
      router.push(`/sales/invoices/${dn.result.id}`);
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Debit note against ${invoice.number}`}
      width="max-w-2xl"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={f.busy} onClick={submit}>
            Post debit note
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Reason" required error={f.errors.reason}>
            <select className="input" value={reason} onChange={(e) => setReason(e.target.value as DnReason)}>
              {DN_REASONS.map((r) => (
                <option key={r.value} value={r.value}>
                  {r.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Date" hint="Today if left empty" error={f.errors.date}>
            <input className="input" type="date" value={day} onChange={(e) => setDay(e.target.value)} />
          </Field>
        </div>
        <div className="overflow-x-auto rounded-md border border-line">
          <table className="table">
            <thead>
              <tr>
                <th>Item</th>
                <th className="num">Billed</th>
                <th className="num w-28">Qty</th>
                <th className="num w-28">Extra per unit</th>
              </tr>
            </thead>
            <tbody>
              {invoice.lines.map((l) => (
                <tr key={l.id}>
                  <td>
                    <div className="font-medium">{l.description}</div>
                    <div className="text-[12px] text-fg-subtle">
                      {l.sku} · GST {toNumber(l.gst_rate)}%
                    </div>
                  </td>
                  <td className="num">{fmtQty(l.qty)}</td>
                  <td className="num">
                    <input
                      className="input text-right tabular-nums"
                      inputMode="decimal"
                      value={qtys[l.id] ?? String(toNumber(l.qty))}
                      onChange={(e) => setQtys({ ...qtys, [l.id]: num(e.target.value) })}
                      aria-label={`Quantity for line ${l.line_no}`}
                    />
                  </td>
                  <td className="num">
                    <input className="input text-right tabular-nums" inputMode="decimal" value={rates[l.id] ?? ""} onChange={(e) => setRates({ ...rates, [l.id]: num(e.target.value) })} aria-label={`Extra per unit for line ${l.line_no}`} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <ChargesEditor rows={charges} onChange={setCharges} />
        <div className="flex items-center justify-between text-[13px]">
          <span className="text-fg-muted">Extra taxable value</span>
          <span className="font-medium tabular-nums">{money(extra)}</span>
        </div>
        <Field label="Notes" error={f.errors.notes}>
          <textarea className="input min-h-16" maxLength={2000} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
        <InlineError>{f.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ clearing */

export function ApplyCreditSheet({ open, onClose, customer, onDone }: { open: boolean; onClose: () => void; customer: CustomerDetail; onDone: () => void }) {
  const toast = useToast();
  const f = useForm();
  const [source, setSource] = useState("");
  const [amounts, setAmounts] = useState<Record<string, string>>({});

  useEffect(() => {
    if (!open) return;
    setSource("");
    setAmounts({});
    f.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const credits = customer.open_credits ?? [];
  const available = source ? toNumber(credits.find((c) => `${c.kind}:${c.id}` === source)?.amount) : credits.reduce((s, c) => s + toNumber(c.amount), 0);
  const chosen = Object.entries(amounts).filter(([, v]) => toNumber(v) > 0);
  const total = chosen.reduce((s, [, v]) => s + toNumber(v), 0);

  const submit = () =>
    f.run(async () => {
      if (total > available + 0.001) return f.setFormError(`That is ${money(total)}, more than the ${money(available)} of credit available.`);
      const [kind, id] = source ? source.split(":") : ["", ""];
      const out = await applyCredit({
        customer_id: customer.id,
        ...(kind === "payment" ? { payment_id: id } : kind === "credit_note" ? { credit_note_id: id } : {}),
        ...(chosen.length ? { allocations: chosen.map(([invoice_id, amount]) => ({ invoice_id, amount })) } : {}),
      });
      invalidateLookups();
      onDone();
      announce(toast, out, "Credit applied", "The invoices' outstanding amounts are updated. No journal entry is needed: both sides sit in the customer's account.");
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Apply credit for ${customer.name}`}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={f.busy} onClick={submit} disabled={!credits.length || !customer.open_invoices.length}>
            Apply credit
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <Field label="Credit to use">
          <select className="input" value={source} onChange={(e) => setSource(e.target.value)}>
            <option value="">All of it, oldest first ({money(credits.reduce((s, c) => s + toNumber(c.amount), 0))})</option>
            {credits.map((c) => (
              <option key={c.id} value={`${c.kind}:${c.id}`}>
                {c.kind === "payment" ? "Receipt" : "Credit note"} {c.number} · {date(c.date)} · {money(c.amount)}
              </option>
            ))}
          </select>
        </Field>
        <div className="rounded-md border border-line">
          <div className="border-b border-line px-3 py-2 text-[12px] font-medium text-fg-subtle">Open invoices. Leave amounts empty to clear the one due first.</div>
          {customer.open_invoices.length === 0 ? (
            <div className="px-3 py-3 text-[13px] text-fg-muted">No open invoices to set the credit against.</div>
          ) : (
            <ul className="divide-y divide-line text-[13px]">
              {customer.open_invoices.map((i) => (
                <li key={i.id} className="grid grid-cols-[1fr_auto_120px] items-center gap-3 px-3 py-2">
                  <span>
                    <Link href={`/sales/invoices/${i.id}`} className="font-medium hover:underline">
                      {i.number}
                    </Link>
                    <span className="ml-2 text-fg-subtle">due {date(i.due_date)}</span>
                  </span>
                  <span className="tabular-nums text-fg-muted">{money(i.outstanding)}</span>
                  <input
                    className="input text-right tabular-nums"
                    inputMode="decimal"
                    placeholder="Amount"
                    value={amounts[i.id] ?? ""}
                    onChange={(e) => setAmounts({ ...amounts, [i.id]: num(e.target.value) })}
                    aria-label={`Amount to clear on ${i.number}`}
                  />
                </li>
              ))}
            </ul>
          )}
        </div>
        <InlineError>{f.formError}</InlineError>
      </div>
    </Sheet>
  );
}
