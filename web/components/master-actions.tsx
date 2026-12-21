"use client";

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { runCommand } from "@/lib/api";
import { GST_STATES, toNumber } from "@/lib/format";
import type { Customer, Item } from "@/lib/types";
import { reportOutcome } from "./books";
import { Footer, NumInput, useSubmit } from "./make-actions";
import { useToast } from "./toast";
import { Field, InlineError, Sheet } from "./ui";

const GSTIN_RE = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;
const PHONE_RE = /^\+?[0-9 -]{7,20}$/;
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const TERMS = ["0", "7", "15", "30", "45", "60", "90"];
const GST_RATES = ["0", "5", "12", "18", "28"];
const UNITS: [string, string][] = [
  ["NOS", "Pieces"],
  ["BOX", "Boxes"],
  ["KG", "Kilograms"],
  ["GM", "Grams"],
  ["LTR", "Litres"],
  ["MTR", "Metres"],
  ["SET", "Sets"],
  ["HRS", "Hours"],
];

type Ref = { id: string; number?: string };

/** Optional fields, folded away until someone needs them. */
export function MoreDetails({
  children,
  label = "More details",
  open,
}: {
  children: ReactNode;
  label?: string;
  open?: boolean;
}) {
  return (
    <details className="group rounded-lg border border-line" open={open}>
      <summary className="flex cursor-pointer list-none items-center justify-between px-3 py-2.5 text-[13px] text-fg-muted select-none hover:text-fg">
        {label}
        <span
          className="text-fg-subtle transition-transform group-open:rotate-90"
          aria-hidden
        >
          ›
        </span>
      </summary>
      <div className="space-y-4 border-t border-line p-3">{children}</div>
    </details>
  );
}

function termsLabel(d: string) {
  return d === "0" ? "On delivery" : `${d} days`;
}

/* ------------------------------------------------------------------ customer */

