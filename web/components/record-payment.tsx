"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ApiError, getCustomer, listCustomers, recordPayment } from "@/lib/api";
import { date, money, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { invalidateLookups } from "@/lib/lookups";
import { INBOX_CHANGED } from "./shell";
import { useToast } from "./toast";
import { Button, Field, InlineError, Sheet, Spinner } from "./ui";

const MODES = ["neft", "rtgs", "imps", "upi", "cheque", "cash", "bank"];

export function RecordPaymentSheet({ open, onClose, onRecorded, customerId }: { open: boolean; onClose: () => void; onRecorded?: () => void; customerId?: string }) {
  const toast = useToast();
  const customers = useApi(open ? () => listCustomers() : null, [open]);
  const [customer, setCustomer] = useState(customerId ?? "");
  const [amount, setAmount] = useState("");
  const [day, setDay] = useState("");
  const [mode, setMode] = useState("neft");
  const [reference, setReference] = useState("");
  const [tdsAmount, setTdsAmount] = useState("");
  const [tdsSection, setTdsSection] = useState("");
  const [advance, setAdvance] = useState(false);
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const detail = useApi(open && customer ? () => getCustomer(customer) : null, [open, customer]);

  useEffect(() => {
    if (!open) return;
    setCustomer(customerId ?? "");
    setAmount("");
    setDay("");
    setMode("neft");
    setReference("");
    setTdsAmount("");
    setTdsSection("");
    setAdvance(false);
    setErrors({});
    setFormError(null);
  }, [open, customerId]);

  const submit = async () => {
    const e: Record<string, string> = {};
    if (!customer) e.customer_id = "Choose a customer";
    if (!(toNumber(amount) > 0)) e.amount = "Enter an amount above zero";
    const withTds = toNumber(tdsAmount) > 0;
    if (withTds && !/^[0-9]{3}[A-Z]{0,3}$/.test(tdsSection)) e.tds_section = "Enter the section, like 194Q";
    setErrors(e);
    if (Object.keys(e).length) return;
    setBusy(true);
    setFormError(null);
    try {
      const out = await recordPayment({
        customer_id: customer,
        amount,
        date: day || null,
        mode,
        reference: reference.trim(),
        ...(advance ? { on_account: true } : {}),
        ...(withTds ? { tds_amount: tdsAmount, tds_section: tdsSection } : {}),
      });
      invalidateLookups();
      onRecorded?.();
      if (out.status === "pending_approval") {
        window.dispatchEvent(new Event(INBOX_CHANGED));
        toast.show({
          tone: "info",
          title: "Payment waiting for approval",
          body: out.rules.join(" ") || undefined,
          href: out.inbox_item_id ? `/?item=${out.inbox_item_id}` : undefined,
          hrefLabel: "Open the inbox item",
        });
      } else {
        toast.ok(
          `Payment ${String(out.result.number ?? "")} recorded`,
          advance
            ? `${money(amount)} kept as an advance. Apply it from the customer page when the invoice is raised.`
            : withTds
            ? `${money(toNumber(amount) + toNumber(tdsAmount))} settled, ${money(tdsAmount)} of it as TDS, against the oldest invoices first.`
            : `${money(amount)} allocated to the oldest invoices first.`,
        );
      }
      onClose();
    } catch (err) {
      if (err instanceof ApiError) {
        setErrors(err.fieldErrors);
        setFormError(err.friendly);
      } else setFormError(String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="Record payment"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={busy} onClick={submit}>
            Record payment
          </Button>
        </>
      }
    >
      {customers.loading ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : customers.error ? (
        <InlineError>{customers.error.friendly}</InlineError>
      ) : (
        <div className="space-y-4">
          <Field label="Customer" required error={errors.customer_id}>
            <select className="input" value={customer} onChange={(e) => setCustomer(e.target.value)} aria-invalid={!!errors.customer_id}>
              <option value="">Choose a customer</option>
              {(customers.data ?? []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Amount received (₹)" required error={errors.amount}>
              <input className="input text-right tabular-nums" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value.replace(/[^0-9.]/g, ""))} aria-invalid={!!errors.amount} />
            </Field>
            <Field label="Date" hint="Today if left empty" error={errors.date}>
              <input className="input" type="date" value={day} onChange={(e) => setDay(e.target.value)} />
            </Field>
            <Field label="Mode" error={errors.mode}>
              <select className="input" value={mode} onChange={(e) => setMode(e.target.value)}>
                {MODES.map((m) => (
                  <option key={m} value={m}>
                    {m.toUpperCase()}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Reference" hint="UTR or cheque number" error={errors.reference}>
              <input className="input" maxLength={80} value={reference} onChange={(e) => setReference(e.target.value)} />
            </Field>
            <Field label="TDS deducted (₹)" hint="If the customer paid the rest after deducting TDS" error={errors.tds_amount}>
              <input
                className="input text-right tabular-nums"
                inputMode="decimal"
                value={tdsAmount}
                onChange={(e) => setTdsAmount(e.target.value.replace(/[^0-9.]/g, ""))}
                aria-invalid={!!errors.tds_amount}
              />
            </Field>
            <Field label="TDS section" hint="For example 194Q or 194C" error={errors.tds_section}>
              <input
                className="input font-mono uppercase"
                maxLength={6}
                value={tdsSection}
                onChange={(e) => setTdsSection(e.target.value.toUpperCase().replace(/[^0-9A-Z]/g, ""))}
                disabled={!(toNumber(tdsAmount) > 0)}
                aria-invalid={!!errors.tds_section}
                spellCheck={false}
              />
            </Field>
          </div>
          {toNumber(tdsAmount) > 0 && toNumber(amount) > 0 ? (
            <div className="text-[12px] text-fg-muted">
              Settles <span className="num text-fg">{money(toNumber(amount) + toNumber(tdsAmount))}</span> of invoices: <span className="num">{money(amount)}</span> received and{" "}
              <span className="num">{money(tdsAmount)}</span> deducted as TDS, booked to TDS receivable.
            </div>
          ) : null}

          <label className="flex items-center gap-2 text-[13px]">
            <input type="checkbox" checked={advance} onChange={(e) => setAdvance(e.target.checked)} /> Advance for a future order: keep it on account, don&apos;t set it against open invoices
          </label>
          {customer && !advance ? (
            <div className="rounded-md border border-line">
              <div className="border-b border-line px-3 py-2 text-[12px] font-medium text-fg-subtle">Open invoices (paid oldest first)</div>
              {detail.loading ? (
                <div className="p-3">
                  <Spinner className="size-3.5" />
                </div>
              ) : detail.data?.open_invoices.length ? (
                <ul className="divide-y divide-line text-[13px]">
                  {detail.data.open_invoices.map((i) => (
                    <li key={i.id} className="flex items-center gap-3 px-3 py-2">
                      <Link href={`/sales/invoices/${i.id}`} className="font-medium hover:underline">
                        {i.number}
                      </Link>
                      <span className="text-fg-subtle">due {date(i.due_date)}</span>
                      <span className="ml-auto tabular-nums">{money(i.outstanding)}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="px-3 py-3 text-[13px] text-fg-muted">No open invoices. The payment will sit as unallocated credit.</div>
              )}
            </div>
          ) : null}
          <InlineError>{formError}</InlineError>
        </div>
      )}
    </Sheet>
  );
}
