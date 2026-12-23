"use client";

import { FileJson } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import {
  ApiError,
  cancelEInvoice,
  generateCreditNoteIrn,
  generateIrn,
  getEInvoice,
  importGstr2b,
  listInward,
  markReturnFiled,
  prepareCreditNoteEInvoice,
  prepareEInvoice,
  recordInwardInvoice,
  resolve2bLine,
} from "@/lib/api";
import { addDays, date, dateTime, GST_STATES, isoDay, money, monthEnd, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { EInvoiceKind, Gstr2bLine, GstReturnKind, IrnCancelReason } from "@/lib/types";
import { reportOutcome } from "./books";
import { Note } from "./books-actions";
import { CANCEL_REASONS, Gstin, periodLabel, RETURN_LABEL, TwoBBadge } from "./gst";
import { useToast } from "./toast";
import { Button, Field, InlineError, KV, Sheet, Spinner } from "./ui";

/** Shared submit state for the GST forms. */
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
  return { busy, errors, setErrors, formError, reset, run };
}

const money2 = (v: string) => v.replace(/[^0-9.]/g, "");

/* ------------------------------------------------------------------ prepare an e-invoice */

/** Build and check the e-invoice JSON. Nothing is sent, so it runs straight away. */
export function usePrepareEInvoice(onDone?: () => void) {
  const toast = useToast();
  const [busyId, setBusyId] = useState<string | null>(null);
  const prepare = async (invoiceId: string, number: string, kind?: EInvoiceKind) => {
    setBusyId(invoiceId);
    try {
      const out = kind === "credit_note" ? await prepareCreditNoteEInvoice(invoiceId) : await prepareEInvoice(invoiceId);
      if (out.status === "pending_approval") reportOutcome(toast, out, { title: "" });
      else if (out.result.status === "invalid") {
        toast.show({
          tone: "error",
          title: `The e-invoice for ${number} has problems`,
          body: (out.result.errors ?? []).join(" ") || "Open it to see what to fix.",
          href: `/gst/einvoices/${invoiceId}`,
          hrefLabel: "Open the e-invoice",
        });
      } else {
        toast.ok(`The e-invoice for ${number} is ready`, "It passed the checks. Report it to the IRP to get an IRN.");
      }
      onDone?.();
    } catch (err) {
      toast.error(`Couldn't prepare the e-invoice for ${number}`, err instanceof ApiError ? err.friendly : String(err));
    } finally {
      setBusyId(null);
    }
  };
  return { prepare, busyId };
}

/* ------------------------------------------------------------------ report to the IRP */

