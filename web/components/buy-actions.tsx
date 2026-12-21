"use client";

import { Plus, ShieldAlert, Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import {
  cancelPurchaseBill,
  cancelPurchaseOrder,
  closePurchaseOrder,
  createPurchaseBill,
  createPurchaseOrder,
  createSupplier,
  depositTds,
  getPurchaseOrder,
  getSupplier,
  listGlAccounts,
  listGoodsReceipts,
  listItems,
  listPurchaseOrders,
  listSuppliers,
  listWarehouses,
  payBills,
  receiveGoods,
  recordSupplierPayment,
  setSupplierBank,
  type BillLineIn,
} from "@/lib/api";
import {
  date,
  GST_STATES,
  isoDay,
  money,
  monthLabel,
  qty as fmtQty,
  toNumber,
} from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type {
  PurchaseBillDetail,
  PurchaseBillSummary,
  PurchaseOrderDetail,
  PurchaseOrderLine,
  SupplierDetail,
  SupplierPaymentMode,
  SupplierTdsMonth,
} from "@/lib/types";
import {
  AccountSelect,
  CostCentreSelect,
  reportOutcome,
  useCostCentres,
} from "./books";
import { Note } from "./books-actions";
import {
  billHref,
  buyOff,
  BuyOff,
  modeLabel,
  orderHref,
  supplierHref,
} from "./buy";
import { Footer, NumInput, positive, useSubmit } from "./make-actions";
import { MoreDetails } from "./master-actions";
import { WarehouseSelect } from "./stock";
import { useToast } from "./toast";
import { Field, InlineError, KV, Sheet, Spinner } from "./ui";

const CELL_NUM = "input h-7 text-right font-mono text-[13px] tabular-nums";
const CELL = "input h-7 text-[13px]";
const GST_RATES = ["0", "0.25", "3", "5", "12", "18", "28"];
const TDS_SECTION_RE = /^[0-9]{3}[A-Z]{0,3}$/;
const GSTIN_RE = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;

function Loading() {
  return (
    <div className="flex justify-center py-10">
      <Spinner />
    </div>
  );
}

function Checkbox({
  checked,
  onChange,
  children,
  hint,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  children: ReactNode;
  hint?: ReactNode;
}) {
  return (
    <label className="flex items-start gap-2 text-[13px]">
      <input
        type="checkbox"
        className="mt-0.5 accent-[var(--accent)]"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span>
        {children}
        {hint ? (
          <span className="block text-[12px] text-fg-subtle">{hint}</span>
        ) : null}
      </span>
    </label>
  );
}

/** Suppliers for a picker, loaded while the sheet is open. */
function useSupplierOptions(open: boolean) {
  return useApi(open ? () => listSuppliers() : null, [open]);
}

/* ------------------------------------------------------------------ new supplier */

export function NewSupplierSheet({
  open,
  onClose,
  onDone,
}: {
  open: boolean;
  onClose: () => void;
  onDone?: () => void;
}) {
  const toast = useToast();
  const router = useRouter();
  const s = useSubmit();
  const [name, setName] = useState("");
  const [gstin, setGstin] = useState("");
  const [state, setState] = useState("");
  const [pan, setPan] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [address, setAddress] = useState("");
  const [terms, setTerms] = useState("30");
  const [msme, setMsme] = useState(false);
  const [udyam, setUdyam] = useState("");
  const [tds, setTds] = useState("");

  useEffect(() => {
    if (!open) return;
    setName("");
    setGstin("");
    setState("");
    setPan("");
    setEmail("");
    setPhone("");
    setAddress("");
    setTerms("30");
    setMsme(false);
    setUdyam("");
    setTds("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const why = useMemo((): string | null => {
    if (name.trim().length < 2) return "Enter the supplier's name";
    if (gstin && !GSTIN_RE.test(gstin))
      return "The GSTIN is 15 characters, like 27AAAAA0000A1Z5";
    if (!gstin && !state) return "Choose the state, or enter the GSTIN";
    if (pan && !/^[A-Z]{5}[0-9]{4}[A-Z]$/.test(pan))
      return "The PAN is five letters, four digits, one letter";
    if (terms === "" || Number(terms) > 365)
      return "Payment terms are 0 to 365 days";
    if (udyam && !/^UDYAM-[A-Z]{2}-[0-9]{2}-[0-9]{7}$/.test(udyam))
      return "The Udyam number looks like UDYAM-MH-00-0000000";
    if (tds && !TDS_SECTION_RE.test(tds))
      return "The TDS section looks like 194C";
    return null;
  }, [name, gstin, state, pan, terms, udyam, tds]);

  const submit = () =>
    s.run(async () => {
      const out = await createSupplier({
        name: name.trim(),
        ...(gstin ? { gstin } : { state_code: state }),
        ...(pan && !gstin ? { pan } : {}),
        ...(email.trim() ? { email: email.trim() } : {}),
        ...(phone.trim() ? { phone: phone.trim() } : {}),
        ...(address.trim() ? { address: address.trim() } : {}),
        payment_terms_days: Number(terms),
        msme: msme || !!udyam,
        ...(udyam ? { udyam_no: udyam } : {}),
        ...(tds ? { tds_section: tds } : {}),
      });
      const ran = reportOutcome(toast, out, {
        title: out.result?.code
          ? `${out.result.name} added as ${out.result.code}`
          : "Supplier added",
        body: "Add the bank details from the supplier's page before paying them.",
      });
      onDone?.();
      onClose();
      if (ran && out.result?.id) router.push(supplierHref(out.result.id));
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="New supplier"
      footer={
        <Footer
          why={why}
          onClose={onClose}
          busy={s.busy}
          onSubmit={submit}
          label="Add supplier"
        />
      }
    >
      <div className="space-y-4">
        <Field label="Name" required error={s.errors.name}>
          <input
            className="input"
            maxLength={200}
            placeholder="Mansi Traders"
            value={name}
            onChange={(e) => setName(e.target.value)}
            aria-invalid={!!s.errors.name}
          />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label="GSTIN"
            hint="Sets the state and PAN for you"
            error={s.errors.gstin}
          >
            <input
              className="input font-mono uppercase"
              maxLength={15}
              value={gstin}
              onChange={(e) =>
                setGstin(e.target.value.toUpperCase().replace(/[^0-9A-Z]/g, ""))
              }
              aria-invalid={!!s.errors.gstin}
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
                  {label} ({code})
                </option>
              ))}
            </select>
          </Field>
          <Field
            label="We pay within"
            hint="Days after the bill"
            error={s.errors.payment_terms_days}
          >
            <NumInput
              value={terms}
              onChange={setTerms}
              places={0}
              label="Payment terms in days"
            />
          </Field>
          <Field label="Email" error={s.errors.email}>
            <input
              className="input"
              type="email"
              maxLength={200}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </Field>
          <Field label="Phone" error={s.errors.phone}>
            <input
              className="input"
              type="tel"
              maxLength={20}
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
            />
          </Field>
        </div>
        <Checkbox
          checked={msme || !!udyam}
          onChange={setMsme}
          hint="Their bills must be paid within 45 days. Helmos warns you before that."
        >
          Registered as a micro or small enterprise (MSME)
        </Checkbox>
        {msme || udyam ? (
          <Field label="Udyam registration number" error={s.errors.udyam_no}>
            <input
              className="input uppercase"
              maxLength={22}
              placeholder="UDYAM-MH-00-0000000"
              value={udyam}
              onChange={(e) => setUdyam(e.target.value.toUpperCase().trim())}
            />
          </Field>
        ) : null}
        <MoreDetails>
          <Field label="Address" error={s.errors.address}>
            <textarea
              className="input"
              rows={2}
              maxLength={1000}
              value={address}
              onChange={(e) => setAddress(e.target.value)}
            />
          </Field>
          {gstin ? null : (
            <Field label="PAN" error={s.errors.pan}>
              <input
                className="input font-mono uppercase"
                maxLength={10}
                value={pan}
                onChange={(e) =>
                  setPan(e.target.value.toUpperCase().replace(/[^0-9A-Z]/g, ""))
                }
              />
            </Field>
          )}
          <Field
            label="TDS section"
            hint="Leave empty and Helmos picks it per bill"
            error={s.errors.tds_section}
          >
            <input
              className="input uppercase"
              maxLength={6}
              placeholder="194C"
              value={tds}
              onChange={(e) =>
                setTds(e.target.value.toUpperCase().replace(/[^0-9A-Z]/g, ""))
              }
            />
          </Field>
        </MoreDetails>
        <p className="text-[12px] text-fg-subtle">
          Bank details are added separately, from the supplier&apos;s page, and
          always need a finance head&apos;s approval.
        </p>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ change bank details */

export function SupplierBankSheet({
  open,
  onClose,
  supplier,
  onDone,
}: {
  open: boolean;
  onClose: () => void;
  supplier: SupplierDetail;
  onDone?: () => void;
}) {
  const toast = useToast();
  const s = useSubmit();
  const [bank, setBank] = useState("");
  const [account, setAccount] = useState("");
  const [again, setAgain] = useState("");
  const [ifsc, setIfsc] = useState("");
  const [reason, setReason] = useState("");
  const [how, setHow] = useState("");

  const clear = () => {
    setBank("");
    setAccount("");
    setAgain("");
    setIfsc("");
    setReason("");
    setHow("");
  };

  useEffect(() => {
    if (!open) return;
    clear();
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const close = () => {
    clear();
    onClose();
  };

  const why = useMemo((): string | null => {
    if (bank.trim().length < 2) return "Enter the bank's name";
    if (!/^[0-9]{9,18}$/.test(account))
      return "The account number is 9 to 18 digits";
    if (again !== account) return "The two account numbers differ";
    if (!/^[A-Z]{4}0[A-Z0-9]{6}$/.test(ifsc))
      return "The IFSC is four letters, a zero, then six letters or digits";
    if (reason.trim().length < 5) return "Say why the details are changing";
    if (how.trim().length < 5)
      return "Say how you confirmed them with the supplier";
    return null;
  }, [bank, account, again, ifsc, reason, how]);

  const submit = () =>
    s.run(async () => {
      const out = await setSupplierBank({
        supplier_id: supplier.id,
        bank_name: bank.trim(),
        account_number: account,
        ifsc,
        reason: reason.trim(),
        confirmed_how: how.trim(),
      });
      reportOutcome(toast, out, {
        title: `${supplier.name} is now paid to ${out.result?.now ?? "the new account"}`,
      });
      onDone?.();
      close();
    });

  return (
    <Sheet
      open={open}
      onClose={close}
      title={supplier.paid_to ? "Change bank details" : "Add bank details"}
      footer={
        <Footer
          why={why}
          onClose={close}
          busy={s.busy}
          onSubmit={submit}
          label="Send for approval"
        />
      }
    >
      <div className="space-y-4">
        <Note>
          A change of bank account is the usual shape of payment fraud. This
          always needs a finance head&apos;s approval, and payments to{" "}
          {supplier.name} soon after the change need a second look too.
        </Note>
        {supplier.paid_to ? (
          <div className="rounded-md border border-line px-3 py-3">
            <KV
              rows={[
                [
                  "Paid to now",
                  <span key="p" className="font-mono text-[12px]">
                    {supplier.paid_to}
                  </span>,
                ],
              ]}
            />
          </div>
        ) : null}
        <Field label="Bank" required error={s.errors.bank_name}>
          <input
            className="input"
            maxLength={120}
            value={bank}
            onChange={(e) => setBank(e.target.value)}
            autoComplete="off"
          />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label="Account number"
            required
            error={s.errors.account_number}
          >
            <input
              className="input font-mono"
              inputMode="numeric"
              autoComplete="off"
              maxLength={18}
              value={account}
              onChange={(e) => setAccount(e.target.value.replace(/\D/g, ""))}
            />
          </Field>
          <Field
            label="Account number again"
            required
            error={again && again !== account ? "Does not match" : undefined}
          >
            <input
              className="input font-mono"
              inputMode="numeric"
              autoComplete="off"
              maxLength={18}
              value={again}
              onChange={(e) => setAgain(e.target.value.replace(/\D/g, ""))}
              onPaste={(e) => e.preventDefault()}
              aria-invalid={!!again && again !== account}
            />
          </Field>
        </div>
        <Field label="IFSC" required error={s.errors.ifsc}>
          <input
            className="input font-mono uppercase"
            maxLength={11}
            autoComplete="off"
            value={ifsc}
            onChange={(e) =>
              setIfsc(e.target.value.toUpperCase().replace(/[^0-9A-Z]/g, ""))
            }
          />
        </Field>
        <Field
          label="Reason"
          required
          hint="At least 5 characters. Kept with the supplier's bank history."
          error={s.errors.reason}
        >
          <input
            className="input"
            maxLength={500}
            placeholder="Supplier moved their account to another bank"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </Field>
        <Field
          label="How it was confirmed"
          required
          hint="With the supplier, through a channel you already trust, not the message that asked for the change"
          error={s.errors.confirmed_how}
        >
          <input
            className="input"
            maxLength={300}
            placeholder="Called Eidaan on the number already on file"
            value={how}
            onChange={(e) => setHow(e.target.value)}
          />
        </Field>
        <p className="text-[12px] text-fg-subtle">
          Once saved, the account is only ever shown by its last four digits.
        </p>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ new purchase order */

interface PoLineDraft {
  itemId: string;
  qty: string;
  rate: string;
  description: string;
}
const emptyPoLine = (): PoLineDraft => ({
  itemId: "",
  qty: "",
  rate: "",
  description: "",
});

export function NewPurchaseOrderSheet({
  open,
  onClose,
  supplierId,
}: {
  open: boolean;
  onClose: () => void;
  supplierId?: string;
}) {
  const toast = useToast();
  const router = useRouter();
  const s = useSubmit();
  const suppliers = useSupplierOptions(open);
  const items = useApi(open ? () => listItems() : null, [open]);
  const [supplier, setSupplier] = useState("");
  const [expected, setExpected] = useState("");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<PoLineDraft[]>([emptyPoLine()]);

  useEffect(() => {
    if (!open) return;
    setSupplier(supplierId ?? "");
    setExpected("");
    setNotes("");
    setLines([emptyPoLine()]);
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, supplierId]);

  const activeItems = useMemo(
    () => (items.data ?? []).filter((i) => i.is_active),
    [items.data],
  );
  const byId = useMemo(
    () => new Map(activeItems.map((i) => [i.id, i])),
    [activeItems],
  );
  const used = lines.filter((l) => l.itemId || l.qty || l.rate);
  const subtotal = used.reduce(
    (t, l) => t + (toNumber(l.qty) || 0) * (toNumber(l.rate) || 0),
    0,
  );
  const setLine = (i: number, patch: Partial<PoLineDraft>) =>
    setLines((ls) => ls.map((l, j) => (j === i ? { ...l, ...patch } : l)));

  const why = useMemo((): string | null => {
    if (!supplier) return "Choose the supplier";
    if (!used.length) return "Add at least one line";
    for (const [n, l] of used.entries()) {
      if (!l.itemId) return `Choose the item on line ${n + 1}`;
      if (!positive(l.qty)) return `Enter the quantity on line ${n + 1}`;
      if (!l.rate.trim()) return `Enter the rate on line ${n + 1}`;
    }
    if (expected && expected < isoDay())
      return "The expected date can't be in the past";
    return null;
  }, [supplier, used, expected]);

  const submit = () =>
    s.run(async () => {
      const out = await createPurchaseOrder({
        supplier_id: supplier,
        ...(expected ? { expected_date: expected } : {}),
        ...(notes.trim() ? { notes: notes.trim() } : {}),
        lines: used.map((l) => ({
          item_id: l.itemId,
          qty: l.qty.trim(),
          rate: l.rate.trim(),
          ...(l.description.trim()
            ? { description: l.description.trim() }
            : {}),
        })),
      });
      const ran = reportOutcome(toast, out, {
        title: out.result?.number
          ? `Purchase order ${out.result.number} drafted`
          : "Purchase order drafted",
        body: out.result?.grand_total
          ? `${money(out.result.grand_total)} with GST. Submit it to place it with the supplier.`
          : "Submit it to place it with the supplier.",
      });
      onClose();
      if (ran && out.result?.id) router.push(orderHref(out.result.id));
    });

  const loading = suppliers.loading || items.loading;
  const loadError = suppliers.error ?? items.error;

  return (
    <Sheet
      open={open}
      onClose={onClose}
      width="max-w-3xl"
      title="New purchase order"
      footer={
        <Footer
          why={loading || loadError ? null : why}
          onClose={onClose}
          busy={s.busy}
          disabled={loading || !!loadError}
          onSubmit={submit}
          label="Save draft"
        />
      }
    >
      {loading ? (
        <Loading />
      ) : loadError ? (
        buyOff(loadError) ? (
          <BuyOff />
        ) : (
          <InlineError>{loadError.friendly}</InlineError>
        )
      ) : (
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Supplier" required error={s.errors.supplier_id}>
              <select
                className="input"
                value={supplier}
                onChange={(e) => setSupplier(e.target.value)}
                aria-invalid={!!s.errors.supplier_id}
              >
                <option value="">Choose a supplier</option>
                {(suppliers.data ?? [])
                  .filter((x) => x.is_active || x.id === supplier)
                  .map((x) => (
                    <option key={x.id} value={x.id}>
                      {x.name} ({x.code})
                    </option>
                  ))}
              </select>
            </Field>
            <Field label="Expected by" error={s.errors.expected_date}>
              <input
                className="input"
                type="date"
                min={isoDay()}
                value={expected}
                onChange={(e) => setExpected(e.target.value)}
              />
            </Field>
          </div>

          <div>
            <div className="mb-1.5 flex items-center justify-between">
              <span className="text-[13px] font-medium text-fg-muted">
                Lines<span className="text-accent"> *</span>
              </span>
              {s.errors.lines ? (
                <span className="text-[12px] text-danger">
                  {s.errors.lines}
                </span>
              ) : null}
            </div>
            <div className="overflow-x-auto rounded-md border border-line">
              <table className="table">
                <thead>
                  <tr>
                    <th>Item</th>
                    <th className="num w-28">Qty</th>
                    <th className="num w-32">Rate</th>
                    <th className="num w-32">Amount</th>
                    <th className="w-8" />
                  </tr>
                </thead>
                <tbody>
                  {lines.map((l, i) => {
                    const it = byId.get(l.itemId);
                    const amount =
                      (toNumber(l.qty) || 0) * (toNumber(l.rate) || 0);
                    return (
                      <tr key={i}>
                        <td className="min-w-[240px] py-1.5">
                          <select
                            className={CELL}
                            value={l.itemId}
                            onChange={(e) =>
                              setLine(i, { itemId: e.target.value })
                            }
                            aria-label={`Item on line ${i + 1}`}
                          >
                            <option value="">Choose an item</option>
                            {activeItems.map((x) => (
                              <option key={x.id} value={x.id}>
                                {x.sku} {x.name}
                              </option>
                            ))}
                          </select>
                          <input
                            className={`${CELL} mt-1`}
                            maxLength={300}
                            placeholder={
                              it ? it.name : "Description, if different"
                            }
                            value={l.description}
                            onChange={(e) =>
                              setLine(i, { description: e.target.value })
                            }
                            aria-label={`Description on line ${i + 1}`}
                          />
                        </td>
                        <td className="py-1.5 align-top">
                          <div className="flex items-center gap-1">
                            <NumInput
                              className={CELL_NUM}
                              value={l.qty}
                              onChange={(v) => setLine(i, { qty: v })}
                              label={`Quantity on line ${i + 1}`}
                            />
                            {it ? (
                              <span className="text-[12px] text-fg-subtle">
                                {it.uom}
                              </span>
                            ) : null}
                          </div>
                        </td>
                        <td className="py-1.5 align-top">
                          <NumInput
                            className={CELL_NUM}
                            places={4}
                            value={l.rate}
                            onChange={(v) => setLine(i, { rate: v })}
                            label={`Rate on line ${i + 1}`}
                            placeholder="0.00"
                          />
                          {it ? (
                            <div className="mt-1 text-right text-[11px] text-fg-subtle">
                              GST {it.gst_rate}%
                            </div>
                          ) : null}
                        </td>
                        <td className="num py-1.5 align-top text-fg-muted">
                          {amount ? (
                            money(amount)
                          ) : (
                            <span className="text-fg-subtle">—</span>
                          )}
                        </td>
                        <td className="py-1.5 align-top">
                          <button
                            type="button"
                            onClick={() =>
                              setLines((ls) =>
                                ls.length > 1
                                  ? ls.filter((_, j) => j !== i)
                                  : [emptyPoLine()],
                              )
                            }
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
            <div className="mt-2 flex items-center justify-between">
              <button
                type="button"
                onClick={() => setLines((ls) => [...ls, emptyPoLine()])}
                className="inline-flex items-center gap-1 text-[13px] font-medium text-fg-muted hover:text-fg"
              >
                <Plus className="size-3.5" /> Add line
              </button>
              <span className="text-[13px] text-fg-muted">
                Before GST{" "}
                <span className="num ml-2 text-fg">{money(subtotal)}</span>
              </span>
            </div>
          </div>

          <Field label="Notes" error={s.errors.notes}>
            <textarea
              className="input"
              rows={2}
              maxLength={2000}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
            />
          </Field>
          <p className="text-[12px] text-fg-subtle">
            This saves a draft. GST is worked out from each item&apos;s rate and
            the supplier&apos;s state. Nothing is placed until the order is
            submitted.
          </p>
          <InlineError>{s.formError}</InlineError>
        </div>
      )}
    </Sheet>
  );
}

/* ------------------------------------------------------------------ receive goods */

const leftToReceive = (l: PurchaseOrderLine) =>
  Math.max(0, toNumber(l.qty) - toNumber(l.received_qty));

export function ReceiveGoodsSheet({
  open,
  onClose,
  po,
  onDone,
}: {
  open: boolean;
  onClose: () => void;
  po: PurchaseOrderDetail;
  onDone?: () => void;
}) {
  const toast = useToast();
  const s = useSubmit();
  const warehouses = useApi(open ? () => listWarehouses() : null, [open]);
  const pending = useMemo(
    () => po.lines.filter((l) => l.stocked && leftToReceive(l) > 0),
    [po.lines],
  );
  const [qtys, setQtys] = useState<Record<string, string>>({});
  const [on, setOn] = useState("");
  const [challan, setChallan] = useState("");
  const [warehouse, setWarehouse] = useState("");

  useEffect(() => {
    if (!open) return;
    setQtys(
      Object.fromEntries(pending.map((l) => [l.id, String(leftToReceive(l))])),
    );
    setOn("");
    setChallan("");
    setWarehouse("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, po.id]);

  const chosen = pending.filter((l) => positive(qtys[l.id] ?? ""));
  const value = chosen.reduce(
    (t, l) => t + toNumber(qtys[l.id]) * toNumber(l.rate),
    0,
  );

  const why = useMemo((): string | null => {
    if (!pending.length) return "Nothing is left to receive";
    if (!chosen.length) return "Enter what arrived on at least one line";
    if (on && on > isoDay()) return "The date can't be in the future";
    return null;
  }, [pending, chosen, on]);

  const submit = () =>
    s.run(async () => {
      const out = await receiveGoods({
        po_id: po.id,
        ...(on ? { date: on } : {}),
        ...(warehouse ? { warehouse } : {}),
        ...(challan.trim() ? { supplier_challan: challan.trim() } : {}),
        lines: chosen.map((l) => ({
          po_line_id: l.id,
          qty: qtys[l.id].trim(),
        })),
      });
      reportOutcome(toast, out, {
        title: out.result?.number
          ? `Goods receipt ${out.result.number} recorded`
          : "Goods received",
        body: out.result
          ? `${money(out.result.value)} moved into stock as ${out.result.stock_entry}. It waits as received, not billed, until the supplier's bill clears it.`
          : undefined,
      });
      onDone?.();
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      width="max-w-2xl"
      title={`Receive goods on ${po.number}`}
      footer={
        <Footer
          why={why}
          onClose={onClose}
          busy={s.busy}
          onSubmit={submit}
          label="Receive"
        />
      }
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          Enter what arrived. Stock moves in at the order rate. Lines for
          services or items not kept in stock are billed straight against the
          order.
        </p>
        {pending.length ? (
          <div className="overflow-x-auto rounded-md border border-line">
            <table className="table">
              <thead>
                <tr>
                  <th>Line</th>
                  <th className="num">Ordered</th>
                  <th className="num">Received</th>
                  <th className="num w-32">Arrived now</th>
                </tr>
              </thead>
              <tbody>
                {pending.map((l) => {
                  const v = qtys[l.id] ?? "";
                  const over = toNumber(v) > leftToReceive(l);
                  return (
                    <tr key={l.id}>
                      <td className="max-w-[260px]">
                        <div className="truncate">{l.description}</div>
                        {l.sku ? (
                          <div className="font-mono text-[12px] text-fg-subtle">
                            {l.sku}
                          </div>
                        ) : null}
                      </td>
                      <td className="num text-fg-muted">{fmtQty(l.qty)}</td>
                      <td className="num text-fg-muted">
                        {toNumber(l.received_qty) ? (
                          fmtQty(l.received_qty)
                        ) : (
                          <span className="text-fg-subtle">—</span>
                        )}
                      </td>
                      <td className="py-1.5">
                        <NumInput
                          className={CELL_NUM}
                          value={v}
                          onChange={(x) =>
                            setQtys((q) => ({ ...q, [l.id]: x }))
                          }
                          label={`Arrived now on line ${l.line_no}`}
                          invalid={over}
                        />
                        {over ? (
                          <div className="mt-0.5 text-right text-[11px] text-warn">
                            More than ordered
                          </div>
                        ) : null}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <Note tone="neutral">
            Every stocked line on this order has been received in full.
          </Note>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label="Received on"
            hint="Today if left empty"
            error={s.errors.date}
          >
            <input
              className="input"
              type="date"
              max={isoDay()}
              value={on}
              onChange={(e) => setOn(e.target.value)}
            />
          </Field>
          <Field label="Supplier's challan" error={s.errors.supplier_challan}>
            <input
              className="input"
              maxLength={80}
              value={challan}
              onChange={(e) => setChallan(e.target.value)}
            />
          </Field>
          {warehouses.data && warehouses.data.length > 1 ? (
            <Field
              label="Warehouse"
              hint="The default warehouse if left empty"
              error={s.errors.warehouse}
            >
              <WarehouseSelect
                warehouses={warehouses.data}
                value={warehouse}
                onChange={setWarehouse}
                placeholder="Default warehouse"
                label="Warehouse"
                activeOnly
              />
            </Field>
          ) : null}
        </div>
        {chosen.length ? (
          <div className="flex justify-end text-[13px] text-fg-muted">
            Value at the order rate{" "}
            <span className="num ml-2 text-fg">{money(value)}</span>
          </div>
        ) : null}
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ close or cancel an order */

export type OrderChange = "close" | "cancel";

const ORDER_CHANGE: Record<
  OrderChange,
  {
    title: string;
    button: string;
    body: string;
    done: string;
    placeholder: string;
  }
> = {
  close: {
    title: "Close",
    button: "Close order",
    body: "What has not arrived is no longer expected. Receipts and bills already recorded stay as they are.",
    done: "closed",
    placeholder: "The rest is no longer needed",
  },
  cancel: {
    title: "Cancel",
    button: "Cancel order",
    body: "The order stays on record, marked as cancelled. An order with receipts or bills can only be closed.",
    done: "cancelled",
    placeholder: "Ordered from another supplier",
  },
};

export function OrderReasonSheet({
  open,
  onClose,
  po,
  change,
  onDone,
}: {
  open: boolean;
  onClose: () => void;
  po: PurchaseOrderDetail;
  change: OrderChange;
  onDone?: () => void;
}) {
  const toast = useToast();
  const s = useSubmit();
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (!open) return;
    setReason("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, change]);

  const copy = ORDER_CHANGE[change];
  const why = reason.trim().length < 3 ? "Say why, in a few words" : null;

  const submit = () =>
    s.run(async () => {
      const payload = { po_id: po.id, reason: reason.trim() };
      const out =
        change === "close"
          ? await closePurchaseOrder(payload)
          : await cancelPurchaseOrder(payload);
      reportOutcome(toast, out, { title: `${po.number} ${copy.done}` });
      onDone?.();
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`${copy.title} ${po.number}`}
      footer={
        <Footer
          why={why}
          onClose={onClose}
          busy={s.busy}
          onSubmit={submit}
          label={copy.button}
          variant={change === "cancel" ? "danger" : "primary"}
        />
      }
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">{copy.body}</p>
        <Field
          label="Reason"
          required
          hint="At least 3 characters. Kept on the order."
          error={s.errors.reason}
        >
          <input
            className="input"
            maxLength={500}
            placeholder={copy.placeholder}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            aria-invalid={!!s.errors.reason}
          />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ new bill */

type BillLineKind = "order" | "item" | "expense" | "freight";

interface BillLineDraft {
  kind: BillLineKind;
  include: boolean;
  poLineId: string;
  sku: string;
  account: string;
  /** For a freight line: the goods receipt whose cost it adds to. */
  receiptId: string;
  description: string;
  qty: string;
  rate: string;
  gst: string;
  /** For an expense line: the cost centre the charge lands on. */
  centre?: string;
  /** For an order line: what can still be billed, to compare against. */
  billable?: number;
}

const emptyBillLine = (kind: BillLineKind = "expense"): BillLineDraft => ({
  kind,
  include: true,
  poLineId: "",
  sku: "",
  account: "",
  receiptId: "",
  description: "",
  qty: "1",
  rate: "",
  gst: "18",
});

function orderLines(po: PurchaseOrderDetail): BillLineDraft[] {
  return po.lines.map((l) => {
    const have = l.stocked ? toNumber(l.received_qty) : toNumber(l.qty);
    const billable = Math.max(0, have - toNumber(l.billed_qty));
    return {
      kind: "order" as const,
      include: billable > 0,
      poLineId: l.id,
      sku: l.sku ?? "",
      account: "",
      receiptId: "",
      description: l.description,
      qty: billable > 0 ? String(billable) : "",
      rate: String(toNumber(l.rate)),
      gst: String(toNumber(l.gst_rate)),
      billable,
    };
  });
}

export function NewBillSheet({
  open,
  onClose,
  supplierId,
  poId,
}: {
  open: boolean;
  onClose: () => void;
  supplierId?: string;
  poId?: string;
}) {
  const toast = useToast();
  const router = useRouter();
  const s = useSubmit();
  const suppliers = useSupplierOptions(open);
  const items = useApi(open ? () => listItems() : null, [open]);
  const accounts = useApi(open ? () => listGlAccounts() : null, [open]);
  // Receipts a freight or clearing charge can go onto; missing when stock or orders can't be read.
  const receipts = useApi(open ? () => listGoodsReceipts() : null, [open]);
  const [supplier, setSupplier] = useState("");
  const [invoiceNo, setInvoiceNo] = useState("");
  const [invoiceDate, setInvoiceDate] = useState("");
  const [po, setPo] = useState("");
  const [stated, setStated] = useState("");
  const [rcm, setRcm] = useState(false);
  const [itc, setItc] = useState(true);
  const [tds, setTds] = useState("");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<BillLineDraft[]>([emptyBillLine()]);

  const orders = useApi(
    open && supplier
      ? () => listPurchaseOrders({ supplier_id: supplier })
      : null,
    [open, supplier],
  );
  const order = useApi(open && po ? () => getPurchaseOrder(po) : null, [
    open,
    po,
  ]);

  useEffect(() => {
    if (!open) return;
    setSupplier(supplierId ?? "");
    setPo(poId ?? "");
    setInvoiceNo("");
    setInvoiceDate("");
    setStated("");
    setRcm(false);
    setItc(true);
    setTds("");
    setNotes("");
    setLines([emptyBillLine()]);
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, supplierId, poId]);

  // Choosing an order fills the lines with what can still be billed on it.
  useEffect(() => {
    if (!po) return;
    if (order.data && order.data.id === po) setLines(orderLines(order.data));
  }, [po, order.data]);

  const billableOrders = useMemo(
    () =>
      (orders.data ?? []).filter(
        (o) => o.status !== "draft" && o.status !== "cancelled",
      ),
    [orders.data],
  );
  const expenseAccounts = useMemo(
    () =>
      (accounts.data ?? []).filter(
        (a) =>
          a.is_active &&
          !a.control &&
          (a.type === "expense" || a.type === "asset"),
      ),
    [accounts.data],
  );
  const activeItems = useMemo(
    () => (items.data ?? []).filter((i) => i.is_active),
    [items.data],
  );
  const centres = useCostCentres(open);
  const isExpense = (code: string) =>
    expenseAccounts.some((a) => a.code === code && a.type === "expense");
  const setLine = (i: number, patch: Partial<BillLineDraft>) =>
    setLines((ls) => ls.map((l, j) => (j === i ? { ...l, ...patch } : l)));
  const used = lines.filter(
    (l) =>
      l.include &&
      (l.kind === "order" || l.sku || l.account || l.receiptId || l.rate),
  );
  const taxable = used.reduce(
    (t, l) => t + (toNumber(l.qty) || 0) * (toNumber(l.rate) || 0),
    0,
  );
  const tax = used.reduce(
    (t, l) =>
      t +
      (toNumber(l.qty) || 0) *
        (toNumber(l.rate) || 0) *
        ((toNumber(l.gst) || 0) / 100),
    0,
  );

  const why = useMemo((): string | null => {
    if (!supplier) return "Choose the supplier";
    if (!invoiceNo.trim()) return "Enter the supplier's invoice number";
    if (!invoiceDate) return "Enter the invoice date";
    if (invoiceDate > isoDay())
      return "The invoice date can't be in the future";
    if (po && !order.data) return "Loading the order";
    if (!used.length) return "Add at least one line";
    for (const [n, l] of used.entries()) {
      if (l.kind === "item" && !l.sku)
        return `Choose the item on line ${n + 1}`;
      if (l.kind === "expense" && !l.account)
        return `Choose the account on line ${n + 1}`;
      if (l.kind === "freight" && !l.receiptId)
        return `Choose the goods receipt on line ${n + 1}`;
      if (!positive(l.qty)) return `Enter the quantity on line ${n + 1}`;
      if (!l.rate.trim()) return `Enter the rate on line ${n + 1}`;
    }
    if (tds && tds !== "NONE" && !TDS_SECTION_RE.test(tds))
      return "The TDS section looks like 194C";
    return null;
  }, [supplier, invoiceNo, invoiceDate, po, order.data, used, tds]);

  const toLine = (l: BillLineDraft): BillLineIn => {
    const base = {
      qty: l.qty.trim(),
      rate: l.rate.trim(),
      ...(l.description.trim() ? { description: l.description.trim() } : {}),
    };
    if (l.kind === "order")
      return { po_line_id: l.poLineId, ...base, gst_rate: l.gst };
    if (l.kind === "item") return { sku: l.sku, ...base, gst_rate: l.gst };
    if (l.kind === "freight")
      return { receipt_id: l.receiptId, ...base, gst_rate: l.gst };
    return {
      account: l.account,
      ...base,
      gst_rate: l.gst,
      ...(l.centre && isExpense(l.account) ? { cost_centre: l.centre } : {}),
    };
  };

  const submit = () =>
    s.run(async () => {
      const out = await createPurchaseBill({
        supplier_id: supplier,
        supplier_invoice_no: invoiceNo.trim(),
        supplier_invoice_date: invoiceDate,
        ...(po ? { po_id: po } : {}),
        reverse_charge: rcm,
        itc_eligible: itc,
        ...(tds ? { tds_section: tds === "NONE" ? "none" : tds } : {}),
        ...(stated.trim() ? { stated_total: stated.trim() } : {}),
        ...(notes.trim() ? { notes: notes.trim() } : {}),
        lines: used.map(toLine),
      });
      const r = out.result;
      const ran = reportOutcome(toast, out, {
        title: r?.number ? `Bill ${r.number} drafted` : "Bill drafted",
        body: r
          ? r.exceptions.length
            ? `The three-way match found ${r.exceptions.length} ${r.exceptions.length === 1 ? "exception" : "exceptions"}. Review them before submitting.`
            : `${money(r.payable)} payable by ${date(r.due_date)}. Submit it to post it to the books.`
          : undefined,
      });
      onClose();
      if (ran && r?.id) router.push(billHref(r.id));
    });

  const loading = suppliers.loading || items.loading || accounts.loading;
  const loadError = suppliers.error ?? items.error ?? accounts.error;

  return (
    <Sheet
      open={open}
      onClose={onClose}
      width="max-w-3xl"
      title="New bill"
      footer={
        <Footer
          why={loading || loadError ? null : why}
          onClose={onClose}
          busy={s.busy}
          disabled={loading || !!loadError}
          onSubmit={submit}
          label="Save draft"
        />
      }
    >
      {loading ? (
        <Loading />
      ) : loadError ? (
        buyOff(loadError) ? (
          <BuyOff />
        ) : (
          <InlineError>{loadError.friendly}</InlineError>
        )
      ) : (
        <div className="space-y-4">
          <p className="text-[13px] text-fg-muted">
            Book a supplier&apos;s invoice. Lines against an order are checked
            against what was ordered and received, and the result decides who
            has to approve it. A freight or clearing charge on goods goes into
            what those goods cost.
          </p>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Supplier" required error={s.errors.supplier_id}>
              <select
                className="input"
                value={supplier}
                onChange={(e) => {
                  setSupplier(e.target.value);
                  setPo("");
                  setLines([emptyBillLine()]);
                }}
              >
                <option value="">Choose a supplier</option>
                {(suppliers.data ?? []).map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.name} ({x.code})
                  </option>
                ))}
              </select>
            </Field>
            <Field
              label="Against order"
              hint={
                supplier && !orders.loading && !billableOrders.length
                  ? "No orders to bill for this supplier"
                  : undefined
              }
              error={s.errors.po_id}
            >
              <select
                className="input"
                value={po}
                disabled={!supplier}
                onChange={(e) => {
                  setPo(e.target.value);
                  if (!e.target.value) setLines([emptyBillLine()]);
                }}
              >
                <option value="">No order</option>
                {billableOrders.map((o) => (
                  <option key={o.id} value={o.id}>
                    {o.number} · {date(o.date)} · {money(o.grand_total)}
                  </option>
                ))}
              </select>
            </Field>
            <Field
              label="Supplier's invoice number"
              required
              error={s.errors.supplier_invoice_no}
            >
              <input
                className="input font-mono"
                maxLength={16}
                value={invoiceNo}
                onChange={(e) => setInvoiceNo(e.target.value)}
              />
            </Field>
            <Field
              label="Invoice date"
              required
              error={s.errors.supplier_invoice_date}
            >
              <input
                className="input"
                type="date"
                max={isoDay()}
                value={invoiceDate}
                onChange={(e) => setInvoiceDate(e.target.value)}
              />
            </Field>
          </div>

          <div>
            <div className="mb-1.5 flex items-center justify-between">
              <span className="text-[13px] font-medium text-fg-muted">
                Lines<span className="text-accent"> *</span>
              </span>
              {s.errors.lines ? (
                <span className="text-[12px] text-danger">
                  {s.errors.lines}
                </span>
              ) : null}
            </div>
            {po && order.loading ? (
              <Loading />
            ) : (
              <div className="overflow-x-auto rounded-md border border-line">
                <table className="table">
                  <thead>
                    <tr>
                      <th>{po ? "Order line" : "What"}</th>
                      <th className="num w-24">Qty</th>
                      <th className="num w-28">Rate</th>
                      <th className="w-24">GST</th>
                      <th className="w-8" />
                    </tr>
                  </thead>
                  <tbody>
                    {lines.map((l, i) => {
                      const over =
                        l.kind === "order" &&
                        l.billable !== undefined &&
                        toNumber(l.qty) > l.billable;
                      return (
                        <tr
                          key={i}
                          className={l.include ? undefined : "opacity-50"}
                        >
                          <td className="min-w-[260px] py-1.5">
                            {l.kind === "order" ? (
                              <label className="flex items-start gap-2">
                                <input
                                  type="checkbox"
                                  className="mt-1 accent-[var(--accent)]"
                                  checked={l.include}
                                  onChange={(e) =>
                                    setLine(i, { include: e.target.checked })
                                  }
                                  aria-label={`Bill line ${i + 1}`}
                                />
                                <span className="min-w-0">
                                  <span className="block truncate text-[13px]">
                                    {l.description}
                                  </span>
                                  <span className="block text-[12px] text-fg-subtle">
                                    {l.sku ? (
                                      <span className="font-mono">
                                        {l.sku} ·{" "}
                                      </span>
                                    ) : null}
                                    {fmtQty(l.billable ?? 0)} can be billed
                                  </span>
                                </span>
                              </label>
                            ) : (
                              <div className="space-y-1">
                                <div className="flex gap-1">
                                  <select
                                    className={`${CELL} w-28 shrink-0`}
                                    value={l.kind}
                                    onChange={(e) =>
                                      setLine(i, {
                                        kind: e.target.value as BillLineKind,
                                        sku: "",
                                        account: "",
                                        receiptId: "",
                                      })
                                    }
                                    aria-label={`Kind of line ${i + 1}`}
                                  >
                                    <option value="expense">Expense</option>
                                    <option value="item">Item</option>
                                    {receipts.data?.length ? (
                                      <option value="freight">
                                        Freight on goods
                                      </option>
                                    ) : null}
                                  </select>
                                  {l.kind === "freight" ? (
                                    <select
                                      className={CELL}
                                      value={l.receiptId}
                                      onChange={(e) =>
                                        setLine(i, {
                                          receiptId: e.target.value,
                                        })
                                      }
                                      aria-label={`Goods receipt on line ${i + 1}`}
                                    >
                                      <option value="">
                                        Choose the goods receipt
                                      </option>
                                      {(receipts.data ?? []).map((g) => (
                                        <option key={g.id} value={g.id}>
                                          {g.number} · {g.supplier?.name ?? ""}{" "}
                                          · {date(g.date)} · {money(g.value)}
                                        </option>
                                      ))}
                                    </select>
                                  ) : l.kind === "item" ? (
                                    <select
                                      className={CELL}
                                      value={l.sku}
                                      onChange={(e) => {
                                        const it = activeItems.find(
                                          (x) => x.sku === e.target.value,
                                        );
                                        setLine(i, {
                                          sku: e.target.value,
                                          ...(it
                                            ? {
                                                gst: String(
                                                  toNumber(it.gst_rate),
                                                ),
                                              }
                                            : {}),
                                        });
                                      }}
                                      aria-label={`Item on line ${i + 1}`}
                                    >
                                      <option value="">Choose an item</option>
                                      {activeItems.map((x) => (
                                        <option key={x.id} value={x.sku}>
                                          {x.sku} {x.name}
                                        </option>
                                      ))}
                                    </select>
                                  ) : (
                                    <AccountSelect
                                      className={CELL}
                                      accounts={expenseAccounts}
                                      value={l.account}
                                      onChange={(code) =>
                                        setLine(i, { account: code })
                                      }
                                      label={`Account on line ${i + 1}`}
                                    />
                                  )}
                                </div>
                                {l.kind === "expense" &&
                                centres.length &&
                                isExpense(l.account) ? (
                                  <CostCentreSelect
                                    className={CELL}
                                    centres={centres}
                                    value={l.centre ?? ""}
                                    onChange={(c) => setLine(i, { centre: c })}
                                    label={`Cost centre on line ${i + 1}`}
                                  />
                                ) : null}
                                <input
                                  className={CELL}
                                  maxLength={300}
                                  placeholder="Description"
                                  value={l.description}
                                  onChange={(e) =>
                                    setLine(i, { description: e.target.value })
                                  }
                                  aria-label={`Description on line ${i + 1}`}
                                />
                              </div>
                            )}
                          </td>
                          <td className="py-1.5 align-top">
                            <NumInput
                              className={CELL_NUM}
                              value={l.qty}
                              onChange={(v) => setLine(i, { qty: v })}
                              label={`Quantity on line ${i + 1}`}
                              invalid={over}
                            />
                            {over ? (
                              <div className="mt-0.5 text-right text-[11px] text-warn">
                                Above what can be billed
                              </div>
                            ) : null}
                          </td>
                          <td className="py-1.5 align-top">
                            <NumInput
                              className={CELL_NUM}
                              places={4}
                              value={l.rate}
                              onChange={(v) => setLine(i, { rate: v })}
                              label={`Rate on line ${i + 1}`}
                              placeholder="0.00"
                            />
                          </td>
                          <td className="py-1.5 align-top">
                            <select
                              className={CELL}
                              value={l.gst}
                              onChange={(e) =>
                                setLine(i, { gst: e.target.value })
                              }
                              aria-label={`GST rate on line ${i + 1}`}
                            >
                              {(GST_RATES.includes(l.gst)
                                ? GST_RATES
                                : [l.gst, ...GST_RATES]
                              ).map((r) => (
                                <option key={r} value={r}>
                                  {r}%
                                </option>
                              ))}
                            </select>
                          </td>
                          <td className="py-1.5 align-top">
                            {l.kind === "order" ? null : (
                              <button
                                type="button"
                                onClick={() =>
                                  setLines((ls) =>
                                    ls.filter((x) => x.kind !== "order")
                                      .length > 1 || po
                                      ? ls.filter((_, j) => j !== i)
                                      : [emptyBillLine()],
                                  )
                                }
                                className="rounded p-1 text-fg-subtle hover:bg-bg-hover hover:text-danger"
                                aria-label={`Remove line ${i + 1}`}
                              >
                                <Trash2 className="size-3.5" />
                              </button>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
            <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
              {po ? (
                <span className="text-[12px] text-fg-subtle">
                  Lines not on the order show as an exception in the match.
                </span>
              ) : (
                <button
                  type="button"
                  onClick={() => setLines((ls) => [...ls, emptyBillLine()])}
                  className="inline-flex items-center gap-1 text-[13px] font-medium text-fg-muted hover:text-fg"
                >
                  <Plus className="size-3.5" /> Add line
                </button>
              )}
              <span className="text-[13px] text-fg-muted">
                {money(taxable)} + GST {money(tax)}{" "}
                <span className="num ml-2 text-fg">{money(taxable + tax)}</span>
              </span>
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <Field
              label="Total on the supplier's invoice"
              hint="Checked against the lines; a difference shows in the match"
              error={s.errors.stated_total}
            >
              <NumInput
                value={stated}
                onChange={setStated}
                places={2}
                label="Total on the supplier's invoice"
                placeholder="0.00"
              />
            </Field>
            <Field
              label="TDS section"
              hint="Empty works it out from the supplier; NONE deducts nothing"
              error={s.errors.tds_section}
            >
              <input
                className="input font-mono uppercase"
                maxLength={6}
                placeholder="194C"
                value={tds}
                onChange={(e) =>
                  setTds(e.target.value.toUpperCase().replace(/[^0-9A-Z]/g, ""))
                }
              />
            </Field>
          </div>
          <div className="space-y-2">
            <Checkbox
              checked={itc}
              onChange={setItc}
              hint="Turn off for blocked credits, such as food or personal use"
            >
              GST input credit can be claimed
            </Checkbox>
            <Checkbox
              checked={rcm}
              onChange={setRcm}
              hint="You pay the GST on this supply instead of the supplier"
            >
              Reverse charge
            </Checkbox>
          </div>
          <Field label="Notes" error={s.errors.notes}>
            <textarea
              className="input"
              rows={2}
              maxLength={2000}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
            />
          </Field>
          <p className="text-[12px] text-fg-subtle">
            This saves a draft. Nothing posts until the bill is submitted.
          </p>
          <InlineError>{s.formError}</InlineError>
        </div>
      )}
    </Sheet>
  );
}

/* ------------------------------------------------------------------ cancel a bill */

export function CancelBillSheet({
  open,
  onClose,
  bill,
  onDone,
}: {
  open: boolean;
  onClose: () => void;
  bill: PurchaseBillDetail;
  onDone?: () => void;
}) {
  const toast = useToast();
  const s = useSubmit();
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (!open) return;
    setReason("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const posted = bill.status !== "draft";
  const why = reason.trim().length < 3 ? "Say why, in a few words" : null;

  const submit = () =>
    s.run(async () => {
      const out = await cancelPurchaseBill({
        bill_id: bill.id,
        reason: reason.trim(),
      });
      reportOutcome(toast, out, {
        title: `${bill.number} cancelled`,
        body: out.result?.reversal
          ? `Reversed in the books as ${out.result.reversal}.`
          : undefined,
      });
      onDone?.();
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Cancel ${bill.number}`}
      footer={
        <Footer
          why={why}
          onClose={onClose}
          busy={s.busy}
          onSubmit={submit}
          label="Cancel bill"
          variant="danger"
        />
      }
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          {posted
            ? `Helmos reverses the ${money(bill.grand_total)} posted to the books and frees the order lines to be billed again. The bill stays on record, marked as cancelled.`
            : "This draft has not posted anything. Cancelling keeps it on record, marked as cancelled."}
        </p>
        {posted ? (
          <Note>
            A bill with payments against it, or whose TDS has been paid to the
            government, can&apos;t be cancelled. Raise a debit note instead.
          </Note>
        ) : null}
        <Field
          label="Reason"
          required
          hint="At least 3 characters. Kept in the audit trail."
          error={s.errors.reason}
        >
          <input
            className="input"
            maxLength={500}
            placeholder="Booked twice"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            aria-invalid={!!s.errors.reason}
          />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ record a payment */

const MODES: SupplierPaymentMode[] = [
  "neft",
  "rtgs",
  "imps",
  "upi",
  "cheque",
  "bank",
  "cash",
];

export function RecordSupplierPaymentSheet({
  open,
  onClose,
  supplierId,
  bill,
  onDone,
}: {
  open: boolean;
  onClose: () => void;
  supplierId?: string;
  bill?: PurchaseBillSummary;
  onDone?: () => void;
}) {
  const toast = useToast();
  const s = useSubmit();
  const suppliers = useSupplierOptions(open && !bill);
  const [supplier, setSupplier] = useState("");
  const [amount, setAmount] = useState("");
  const [on, setOn] = useState("");
  const [mode, setMode] = useState<SupplierPaymentMode>("neft");
  const [reference, setReference] = useState("");
  const [advance, setAdvance] = useState(false);
  const chosen = bill?.supplier?.id ?? supplier;
  const detail = useApi(open && chosen ? () => getSupplier(chosen) : null, [
    open,
    chosen,
  ]);

  useEffect(() => {
    if (!open) return;
    setSupplier(supplierId ?? "");
    setAmount(bill ? String(toNumber(bill.outstanding)) : "");
    setOn("");
    setMode("neft");
    setReference("");
    setAdvance(false);
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, supplierId, bill?.id]);

  const d = detail.data;
  const owed = (d?.bills ?? [])
    .filter((b) => b.status === "unpaid" || b.status === "partly_paid")
    .reduce((t, b) => t + toNumber(b.outstanding), 0);

  const why = useMemo((): string | null => {
    if (!chosen) return "Choose the supplier";
    if (!positive(amount)) return "Enter the amount paid";
    if (on && on > isoDay()) return "The date can't be in the future";
    return null;
  }, [chosen, amount, on]);

  const submit = () =>
    s.run(async () => {
      const amt = amount.trim();
      const out = await recordSupplierPayment({
        supplier_id: chosen,
        amount: amt,
        ...(on ? { date: on } : {}),
        mode,
        ...(reference.trim() ? { reference: reference.trim() } : {}),
        ...(bill
          ? {
              allocations: [
                {
                  bill_id: bill.id,
                  amount: String(
                    Math.min(toNumber(amt), toNumber(bill.outstanding)),
                  ),
                },
              ],
            }
          : advance
            ? { on_account: true }
            : {}),
      });
      const r = out.result;
      reportOutcome(toast, out, {
        title: r?.number ? `Payment ${r.number} recorded` : "Payment recorded",
        body: r
          ? `${money(r.allocated)} settled against bills${toNumber(r.unallocated) ? `, ${money(r.unallocated)} kept as an advance` : ""}.`
          : undefined,
      });
      onDone?.();
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={bill ? `Record payment for ${bill.number}` : "Record payment"}
      footer={
        <Footer
          why={why}
          onClose={onClose}
          busy={s.busy}
          onSubmit={submit}
          label="Record payment"
        />
      }
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          Record money already paid to a supplier. Helmos does not move money.{" "}
          {bill
            ? "It settles this bill."
            : advance
              ? "It stays as an advance until you set it against a bill."
              : "It settles open bills, earliest due first."}
        </p>
        {bill ? null : (
          <Field label="Supplier" required error={s.errors.supplier_id}>
            {suppliers.loading ? (
              <Spinner />
            ) : (
              <select
                className="input"
                value={supplier}
                onChange={(e) => setSupplier(e.target.value)}
              >
                <option value="">Choose a supplier</option>
                {(suppliers.data ?? []).map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.name} ({x.code})
                  </option>
                ))}
              </select>
            )}
          </Field>
        )}
        {d ? (
          <div className="rounded-md border border-line px-3 py-3">
            <KV
              rows={[
                ["Supplier", d.name],
                [
                  "Paid to",
                  d.paid_to ? (
                    <span key="p" className="font-mono text-[12px]">
                      {d.paid_to}
                    </span>
                  ) : (
                    <span key="p" className="text-fg-subtle">
                      No bank details on record
                    </span>
                  ),
                ],
                [
                  "Owed now",
                  <span key="o" className="num">
                    {money(owed)}
                  </span>,
                ],
                ...(bill
                  ? ([
                      [
                        "This bill",
                        <span key="b" className="num">
                          {money(bill.outstanding)} outstanding
                        </span>,
                      ],
                    ] as [ReactNode, ReactNode][])
                  : []),
              ]}
            />
          </div>
        ) : detail.loading ? (
          <Spinner />
        ) : null}
        {d?.bank_changed_recently ? (
          <Note>
            {d.name}&apos;s bank details changed{" "}
            {d.bank_changed_days === 0
              ? "today"
              : `${d.bank_changed_days} ${d.bank_changed_days === 1 ? "day" : "days"} ago`}
            . A payment now needs a finance head&apos;s second look.
          </Note>
        ) : null}
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Amount" required error={s.errors.amount}>
            <NumInput
              value={amount}
              onChange={setAmount}
              places={2}
              label="Amount"
              placeholder="0.00"
            />
          </Field>
          <Field
            label="Paid on"
            hint="Today if left empty"
            error={s.errors.date}
          >
            <input
              className="input"
              type="date"
              max={isoDay()}
              value={on}
              onChange={(e) => setOn(e.target.value)}
            />
          </Field>
          <Field label="Mode" error={s.errors.mode}>
            <select
              className="input"
              value={mode}
              onChange={(e) => setMode(e.target.value as SupplierPaymentMode)}
            >
              {MODES.map((m) => (
                <option key={m} value={m}>
                  {modeLabel(m)}
                </option>
              ))}
            </select>
          </Field>
          <Field
            label="Reference"
            hint="UTR or cheque number"
            error={s.errors.reference}
          >
            <input
              className="input font-mono"
              maxLength={80}
              value={reference}
              onChange={(e) => setReference(e.target.value)}
            />
          </Field>
        </div>
        {bill ? null : (
          <Checkbox
            checked={advance}
            onChange={setAdvance}
            hint="Paid before the bill, for example against an order. It sits on the supplier's account until it is set against a bill."
          >
            This is an advance
          </Checkbox>
        )}
        {bill && toNumber(amount) > toNumber(bill.outstanding) ? (
          <Note tone="neutral">
            {money(toNumber(amount) - toNumber(bill.outstanding))} more than
            this bill is kept as an advance to the supplier.
          </Note>
        ) : null}
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ pay due bills */

const RUN_MODES: Exclude<SupplierPaymentMode, "cash">[] = [
  "neft",
  "rtgs",
  "imps",
  "upi",
  "cheque",
  "bank",
];

export function PayBillsSheet({
  open,
  onClose,
  bills,
  onDone,
}: {
  open: boolean;
  onClose: () => void;
  bills: PurchaseBillSummary[];
  onDone?: () => void;
}) {
  const toast = useToast();
  const s = useSubmit();
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [on, setOn] = useState("");
  const [mode, setMode] =
    useState<Exclude<SupplierPaymentMode, "cash">>("neft");
  const [reference, setReference] = useState("");

  useEffect(() => {
    if (!open) return;
    setPicked(new Set(bills.map((b) => b.id)));
    setOn("");
    setMode("neft");
    setReference("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const chosen = bills.filter((b) => picked.has(b.id));
  const total = chosen.reduce((t, b) => t + toNumber(b.outstanding), 0);
  const suppliers = new Set(chosen.map((b) => b.supplier?.id)).size;
  const toggle = (id: string) =>
    setPicked((p) => {
      const n = new Set(p);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });

  const why = !chosen.length
    ? "Choose at least one bill"
    : on && on > isoDay()
      ? "The date can't be in the future"
      : null;

  const submit = () =>
    s.run(async () => {
      const out = await payBills({
        bill_ids: chosen.map((b) => b.id),
        ...(on ? { date: on } : {}),
        mode,
        ...(reference.trim() ? { reference: reference.trim() } : {}),
      });
      const r = out.result;
      reportOutcome(toast, out, {
        title: r
          ? `${money(r.total)} recorded as paid`
          : "Payment run recorded",
        body: r
          ? `${r.payments.length} ${r.payments.length === 1 ? "payment" : "payments"}: ${r.payments.map((p) => p.supplier).join(", ")}.`
          : undefined,
      });
      onDone?.();
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      width="max-w-2xl"
      title="Pay due bills"
      footer={
        <Footer
          why={why}
          onClose={onClose}
          busy={s.busy}
          onSubmit={submit}
          label={chosen.length ? `Pay ${money(total)}` : "Pay"}
        />
      }
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          Each bill is paid in full, one payment per supplier, into the bank
          account on the supplier master. Helmos records the run; send the money
          from your bank.
        </p>
        {bills.length ? (
          <div className="overflow-x-auto rounded-md border border-line">
            <table className="table">
              <thead>
                <tr>
                  <th className="w-8" />
                  <th>Bill</th>
                  <th>Supplier</th>
                  <th>Due</th>
                  <th className="num">Outstanding</th>
                </tr>
              </thead>
              <tbody>
                {bills.map((b) => (
                  <tr
                    key={b.id}
                    className={picked.has(b.id) ? undefined : "opacity-50"}
                  >
                    <td>
                      <input
                        type="checkbox"
                        className="accent-[var(--accent)]"
                        checked={picked.has(b.id)}
                        onChange={() => toggle(b.id)}
                        aria-label={`Pay ${b.number}`}
                      />
                    </td>
                    <td className="whitespace-nowrap">
                      <div className="font-medium">{b.number}</div>
                      <div className="font-mono text-[12px] text-fg-subtle">
                        {b.supplier_invoice_no}
                      </div>
                    </td>
                    <td className="max-w-[200px] truncate">
                      {b.supplier?.name ?? "—"}
                    </td>
                    <td
                      className={
                        b.overdue_days > 0
                          ? "whitespace-nowrap text-danger"
                          : "whitespace-nowrap text-fg-muted"
                      }
                    >
                      {date(b.due_date)}
                    </td>
                    <td className="num">{money(b.outstanding)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Note tone="neutral">No bills fall due in the next few days.</Note>
        )}
        {chosen.length ? (
          <div className="flex justify-end text-[13px] text-fg-muted">
            {suppliers} {suppliers === 1 ? "supplier" : "suppliers"}{" "}
            <span className="num ml-3 text-fg">{money(total)}</span>
          </div>
        ) : null}
        <div className="grid gap-4 sm:grid-cols-3">
          <Field
            label="Paid on"
            hint="Today if left empty"
            error={s.errors.date}
          >
            <input
              className="input"
              type="date"
              max={isoDay()}
              value={on}
              onChange={(e) => setOn(e.target.value)}
            />
          </Field>
          <Field label="Mode" error={s.errors.mode}>
            <select
              className="input"
              value={mode}
              onChange={(e) =>
                setMode(e.target.value as Exclude<SupplierPaymentMode, "cash">)
              }
            >
              {RUN_MODES.map((m) => (
                <option key={m} value={m}>
                  {modeLabel(m)}
                </option>
              ))}
            </select>
          </Field>
          <Field
            label="Reference"
            hint="Left empty, the invoice numbers"
            error={s.errors.reference}
          >
            <input
              className="input font-mono"
              maxLength={60}
              value={reference}
              onChange={(e) => setReference(e.target.value)}
            />
          </Field>
        </div>
        <p className="flex items-start gap-1.5 text-[12px] text-fg-subtle">
          <ShieldAlert className="mt-0.5 size-3.5 shrink-0" />
          Large runs, and payments to a supplier whose bank details changed
          recently, can need a finance head first.
        </p>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ deposit TDS */

const TDS_MODES = ["bank", "neft", "rtgs", "imps", "upi"] as const;

export function DepositTdsSheet({
  open,
  onClose,
  month,
  onDone,
}: {
  open: boolean;
  onClose: () => void;
  month: SupplierTdsMonth | null;
  onDone?: () => void;
}) {
  const toast = useToast();
  const s = useSubmit();
  const [challan, setChallan] = useState("");
  const [on, setOn] = useState("");
  const [mode, setMode] = useState<(typeof TDS_MODES)[number]>("bank");

  useEffect(() => {
    if (!open) return;
    setChallan("");
    setOn("");
    setMode("bank");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, month?.period]);

  if (!month) return null;
  const why =
    challan.trim().length < 5
      ? "Enter the challan number"
      : on && on > isoDay()
        ? "The date can't be in the future"
        : null;

  const submit = () =>
    s.run(async () => {
      const out = await depositTds({
        period: month.period,
        challan: challan.trim(),
        mode,
        ...(on ? { date: on } : {}),
      });
      const r = out.result;
      reportOutcome(toast, out, {
        title: r
          ? `${money(r.amount)} of TDS for ${monthLabel(month.period)} recorded as paid`
          : "TDS deposit recorded",
        body: r
          ? `${r.bills} ${r.bills === 1 ? "bill" : "bills"}. ${r.late ? `Paid after the due date of ${date(r.due)}; interest may apply.` : "Paid on time."}`
          : undefined,
      });
      onDone?.();
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Pay TDS for ${monthLabel(month.period)}`}
      footer={
        <Footer
          why={why}
          onClose={onClose}
          busy={s.busy}
          onSubmit={submit}
          label="Record deposit"
        />
      }
    >
      <div className="space-y-4">
        <div className="rounded-md border border-line px-3 py-3">
          <KV
            rows={[
              [
                "Deducted",
                <span key="d" className="num">
                  {money(month.deducted)}
                </span>,
              ],
              [
                "To pay",
                <span key="u" className="num font-medium">
                  {money(month.unpaid)}
                </span>,
              ],
              [
                "Due by",
                <span
                  key="due"
                  className={month.late ? "text-danger" : undefined}
                >
                  {date(month.due)}
                </span>,
              ],
              [
                "By section",
                <span key="s" className="font-mono text-[12px]">
                  {Object.entries(month.by_section)
                    .map(([k, v]) => `${k} ${money(v)}`)
                    .join(", ")}
                </span>,
              ],
            ]}
          />
        </div>
        {month.late ? (
          <Note>
            This month is past its due date. Interest runs from the date of
            deduction until it is paid.
          </Note>
        ) : null}
        <p className="text-[13px] text-fg-muted">
          Pay the challan on the income tax portal first, then record it here
          with the challan number. Helmos posts it against the TDS payable
          account.
        </p>
        <Field
          label="Challan number"
          required
          hint="The CIN or challan serial number"
          error={s.errors.challan}
        >
          <input
            className="input font-mono"
            maxLength={40}
            value={challan}
            onChange={(e) => setChallan(e.target.value)}
          />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label="Paid on"
            hint="Today if left empty"
            error={s.errors.date}
          >
            <input
              className="input"
              type="date"
              max={isoDay()}
              value={on}
              onChange={(e) => setOn(e.target.value)}
            />
          </Field>
          <Field label="Mode" error={s.errors.mode}>
            <select
              className="input"
              value={mode}
              onChange={(e) =>
                setMode(e.target.value as (typeof TDS_MODES)[number])
              }
            >
              {TDS_MODES.map((m) => (
                <option key={m} value={m}>
                  {modeLabel(m)}
                </option>
              ))}
            </select>
          </Field>
        </div>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}