/** Add a customer, or change one's details. Credit limits change through their own approval. */
export function CustomerSheet({
  open,
  onClose,
  customer,
  onDone,
}: {
  open: boolean;
  onClose: () => void;
  customer?: Customer | null;
  onDone?: () => void;
}) {
  const toast = useToast();
  const router = useRouter();
  const s = useSubmit();
  const editing = !!customer;
  const [name, setName] = useState("");
  const [gstin, setGstin] = useState("");
  const [state, setState] = useState("");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [terms, setTerms] = useState("30");
  const [limit, setLimit] = useState("");
  const [address, setAddress] = useState("");
  const [aliases, setAliases] = useState("");

  useEffect(() => {
    if (!open) return;
    setName(customer?.name ?? "");
    setGstin(customer?.gstin ?? "");
    setState(customer?.state_code ?? "");
    setPhone(customer?.phone ?? "");
    setEmail(customer?.email ?? "");
    setTerms(String(customer?.payment_terms_days ?? 30));
    setLimit("");
    setAddress(customer?.billing_address ?? "");
    setAliases((customer?.aliases ?? []).join(", "));
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, customer?.id]);

  const why = useMemo((): string | null => {
    if (name.trim().length < 2) return "Enter the customer's name";
    if (!editing && gstin && !GSTIN_RE.test(gstin))
      return "A GSTIN has 15 characters, like 27AAAAA0000A1Z5";
    if (!editing && !gstin && !state)
      return "Choose the state, or enter the GSTIN";
    if (phone && !PHONE_RE.test(phone)) return "Check the phone number";
    if (email && !EMAIL_RE.test(email)) return "Check the email address";
    return null;
  }, [name, gstin, state, phone, email, editing]);

  const names = aliases
    .split(",")
    .map((a) => a.trim())
    .filter(Boolean);

  const submit = () =>
    s.run(async () => {
      const common = {
        name: name.trim(),
        ...(email.trim() ? { email: email.trim() } : {}),
        ...(phone.trim() ? { phone: phone.trim() } : {}),
        billing_address: address.trim(),
        payment_terms_days: Number(terms),
        aliases: names,
      };
      const out = editing
        ? await runCommand<Ref>("o2c.update_customer", {
            customer_id: customer!.id,
            ...common,
          })
        : await runCommand<Ref>("o2c.create_customer", {
            ...common,
            ...(gstin ? { gstin } : { state_code: state }),
            ...(toNumber(limit) > 0 ? { credit_limit: limit } : {}),
          });
      const ran = reportOutcome(toast, out, {
        title: editing ? `${name.trim()} updated` : `${name.trim()} added`,
      });
      onDone?.();
      onClose();
      if (ran && !editing && out.result?.id)
        router.push(`/sales/customers/${out.result.id}`);
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={editing ? `Edit ${customer!.name}` : "New customer"}
      footer={
        <Footer
          why={why}
          onClose={onClose}
          busy={s.busy}
          onSubmit={submit}
          label={editing ? "Save" : "Add customer"}
        />
      }
    >
      <div className="space-y-4">
        <Field label="Name" required error={s.errors.name}>
          <input
            className="input"
            maxLength={200}
            placeholder="Mansi Stores"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        {editing ? null : (
          <div className="grid gap-4 sm:grid-cols-2">
            <Field
              label="GSTIN"
              hint="Fills in the state"
              error={s.errors.gstin}
            >
              <input
                className="input uppercase"
                maxLength={15}
                placeholder="Leave empty if unregistered"
                value={gstin}
                onChange={(e) =>
                  setGstin(
                    e.target.value.toUpperCase().replace(/[^0-9A-Z]/g, ""),
                  )
                }
              />
            </Field>
            <Field label="State" required={!gstin} error={s.errors.state_code}>
              <select
                className="input"
                value={gstin.length >= 2 ? gstin.slice(0, 2) : state}
                disabled={gstin.length >= 2}
                onChange={(e) => setState(e.target.value)}
              >
                <option value="">Choose a state</option>
                {Object.entries(GST_STATES).map(([code, label]) => (
                  <option key={code} value={code}>
                    {label}
                  </option>
                ))}
              </select>
            </Field>
          </div>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Phone" error={s.errors.phone}>
            <input
              className="input"
              type="tel"
              maxLength={20}
              placeholder="98200 00000"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
            />
          </Field>
          <Field
            label="Email"
            hint="Invoices and reminders go here"
            error={s.errors.email}
          >
            <input
              className="input"
              type="email"
              maxLength={200}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </Field>
          <Field label="Pays within" error={s.errors.payment_terms_days}>
            <select
              className="input"
              value={TERMS.includes(terms) ? terms : "30"}
              onChange={(e) => setTerms(e.target.value)}
            >
              {TERMS.map((d) => (
                <option key={d} value={d}>
                  {termsLabel(d)}
                </option>
              ))}
            </select>
          </Field>
          {editing ? null : (
            <Field
              label="Credit limit"
              hint="Empty means no credit"
              error={s.errors.credit_limit}
            >
              <NumInput
                value={limit}
                onChange={setLimit}
                places={2}
                label="Credit limit"
                placeholder="0"
              />
            </Field>
          )}
        </div>
        <MoreDetails open={editing && !!(address || aliases)}>
          <Field label="Billing address" error={s.errors.billing_address}>
            <textarea
              className="input"
              rows={3}
              maxLength={1000}
              value={address}
              onChange={(e) => setAddress(e.target.value)}
            />
          </Field>
          <Field
            label="Other names they use"
            hint="Short names or spellings in their emails, separated by commas. Agents use these to match orders."
            error={s.errors.aliases}
          >
            <input
              className="input"
              placeholder="Mansi, M. Stores"
              value={aliases}
              onChange={(e) => setAliases(e.target.value)}
            />
          </Field>
        </MoreDetails>
        {editing ? (
          <p className="text-[12px] text-fg-subtle">
            The credit limit changes from the customer&apos;s page, with a
            finance head&apos;s approval.
          </p>
        ) : null}
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ product */

function suggestCode(name: string): string {
  return name
    .toUpperCase()
    .replace(/[^A-Z0-9 ]/g, "")
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 3)
    .map((w) => (/^\d/.test(w) ? w : w.slice(0, 4)))
    .join("-")
    .slice(0, 20);
}

/** Add a product or service you sell, or change its name, price or GST rate. */
export function ProductSheet({
  open,
  onClose,
  item,
  onDone,
}: {
  open: boolean;
  onClose: () => void;
  item?: Item | null;
  onDone?: () => void;
}) {
  const toast = useToast();
  const s = useSubmit();
  const editing = !!item;
  const [name, setName] = useState("");
  const [sku, setSku] = useState("");
  const [skuTouched, setSkuTouched] = useState(false);
  const [hsn, setHsn] = useState("");
  const [uom, setUom] = useState("NOS");
  const [rate, setRate] = useState("");
  const [gst, setGst] = useState("18");

  useEffect(() => {
    if (!open) return;
    setName(item?.name ?? "");
    setSku(item?.sku ?? "");
    setSkuTouched(!!item);
    setHsn(item?.hsn ?? "");
    setUom(item?.uom ?? "NOS");
    setRate(item ? String(toNumber(item.rate)) : "");
    setGst(item ? String(toNumber(item.gst_rate)) : "18");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, item?.id]);

  const code = skuTouched ? sku : suggestCode(name);

  const why = useMemo((): string | null => {
    if (name.trim().length < 2) return "Enter the product's name";
    if (!editing && !/^[A-Za-z0-9._/-]+$/.test(code))
      return "The code uses letters, digits and - . / only";
    if (!editing && !/^[0-9]{4,8}$/.test(hsn))
      return "The HSN or SAC code is 4 to 8 digits";
    if (rate === "") return "Enter the selling price";
    return null;
  }, [name, code, hsn, rate, editing]);

  const submit = () =>
    s.run(async () => {
      const out = editing
        ? await runCommand<Ref>("o2c.update_item", {
            item_id: item!.id,
            name: name.trim(),
            rate,
            gst_rate: gst,
          })
        : await runCommand<Ref>("o2c.create_item", {
            sku: code,
            name: name.trim(),
            hsn,
            uom,
            rate,
            gst_rate: gst,
          });
      reportOutcome(toast, out, {
        title: editing
          ? `${name.trim()} updated`
          : `${name.trim()} added as ${code}`,
      });
      onDone?.();
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={editing ? `Edit ${item!.name}` : "New product"}
      footer={
        <Footer
          why={why}
          onClose={onClose}
          busy={s.busy}
          onSubmit={submit}
          label={editing ? "Save" : "Add product"}
        />
      }
    >
      <div className="space-y-4">
        <Field
          label="Name"
          required
          hint="As it should read on an invoice"
          error={s.errors.name}
        >
          <input
            className="input"
            maxLength={200}
            placeholder="Assam tea 500 g"
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label="Selling price"
            required
            hint="Before GST, for one unit"
            error={s.errors.rate}
          >
            <NumInput
              value={rate}
              onChange={setRate}
              places={2}
              label="Selling price"
              placeholder="0.00"
            />
          </Field>
          <Field label="GST" error={s.errors.gst_rate}>
            <select
              className="input"
              value={GST_RATES.includes(gst) ? gst : "18"}
              onChange={(e) => setGst(e.target.value)}
            >
              {GST_RATES.map((r) => (
                <option key={r} value={r}>
                  {r === "0" ? "Exempt or nil (0%)" : `${r}%`}
                </option>
              ))}
            </select>
          </Field>
          {editing ? null : (
            <>
              <Field
                label="HSN or SAC code"
                required
                hint="Printed on GST invoices"
                error={s.errors.hsn}
              >
                <input
                  className="input tabular-nums"
                  inputMode="numeric"
                  maxLength={8}
                  placeholder="0902"
                  value={hsn}
                  onChange={(e) => setHsn(e.target.value.replace(/\D/g, ""))}
                />
              </Field>
              <Field label="Sold in" error={s.errors.uom}>
                <select
                  className="input"
                  value={uom}
                  onChange={(e) => setUom(e.target.value)}
                >
                  {UNITS.map(([u, label]) => (
                    <option key={u} value={u}>
                      {label}
                    </option>
                  ))}
                </select>
              </Field>
            </>
          )}
        </div>
        {editing ? (
          <p className="text-[12px] text-fg-subtle">
            Code {item!.sku}, HSN {item!.hsn}. These stay fixed once a product
            is on documents.
          </p>
        ) : (
          <MoreDetails>
            <Field
              label="Product code"
              hint="Short and unique. Suggested from the name."
              error={s.errors.sku}
            >
              <input
                className="input uppercase"
                maxLength={40}
                value={code}
                onChange={(e) => {
                  setSkuTouched(true);
                  setSku(
                    e.target.value.toUpperCase().replace(/[^A-Z0-9._/-]/g, ""),
                  );
                }}
              />
            </Field>
          </MoreDetails>
        )}
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}