export function ReportIrnSheet({
  open,
  onClose,
  invoice,
  mode,
  onDone,
}: {
  open: boolean;
  onClose: () => void;
  invoice: { invoice_id: string; number: string; customer: string | null; grand_total: string; date: string; report_by?: string | null; kind?: EInvoiceKind };
  mode: string;
  onDone?: () => void;
}) {
  const toast = useToast();
  const s = useSubmit();
  const isNote = invoice.kind === "credit_note";

  useEffect(() => {
    if (open) s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const submit = () =>
    s.run(async () => {
      const out = isNote ? await generateCreditNoteIrn(invoice.invoice_id) : await generateIrn(invoice.invoice_id);
      onDone?.();
      reportOutcome(toast, out, {
        title: `${invoice.number} has its e-invoice number`,
        body: out.result?.irn
          ? `Received${out.result.mode === "sandbox" ? " from the test portal, for practice" : ""}${out.result.ack_no ? `, acknowledgement ${out.result.ack_no}` : ""}.`
          : undefined,
        href: `/gst/einvoices/${invoice.invoice_id}`,
        hrefLabel: "Open the e-invoice",
      });
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`E-invoice number for ${invoice.number}`}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={s.busy} onClick={submit} data-autofocus data-tour-for="einvoice">
            Get the number
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          Helmos checks the {isNote ? "credit note" : "invoice"} and sends it to the government&apos;s e-invoice portal. The portal sends back a number, called an IRN, and a QR code to print on it.
        </p>
        <KV
          rows={[
            ["Customer", invoice.customer ?? "—"],
            [isNote ? "Note date" : "Invoice date", date(invoice.date)],
            ["Total", <span key="t" className="num">{money(invoice.grand_total)}</span>],
            ...(invoice.report_by ? ([["Report by", date(invoice.report_by)]] as [string, string][]) : []),
          ]}
        />
        {mode === "sandbox" ? <Note tone="neutral">This is a test portal. The number is for practice, and nothing reaches the government.</Note> : null}
        {isNote ? (
          <Note>A posted credit note is not cancelled, so its IRN stays. A wrong note is corrected with a debit note.</Note>
        ) : (
          <Note>You can cancel the number within 24 hours. After that, a mistake is put right with a credit note.</Note>
        )}
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ cancel an IRN */

export function CancelIrnSheet({ open, onClose, invoiceId, number, onDone }: { open: boolean; onClose: () => void; invoiceId: string; number: string; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const detail = useApi(open ? () => getEInvoice(invoiceId) : null, [open, invoiceId]);
  const [reason, setReason] = useState<IrnCancelReason>("data_entry_mistake");
  const [remark, setRemark] = useState("");

  useEffect(() => {
    if (!open) return;
    setReason("data_entry_mistake");
    setRemark("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const d = detail.data;
  const until = d?.cancel_until ? new Date(d.cancel_until) : null;
  const closed = !!until && until.getTime() < Date.now();
  const ok = remark.trim().length >= 3 && !closed && d?.status === "generated";

  const submit = () =>
    s.run(async () => {
      const out = await cancelEInvoice({ invoice_id: invoiceId, reason, remark: remark.trim() });
      onDone?.();
      reportOutcome(toast, out, { title: `The IRN of ${number} is cancelled`, body: "The invoice itself is unchanged. Cancel or credit it from its own page if needed." });
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Cancel the IRN of ${number}`}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Keep it
          </Button>
          <Button variant="danger" loading={s.busy} disabled={!ok} onClick={submit}>
            Cancel IRN
          </Button>
        </>
      }
    >
      {detail.loading && !d ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : detail.error ? (
        <InlineError>{detail.error.friendly}</InlineError>
      ) : (
        <div className="space-y-4">
          <p className="text-[13px] text-fg-muted">The portal marks the IRN as cancelled. The same invoice number cannot be reported again.</p>
          {d?.irn ? (
            <KV
              rows={[
                ["IRN", <span key="irn" className="font-mono text-[12px] break-all">{d.irn}</span>],
                ["Reported", dateTime(d.ack_at)],
                ["Cancel by", until ? dateTime(d.cancel_until) : "—"],
              ]}
            />
          ) : null}
          {closed ? <Note>The 24 hour window to cancel this IRN has closed. Issue a credit note against the invoice instead.</Note> : null}
          <Field label="Reason" required error={s.errors.reason}>
            <select className="input" value={reason} onChange={(e) => setReason(e.target.value as IrnCancelReason)} disabled={closed}>
              {CANCEL_REASONS.map((r) => (
                <option key={r.value} value={r.value}>
                  {r.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Remark" required error={s.errors.remark} hint="Sent to the portal with the cancellation. 3 to 100 characters.">
            <input className="input" maxLength={100} value={remark} onChange={(e) => setRemark(e.target.value)} disabled={closed} aria-invalid={!!s.errors.remark} placeholder="Wrong buyer GSTIN on the invoice" />
          </Field>
          <InlineError>{s.formError}</InlineError>
        </div>
      )}
    </Sheet>
  );
}

/* ------------------------------------------------------------------ record a supplier invoice */

const GSTIN_RE = /^[0-9]{2}[A-Z0-9]{13}$/;
const RATES = ["0", "5", "12", "18", "28", "40"];

function round2(n: number): string {
  return (Math.round(n * 100) / 100).toFixed(2);
}

export function RecordInwardSheet({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [gstin, setGstin] = useState("");
  const [name, setName] = useState("");
  const [number, setNumber] = useState("");
  const [day, setDay] = useState("");
  const [pos, setPos] = useState("");
  const [interState, setInterState] = useState(false);
  const [rate, setRate] = useState("18");
  const [taxable, setTaxable] = useState("");
  const [igst, setIgst] = useState("");
  const [cgst, setCgst] = useState("");
  const [sgst, setSgst] = useState("");
  const [cess, setCess] = useState("");
  const [reverseCharge, setReverseCharge] = useState(false);
  const [itcEligible, setItcEligible] = useState(true);
  const [reference, setReference] = useState("");
  const [notes, setNotes] = useState("");

  useEffect(() => {
    if (!open) return;
    setGstin("");
    setName("");
    setNumber("");
    setDay("");
    setPos("");
    setInterState(false);
    setRate("18");
    setTaxable("");
    setIgst("");
    setCgst("");
    setSgst("");
    setCess("");
    setReverseCharge(false);
    setItcEligible(true);
    setReference("");
    setNotes("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  // With a place of supply picked, the tax type follows from the supplier's state.
  useEffect(() => {
    if (pos && GSTIN_RE.test(gstin)) setInterState(gstin.slice(0, 2) !== pos);
  }, [pos, gstin]);

  // A rate fills in the tax; the amounts stay editable for rounding on the supplier's invoice.
  useEffect(() => {
    if (!rate) return;
    const t = toNumber(taxable);
    if (!Number.isFinite(t) || t <= 0) return;
    const tax = (t * toNumber(rate)) / 100;
    if (interState) {
      setIgst(round2(tax));
      setCgst("");
      setSgst("");
    } else {
      const half = round2(tax / 2);
      setIgst("");
      setCgst(half);
      setSgst(half);
    }
  }, [rate, taxable, interState]);

  const total = [taxable, igst, cgst, sgst, cess].reduce((acc, v) => acc + (toNumber(v) || 0), 0);
  const tax = [igst, cgst, sgst, cess].reduce((acc, v) => acc + (toNumber(v) || 0), 0);

  const submit = () => {
    const e: Record<string, string> = {};
    if (!GSTIN_RE.test(gstin)) e.supplier_gstin = "Enter the supplier's 15 character GSTIN";
    if (name.trim().length < 2) e.supplier_name = "Enter the supplier's name";
    if (!number.trim()) e.number = "Enter the invoice number";
    if (!day) e.date = "Enter the invoice date";
    if (!(toNumber(taxable) > 0)) e.taxable = "Enter a taxable value above zero";
    if (!interState && Math.abs((toNumber(cgst) || 0) - (toNumber(sgst) || 0)) > 0.01) e.sgst = "CGST and SGST should be equal";
    if (Object.keys(e).length) {
      s.setErrors(e);
      return;
    }
    return s.run(async () => {
      const out = await recordInwardInvoice({
        supplier_gstin: gstin,
        supplier_name: name.trim(),
        number: number.trim(),
        date: day,
        place_of_supply: pos || null,
        taxable,
        igst: interState ? igst || "0" : "0",
        cgst: interState ? "0" : cgst || "0",
        sgst: interState ? "0" : sgst || "0",
        cess: cess || "0",
        reverse_charge: reverseCharge,
        itc_eligible: itcEligible,
        reference: reference.trim(),
        notes: notes.trim(),
      });
      onDone?.();
      reportOutcome(toast, out, {
        title: `${name.trim()} invoice ${number.trim()} added`,
        body: `${money(out.result?.total ?? total)} is in the purchase register. GSTR-2B is matched against it when the statement is imported.`,
      });
      onClose();
    });
  };

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="Record supplier invoice"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={s.busy} onClick={submit}>
            Add to register
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">A supplier&apos;s tax invoice, as printed. The purchase register is what GSTR-2B is checked against.</p>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Supplier GSTIN" required error={s.errors.supplier_gstin}>
            <input
              className="input font-mono uppercase"
              maxLength={15}
              value={gstin}
              onChange={(e) => setGstin(e.target.value.toUpperCase().replace(/[^0-9A-Z]/g, ""))}
              aria-invalid={!!s.errors.supplier_gstin}
              spellCheck={false}
            />
          </Field>
          <Field label="Supplier name" required error={s.errors.supplier_name}>
            <input className="input" maxLength={200} value={name} onChange={(e) => setName(e.target.value)} aria-invalid={!!s.errors.supplier_name} />
          </Field>
          <Field label="Invoice number" required error={s.errors.number}>
            <input className="input" maxLength={40} value={number} onChange={(e) => setNumber(e.target.value)} aria-invalid={!!s.errors.number} />
          </Field>
          <Field label="Invoice date" required error={s.errors.date}>
            <input className="input" type="date" max={isoDay()} value={day} onChange={(e) => setDay(e.target.value)} aria-invalid={!!s.errors.date} />
          </Field>
          <Field label="Place of supply" hint="This company's state if left empty" error={s.errors.place_of_supply}>
            <select className="input" value={pos} onChange={(e) => setPos(e.target.value)}>
              <option value="">This company&apos;s state</option>
              {Object.entries(GST_STATES).map(([code, state]) => (
                <option key={code} value={code}>
                  {code} {state}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Tax type">
            <div className="grid h-9 grid-cols-2 gap-1 rounded-lg bg-bg-muted p-0.5">
              {[
                { v: false, label: "CGST and SGST" },
                { v: true, label: "IGST" },
              ].map((o) => (
                <button
                  key={o.label}
                  type="button"
                  onClick={() => setInterState(o.v)}
                  className={
                    interState === o.v ? "rounded-md bg-bg text-[13px] font-medium text-fg shadow-sm" : "rounded-md text-[13px] text-fg-muted hover:text-fg"
                  }
                  aria-pressed={interState === o.v}
                >
                  {o.label}
                </button>
              ))}
            </div>
          </Field>
          <Field label="Taxable value (₹)" required error={s.errors.taxable}>
            <input className="input text-right tabular-nums" inputMode="decimal" value={taxable} onChange={(e) => setTaxable(money2(e.target.value))} aria-invalid={!!s.errors.taxable} />
          </Field>
          <Field label="GST rate" hint="Fills in the tax. Edit the amounts to match the invoice.">
            <select className="input" value={rate} onChange={(e) => setRate(e.target.value)}>
              <option value="">Enter tax by hand</option>
              {RATES.map((r) => (
                <option key={r} value={r}>
                  {r}%
                </option>
              ))}
            </select>
          </Field>
          {interState ? (
            <Field label="IGST (₹)" error={s.errors.igst}>
              <input className="input text-right tabular-nums" inputMode="decimal" value={igst} onChange={(e) => setIgst(money2(e.target.value))} />
            </Field>
          ) : (
            <>
              <Field label="CGST (₹)" error={s.errors.cgst}>
                <input className="input text-right tabular-nums" inputMode="decimal" value={cgst} onChange={(e) => setCgst(money2(e.target.value))} />
              </Field>
              <Field label="SGST (₹)" error={s.errors.sgst}>
                <input className="input text-right tabular-nums" inputMode="decimal" value={sgst} onChange={(e) => setSgst(money2(e.target.value))} aria-invalid={!!s.errors.sgst} />
              </Field>
            </>
          )}
          <Field label="Cess (₹)" error={s.errors.cess}>
            <input className="input text-right tabular-nums" inputMode="decimal" value={cess} onChange={(e) => setCess(money2(e.target.value))} />
          </Field>
        </div>

        <div className="flex items-baseline justify-between rounded-md border border-line px-3 py-2 text-[13px]">
          <span className="text-fg-muted">
            Tax <span className="num ml-1 text-fg">{money(tax)}</span>
          </span>
          <span className="font-medium">
            Invoice total <span className="num ml-1">{money(total)}</span>
          </span>
        </div>

        <div className="space-y-2 text-[13px]">
          <label className="flex items-start gap-2">
            <input type="checkbox" className="mt-0.5" checked={itcEligible} onChange={(e) => setItcEligible(e.target.checked)} />
            <span>
              Input tax credit can be claimed
              <span className="block text-[12px] text-fg-subtle">Untick for blocked credit, such as food or personal use.</span>
            </span>
          </label>
          <label className="flex items-start gap-2">
            <input type="checkbox" className="mt-0.5" checked={reverseCharge} onChange={(e) => setReverseCharge(e.target.checked)} />
            <span>
              Reverse charge
              <span className="block text-[12px] text-fg-subtle">This company pays the tax instead of the supplier.</span>
            </span>
          </label>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Reference" hint="PO or GRN number" error={s.errors.reference}>
            <input className="input" maxLength={80} value={reference} onChange={(e) => setReference(e.target.value)} />
          </Field>
          <Field label="Notes" error={s.errors.notes}>
            <input className="input" maxLength={1000} value={notes} onChange={(e) => setNotes(e.target.value)} />
          </Field>
        </div>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ import a 2B file */

interface Parsed2b {
  data: Record<string, unknown>;
  fileName: string;
  period: string | null;
  gstin: string;
  suppliers: number;
  invoices: number;
}

/** What the file holds, read the way the server reads it, so the person can check before importing. */
function peek2b(raw: unknown, fileName: string): Parsed2b {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("This file is not a GSTR-2B statement.");
  const obj = raw as Record<string, unknown>;
  const d = (obj.data && typeof obj.data === "object" ? obj.data : obj) as Record<string, unknown>;
  const prd = String(d.rtnprd ?? "");
  const period = /^\d{6}$/.test(prd) ? `${prd.slice(2)}-${prd.slice(0, 2)}` : null;
  const docdata = (d.docdata && typeof d.docdata === "object" ? d.docdata : {}) as Record<string, unknown>;
  const b2b = Array.isArray(docdata.b2b) ? (docdata.b2b as Record<string, unknown>[]) : [];
  const invoices = b2b.reduce((n, s) => n + (Array.isArray(s.inv) ? s.inv.length : 0), 0);
  return { data: obj, fileName, period, gstin: String(d.gstin ?? ""), suppliers: b2b.length, invoices };
}

const MAX_2B_BYTES = 20 * 1024 * 1024;

export function ImportGstr2bSheet({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone?: (period: string) => void }) {
  const toast = useToast();
  const router = useRouter();
  const s = useSubmit();
  const input = useRef<HTMLInputElement>(null);
  const [parsed, setParsed] = useState<Parsed2b | null>(null);
  const [readError, setReadError] = useState<string | null>(null);
  const [reading, setReading] = useState(false);

  useEffect(() => {
    if (!open) return;
    setParsed(null);
    setReadError(null);
    setReading(false);
    if (input.current) input.current.value = "";
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const onFile = async (file: File | undefined) => {
    setParsed(null);
    setReadError(null);
    if (!file) return;
    if (file.size > MAX_2B_BYTES) {
      setReadError("This file is larger than 20 MB. Download the 2B for one month at a time.");
      return;
    }
    setReading(true);
    try {
      const text = await file.text();
      let raw: unknown;
      try {
        raw = JSON.parse(text);
      } catch {
        throw new Error("This file is not valid JSON. Download the 2B from the GST portal as JSON, not Excel or PDF.");
      }
      setParsed(peek2b(raw, file.name));
    } catch (e) {
      setReadError(e instanceof Error ? e.message : String(e));
    } finally {
      setReading(false);
    }
  };

  const submit = () =>
    s.run(async () => {
      if (!parsed) return;
      const out = await importGstr2b({ data: parsed.data, file_name: parsed.fileName.slice(0, 200) });
      const period = out.result?.number ?? parsed.period ?? "";
      const done = reportOutcome(toast, out, {
        title: `GSTR-2B for ${periodLabel(period)} imported`,
        body: out.result?.lines !== undefined ? `${out.result.lines.toLocaleString("en-IN")} invoice${out.result.lines === 1 ? "" : "s"} matched against the purchase register.` : undefined,
      });
      onClose();
      if (done && period) {
        onDone?.(period);
        router.push(`/gst/gstr2b/${period}`);
      }
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="Import GSTR-2B"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={s.busy} disabled={!parsed} onClick={submit}>
            Import and match
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          Download GSTR-2B as JSON from the GST portal (Returns, GSTR-2B, Download) and choose the file here. Helmos matches every supplier invoice in it against the purchase register.
        </p>
        <Field label="2B file" required hint="A .json file. Importing a month again replaces the earlier import; decisions already made carry over.">
          <input ref={input} className="input pt-1.5 text-[13px]" type="file" accept=".json,application/json" onChange={(e) => onFile(e.target.files?.[0])} />
        </Field>
        {reading ? <Spinner /> : null}
        {readError ? <InlineError>{readError}</InlineError> : null}
        {parsed ? (
          <div className="rounded-md border border-line px-3 py-3">
            <div className="mb-2 flex items-center gap-2 text-[13px] font-medium">
              <FileJson className="size-3.5 text-fg-subtle" />
              <span className="truncate">{parsed.fileName}</span>
            </div>
            <KV
              rows={[
                ["Return period", parsed.period ? periodLabel(parsed.period) : <span key="p" className="text-danger">Not found in the file</span>],
                ["GSTIN", <Gstin key="g" value={parsed.gstin} />],
                ["Suppliers", parsed.suppliers.toLocaleString("en-IN")],
                ["Invoices", parsed.invoices.toLocaleString("en-IN")],
              ]}
            />
          </div>
        ) : null}
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ settle a 2B line */

export type ResolveAction = "link" | "accept_difference" | "ignore";

const ACTION_COPY: Record<ResolveAction, { title: string; button: string; body: string }> = {
  link: {
    title: "Link to a register invoice",
    button: "Link",
    body: "Confirms that this 2B invoice and the register invoice are the same. Helmos compares their amounts again.",
  },
  accept_difference: {
    title: "Accept the difference",
    button: "Accept difference",
    body: "Counts the line as matched although an amount differs, for example a rounding difference on the supplier's invoice.",
  },
  ignore: {
    title: "Set aside",
    button: "Set aside",
    body: "Takes the line off the list of things to settle. It stays on record with your note.",
  },
};

export function Resolve2bSheet({ open, onClose, line, action, onDone }: { open: boolean; onClose: () => void; line: Gstr2bLine | null; action: ResolveAction; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [note, setNote] = useState("");
  const [inwardId, setInwardId] = useState("");
  const needsPick = open && action === "link" && !!line && !line.books;
  const candidates = useApi(needsPick && line ? () => listInward({ q: line.supplier_gstin }) : null, [needsPick, line?.supplier_gstin]);
  const options = useMemo(() => (candidates.data?.invoices ?? []).filter((r) => r.supplier_gstin === line?.supplier_gstin), [candidates.data, line?.supplier_gstin]);

  useEffect(() => {
    if (!open) return;
    setNote("");
    setInwardId("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, line?.id, action]);

  if (!line) return null;
  const copy = ACTION_COPY[action];
  const noteRequired = action !== "link";
  const ok = (!noteRequired || note.trim().length >= 3) && (action !== "link" || !!line.books || !!inwardId);

  const submit = () =>
    s.run(async () => {
      const out = await resolve2bLine({
        line_id: line.id,
        action,
        inward_id: action === "link" ? inwardId || line.books?.id : undefined,
        note: note.trim(),
      });
      onDone?.();
      const status = out.result?.status;
      reportOutcome(toast, out, {
        title:
          action === "link"
            ? status === "mismatch"
              ? `${line.number} linked, but amounts differ`
              : `${line.number} linked`
            : action === "accept_difference"
              ? `Difference on ${line.number} accepted`
              : `${line.number} set aside`,
        body: action === "link" && status === "mismatch" ? "Check the differences and accept them if they are right." : undefined,
      });
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={copy.title}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={s.busy} disabled={!ok} onClick={submit}>
            {copy.button}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">{copy.body}</p>
        <div className="rounded-md border border-line px-3 py-3">
          <div className="mb-2 flex items-center justify-between gap-2 text-[13px]">
            <span className="font-medium">In GSTR-2B</span>
            <TwoBBadge status={line.status} />
          </div>
          <KV
            rows={[
              ["Supplier", line.supplier_name || "—"],
              ["GSTIN", <Gstin key="g" value={line.supplier_gstin} />],
              ["Invoice", `${line.number}, ${date(line.date)}`],
              ["Total", <span key="t" className="num">{money(line.total)}</span>],
              ["Tax credit", <span key="i" className="num">{money(line.itc)}</span>],
            ]}
          />
        </div>

        {action === "link" ? (
          line.books ? (
            <div className="rounded-md border border-line px-3 py-3">
              <div className="mb-2 text-[13px] font-medium">In the purchase register</div>
              <KV
                rows={[
                  ["Invoice", `${line.books.number}, ${date(line.books.date)}`],
                  ["Total", <span key="t" className="num">{money(line.books.total)}</span>],
                ]}
              />
            </div>
          ) : (
            <Field label="Register invoice" required error={s.errors.inward_id}>
              {candidates.loading ? (
                <Spinner />
              ) : options.length ? (
                <select className="input" value={inwardId} onChange={(e) => setInwardId(e.target.value)}>
                  <option value="">Choose an invoice from this supplier</option>
                  {options.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.number} · {date(r.date)} · {money(r.total)}
                      {r.gstr2b_status ? ` · already in 2B for ${periodLabel(r.gstr2b_period)}` : ""}
                    </option>
                  ))}
                </select>
              ) : (
                <div className="text-[13px] text-fg-muted">The register has no invoice from this supplier. Record it on the Purchases tab first.</div>
              )}
            </Field>
          )
        ) : null}

        <Field label="Note" required={noteRequired} error={s.errors.note} hint={noteRequired ? "Say why. It is kept with the line." : "Optional"}>
          <textarea className="input" maxLength={500} rows={3} value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ mark a return filed */

export function MarkFiledSheet({
  open,
  onClose,
  kind: initialKind = "gstr1",
  period: initialPeriod,
  lockKind,
  onDone,
}: {
  open: boolean;
  onClose: () => void;
  kind?: GstReturnKind;
  period: string;
  lockKind?: boolean;
  onDone?: () => void;
}) {
  const toast = useToast();
  const s = useSubmit();
  const [kind, setKind] = useState<GstReturnKind>(initialKind);
  const [period, setPeriod] = useState(initialPeriod);
  const [filedOn, setFiledOn] = useState(isoDay());
  const [arn, setArn] = useState("");

  useEffect(() => {
    if (!open) return;
    setKind(initialKind);
    setPeriod(initialPeriod);
    setFiledOn(isoDay());
    setArn("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, initialKind, initialPeriod]);

  // A return can be filed only after its month ends.
  const monthOver = /^\d{4}-\d{2}$/.test(period) ? addDays(monthEnd(`${period}-01`), 1) : "";
  const ok = !!period && !!filedOn && filedOn <= isoDay() && (!monthOver || filedOn >= monthOver);

  const submit = () =>
    s.run(async () => {
      const out = await markReturnFiled({ kind, period, filed_on: filedOn, arn: arn.trim() });
      onDone?.();
      const late = out.result?.days_late ?? 0;
      reportOutcome(toast, out, {
        title: `${RETURN_LABEL[kind]} for ${periodLabel(period)} marked as filed`,
        body: late > 0 ? `Filed ${late} day${late === 1 ? "" : "s"} after the due date. Late fees may apply.` : "Filed on time.",
      });
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="Mark return as filed"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={s.busy} disabled={!ok} onClick={submit}>
            Mark filed
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">Record a return you filed on the GST portal. Helmos does not file returns itself.</p>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Return" error={s.errors.kind}>
            <select className="input" value={kind} onChange={(e) => setKind(e.target.value as GstReturnKind)} disabled={lockKind}>
              <option value="gstr1">GSTR-1</option>
              <option value="gstr3b">GSTR-3B</option>
            </select>
          </Field>
          <Field label="Period" required error={s.errors.period}>
            <input className="input" type="month" value={period} max={isoDay().slice(0, 7)} onChange={(e) => setPeriod(e.target.value)} />
          </Field>
          <Field label="Filed on" required error={s.errors.filed_on} hint={monthOver ? `On or after ${date(monthOver)}` : undefined}>
            <input className="input" type="date" value={filedOn} min={monthOver || undefined} max={isoDay()} onChange={(e) => setFiledOn(e.target.value)} />
          </Field>
          <Field label="ARN" error={s.errors.arn} hint="The acknowledgement number from the portal">
            <input
              className="input font-mono uppercase"
              maxLength={20}
              value={arn}
              onChange={(e) => setArn(e.target.value.toUpperCase().replace(/[^0-9A-Z]/g, ""))}
              spellCheck={false}
            />
          </Field>
        </div>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}
