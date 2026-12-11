"use client";

import { AlertTriangle, CheckCircle2, Clock, Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { ApiError, createSalesOrder, getConfig, listCustomers, listItems, submitSalesOrder } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { invalidateLookups } from "@/lib/lookups";
import { money, toNumber } from "@/lib/format";
import type { DocRef } from "@/lib/types";
import { invalidatePaletteCache } from "./palette";
import { INBOX_CHANGED } from "./shell";
import { useToast } from "./toast";
import { Button, Field, InlineError, Sheet, Spinner } from "./ui";

interface Line {
  item_id: string;
  qty: string;
  rate: string;
  discount_pct: string;
}

type Result =
  | { kind: "confirmed"; so: DocRef }
  | { kind: "draft"; so: DocRef; note?: string }
  | { kind: "pending"; step: "create" | "submit"; so?: DocRef; inboxItemId: string | null; rules: string[] };

const emptyLine = (): Line => ({ item_id: "", qty: "1", rate: "", discount_pct: "0" });

export function NewSalesOrderSheet({ open, onClose, onCreated, customerId }: { open: boolean; onClose: () => void; onCreated?: () => void; customerId?: string }) {
  const toast = useToast();
  const customers = useApi(open ? () => listCustomers() : null, [open]);
  const items = useApi(open ? () => listItems() : null, [open]);
  const config = useApi(open ? getConfig : null, [open]);

  const [customer, setCustomer] = useState(customerId ?? "");
  const [ref, setRef] = useState("");
  const [deliveryDate, setDeliveryDate] = useState("");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<Line[]>([emptyLine()]);
  const [confirm, setConfirm] = useState(true);
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [result, setResult] = useState<Result | null>(null);

  useEffect(() => {
    if (!open) return;
    setCustomer(customerId ?? "");
    setRef("");
    setDeliveryDate("");
    setNotes("");
    setLines([emptyLine()]);
    setConfirm(true);
    setErrors({});
    setFormError(null);
    setResult(null);
  }, [open, customerId]);

  const itemById = useMemo(() => new Map((items.data ?? []).map((i) => [i.id, i])), [items.data]);
  const cust = customers.data?.find((c) => c.id === customer);
  const companyState = config.data?.company.state_code;
  const interState = !!cust?.state_code && !!companyState && cust.state_code !== companyState;

  const totals = useMemo(() => {
    let taxable = 0;
    let gst = 0;
    for (const l of lines) {
      const it = itemById.get(l.item_id);
      if (!it) continue;
      const amt = toNumber(l.qty || "0") * toNumber(l.rate || it.rate) * (1 - toNumber(l.discount_pct || "0") / 100);
      if (!Number.isFinite(amt)) continue;
      taxable += amt;
      gst += (amt * toNumber(it.gst_rate)) / 100;
    }
    return { taxable, gst, total: Math.round(taxable + gst) };
  }, [lines, itemById]);

  const overLimit = cust && toNumber(cust.credit_limit) > 0 && toNumber(cust.exposure) + totals.total > toNumber(cust.credit_limit);

  const setLine = (i: number, patch: Partial<Line>) => setLines((ls) => ls.map((l, j) => (j === i ? { ...l, ...patch } : l)));

  const validate = (): boolean => {
    const e: Record<string, string> = {};
    if (!customer) e.customer_id = "Choose a customer";
    const used = lines.filter((l) => l.item_id);
    if (!used.length) e.lines = "Add at least one item";
    lines.forEach((l, i) => {
      if (!l.item_id) return;
      if (!(toNumber(l.qty) > 0)) e[`lines.${i}.qty`] = "More than 0";
      if (l.rate && !(toNumber(l.rate) >= 0)) e[`lines.${i}.rate`] = "Not a price";
      const d = toNumber(l.discount_pct || "0");
      if (!(d >= 0 && d <= 100)) e[`lines.${i}.discount_pct`] = "0 to 100";
    });
    setErrors(e);
    return Object.keys(e).length === 0;
  };

  const submit = async () => {
    if (!validate()) return;
    setBusy(true);
    setFormError(null);
    // Server indexes lines after dropping empty rows, so map them back for error display.
    const used = lines.map((l, i) => ({ l, i })).filter(({ l }) => l.item_id);
    try {
      const created = await createSalesOrder({
        customer_id: customer,
        customer_ref: ref.trim(),
        delivery_date: deliveryDate || null,
        notes: notes.trim(),
        source: "manual",
        lines: used.map(({ l }) => {
          const it = itemById.get(l.item_id);
          return {
            item_id: l.item_id,
            qty: l.qty,
            rate: l.rate && it && toNumber(l.rate) !== toNumber(it.rate) ? l.rate : null,
            discount_pct: l.discount_pct || "0",
          };
        }),
      });
      onCreated?.();
      invalidateLookups();
      invalidatePaletteCache();
      if (created.status === "pending_approval") {
        setResult({ kind: "pending", step: "create", inboxItemId: created.inbox_item_id, rules: created.rules });
        window.dispatchEvent(new Event(INBOX_CHANGED));
        return;
      }
      const so = created.result;
      if (!confirm) {
        setResult({ kind: "draft", so });
        return;
      }
      try {
        const submitted = await submitSalesOrder(so.id);
        if (submitted.status === "pending_approval") {
          setResult({ kind: "pending", step: "submit", so, inboxItemId: submitted.inbox_item_id, rules: submitted.rules });
          window.dispatchEvent(new Event(INBOX_CHANGED));
        } else {
          setResult({ kind: "confirmed", so: { ...so, ...submitted.result } });
        }
        onCreated?.();
      } catch (e) {
        setResult({ kind: "draft", so, note: e instanceof ApiError ? e.friendly : String(e) });
      }
    } catch (e) {
      if (e instanceof ApiError) {
        const fe = e.fieldErrors;
        const mapped: Record<string, string> = {};
        for (const [k, v] of Object.entries(fe)) {
          const m = /^lines\.(\d+)\.(.+)$/.exec(k);
          mapped[m ? `lines.${used[Number(m[1])]?.i ?? m[1]}.${m[2]}` : k] = v;
        }
        setErrors(mapped);
        setFormError(e.friendly);
        if (e.status !== 422) toast.error("Couldn't create the order", e.friendly);
      } else setFormError(String(e));
    } finally {
      setBusy(false);
    }
  };

  const loadingRefs = customers.loading || items.loading;
  const refsError = customers.error ?? items.error;

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="New sales order"
      width="max-w-2xl"
      footer={
        result ? (
          <>
            <Button variant="ghost" onClick={() => setResult(null)}>
              Create another
            </Button>
            <Button variant="primary" onClick={onClose}>
              Done
            </Button>
          </>
        ) : (
          <>
            <label className="mr-auto flex items-center gap-2 text-[13px] text-fg-muted">
              <input type="checkbox" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} className="accent-[var(--accent)]" />
              Confirm right away
            </label>
            <Button variant="ghost" onClick={onClose}>
              Cancel
            </Button>
            <Button variant="primary" loading={busy} onClick={submit} disabled={loadingRefs || !!refsError}>
              {confirm ? "Create and confirm" : "Create draft"}
            </Button>
          </>
        )
      }
    >
      {result ? (
        <ResultView result={result} />
      ) : loadingRefs ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : refsError ? (
        <InlineError>{refsError.friendly}</InlineError>
      ) : (
        <div className="space-y-5">
          <Field label="Customer" required error={errors.customer_id}>
            <select className="input" value={customer} onChange={(e) => setCustomer(e.target.value)} aria-invalid={!!errors.customer_id}>
              <option value="">Choose a customer</option>
              {(customers.data ?? []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} {c.credit_hold ? "(on hold)" : ""}
                </option>
              ))}
            </select>
          </Field>
          {cust ? (
            <div className="-mt-3 flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-fg-subtle">
              <span>Exposure {money(cust.exposure)}</span>
              <span>Limit {toNumber(cust.credit_limit) > 0 ? money(cust.credit_limit) : "none"}</span>
              <span>{cust.payment_terms_days} day terms</span>
              {companyState ? <span>{interState ? "Inter-state: IGST" : "Intra-state: CGST + SGST"}</span> : null}
            </div>
          ) : null}

          <div>
            <div className="mb-1.5 flex items-center justify-between">
              <span className="text-[12.5px] font-medium text-fg-muted">
                Lines<span className="text-accent"> *</span>
              </span>
              {errors.lines ? <span className="text-[12px] text-danger">{errors.lines}</span> : null}
            </div>
            <div className="overflow-x-auto rounded-md border border-line">
              <table className="table">
                <thead>
                  <tr>
                    <th>Item</th>
                    <th className="num w-20">Qty</th>
                    <th className="num w-28">Rate</th>
                    <th className="num w-20">Disc %</th>
                    <th className="num w-28">Amount</th>
                    <th className="w-8" />
                  </tr>
                </thead>
                <tbody>
                  {lines.map((l, i) => {
                    const it = itemById.get(l.item_id);
                    const amt = it ? toNumber(l.qty || "0") * toNumber(l.rate || it.rate) * (1 - toNumber(l.discount_pct || "0") / 100) : NaN;
                    return (
                      <tr key={i}>
                        <td className="min-w-[200px] py-1.5">
                          <select className="input h-7 text-[12.5px]" value={l.item_id} onChange={(e) => setLine(i, { item_id: e.target.value, rate: "" })}>
                            <option value="">Choose an item</option>
                            {(items.data ?? []).map((x) => (
                              <option key={x.id} value={x.id}>
                                {x.name} ({x.sku})
                              </option>
                            ))}
                          </select>
                          {it ? <div className="mt-0.5 text-[11.5px] text-fg-subtle">HSN {it.hsn} · GST {toNumber(it.gst_rate)}%</div> : null}
                        </td>
                        <td className="py-1.5">
                          <input className="input h-7 text-right text-[12.5px] tabular-nums" inputMode="decimal" value={l.qty} aria-invalid={!!errors[`lines.${i}.qty`]} onChange={(e) => setLine(i, { qty: e.target.value.replace(/[^0-9.]/g, "") })} />
                          {errors[`lines.${i}.qty`] ? <div className="mt-0.5 text-[11px] text-danger">{errors[`lines.${i}.qty`]}</div> : null}
                        </td>
                        <td className="py-1.5">
                          <input
                            className="input h-7 text-right text-[12.5px] tabular-nums"
                            inputMode="decimal"
                            placeholder={it ? toNumber(it.rate).toFixed(2) : ""}
                            value={l.rate}
                            aria-invalid={!!errors[`lines.${i}.rate`]}
                            onChange={(e) => setLine(i, { rate: e.target.value.replace(/[^0-9.]/g, "") })}
                          />
                        </td>
                        <td className="py-1.5">
                          <input
                            className="input h-7 text-right text-[12.5px] tabular-nums"
                            inputMode="decimal"
                            value={l.discount_pct}
                            aria-invalid={!!errors[`lines.${i}.discount_pct`]}
                            onChange={(e) => setLine(i, { discount_pct: e.target.value.replace(/[^0-9.]/g, "") })}
                          />
                        </td>
                        <td className="num">{Number.isFinite(amt) ? money(amt) : "—"}</td>
                        <td className="py-1.5">
                          <button
                            type="button"
                            onClick={() => setLines((ls) => (ls.length > 1 ? ls.filter((_, j) => j !== i) : [emptyLine()]))}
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
              </table>
            </div>
            <button type="button" onClick={() => setLines((ls) => [...ls, emptyLine()])} className="mt-2 inline-flex items-center gap-1 text-[12.5px] font-medium text-fg-muted hover:text-fg">
              <Plus className="size-3.5" /> Add line
            </button>
          </div>

          <div className="ml-auto w-full max-w-xs space-y-1 text-[13px]">
            <Row label="Taxable value" value={money(totals.taxable)} />
            {interState ? (
              <Row label="IGST (estimate)" value={money(totals.gst)} />
            ) : companyState ? (
              <>
                <Row label="CGST (estimate)" value={money(totals.gst / 2)} />
                <Row label="SGST (estimate)" value={money(totals.gst / 2)} />
              </>
            ) : (
              <Row label="GST (estimate)" value={money(totals.gst)} />
            )}
            <div className="border-t border-line pt-1">
              <Row label="Total" value={money(totals.total)} strong />
            </div>
            <p className="text-[11.5px] text-fg-subtle">Final tax and rounding are computed by Helmos when the order is created.</p>
          </div>

          {cust?.credit_hold ? (
            <Warn>{cust.name} is on credit hold. Confirming this order will need a finance head.</Warn>
          ) : overLimit ? (
            <Warn>This order takes {cust?.name} over their credit limit. Confirming it will need a finance head.</Warn>
          ) : null}

          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Customer's reference" hint="Their PO number, if any">
              <input className="input" maxLength={80} value={ref} onChange={(e) => setRef(e.target.value)} />
            </Field>
            <Field label="Deliver by">
              <input className="input" type="date" value={deliveryDate} onChange={(e) => setDeliveryDate(e.target.value)} />
            </Field>
          </div>
          <Field label="Notes">
            <textarea className="input" rows={2} maxLength={2000} value={notes} onChange={(e) => setNotes(e.target.value)} />
          </Field>
          <InlineError>{formError}</InlineError>
        </div>
      )}
    </Sheet>
  );
}

function Row({ label, value, strong }: { label: string; value: string; strong?: boolean }) {
  return (
    <div className="flex items-center justify-between gap-4">
      <span className={strong ? "font-medium" : "text-fg-muted"}>{label}</span>
      <span className={strong ? "font-semibold tabular-nums" : "tabular-nums"}>{value}</span>
    </div>
  );
}

function Warn({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex items-start gap-2 rounded-md border border-warn/30 bg-warn-soft px-3 py-2 text-[12.5px]">
      <AlertTriangle className="mt-0.5 size-3.5 shrink-0 text-warn" />
      <span>{children}</span>
    </div>
  );
}

function ResultView({ result }: { result: Result }) {
  if (result.kind === "confirmed") {
    return (
      <Outcome icon={<CheckCircle2 className="size-5 text-ok" />} title={`Sales order ${result.so.number ?? ""} confirmed`} body="It went straight through: no approval rule applied.">
        <Link className="font-medium text-accent hover:underline" href={`/sales/sales_orders/${result.so.id}`}>
          Open the order
        </Link>
      </Outcome>
    );
  }
  if (result.kind === "draft") {
    return (
      <Outcome icon={<CheckCircle2 className="size-5 text-fg-muted" />} title={`Draft ${result.so.number ?? "sales order"} created`} body={result.note ? `It was saved as a draft, but confirming failed: ${result.note}` : "Saved as a draft. Confirm it from the order page when you're ready."}>
        <Link className="font-medium text-accent hover:underline" href={`/sales/sales_orders/${result.so.id}`}>
          Open the draft
        </Link>
      </Outcome>
    );
  }
  return (
    <Outcome
      icon={<Clock className="size-5 text-warn" />}
      title={result.step === "create" ? "Waiting for approval" : `${result.so?.number ?? "Order"} created, confirmation waiting for approval`}
      body={result.rules.length ? result.rules.join(" ") : "An approval rule applies. It's in the Agent Inbox for the right person."}
    >
      <div className="flex flex-wrap gap-4">
        {result.inboxItemId ? (
          <Link className="font-medium text-accent hover:underline" href={`/?item=${result.inboxItemId}`}>
            Open the inbox item
          </Link>
        ) : null}
        {result.so ? (
          <Link className="font-medium text-fg-muted hover:text-fg hover:underline" href={`/sales/sales_orders/${result.so.id}`}>
            Open the draft order
          </Link>
        ) : null}
      </div>
    </Outcome>
  );
}

function Outcome({ icon, title, body, children }: { icon: React.ReactNode; title: string; body: string; children?: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center px-4 py-12 text-center anim-fade">
      <div className="mb-3 flex size-10 items-center justify-center rounded-full bg-bg-muted">{icon}</div>
      <div className="text-[15px] font-semibold">{title}</div>
      <p className="mt-1 max-w-sm text-[13px] text-fg-muted">{body}</p>
      <div className="mt-4 text-[13px]">{children}</div>
    </div>
  );
}
