"use client";

import { useEffect, useState } from "react";
import { cancelEWayBill, extendEWayBill, generateEWayBill, updateEWayVehicle } from "@/lib/api";
import { date, dateTime, money, stateName } from "@/lib/format";
import type { EWayCancelReason, ExtendReason, TransportMode, VehicleReason } from "@/lib/types";
import { reportOutcome } from "./books";
import { Note } from "./books-actions";
import { ewayNumber } from "./gst";
import { Footer, useSubmit } from "./make-actions";
import { useToast } from "./toast";
import { Field, InlineError, KV, Sheet } from "./ui";

/** MH12AB1234: state, district, series and number, as the e-way bill portal wants it. */
const VEHICLE_RE = /^[A-Z]{2}[0-9]{1,2}[A-Z]{0,3}[0-9]{4}$|^TMP[A-Z0-9]{4,12}$/;
const GSTIN_RE = /^[0-9]{2}[A-Z0-9]{13}$/;
const PIN_RE = /^[1-9][0-9]{5}$/;
const cleanVehicle = (v: string) => v.toUpperCase().replace(/[\s-]/g, "");
const digits = (v: string, n: number) => v.replace(/\D/g, "").slice(0, n);

const MODES: { value: TransportMode; label: string }[] = [
  { value: "road", label: "Road" },
  { value: "rail", label: "Rail" },
  { value: "air", label: "Air" },
  { value: "ship", label: "Ship" },
];

/* ------------------------------------------------------------------ generate */

export interface EWayInvoice {
  invoice_id: string;
  number: string;
  customer: string;
  grand_total: string;
  date?: string;
  place_of_supply?: string;
}

export function GenerateEWaySheet({ open, onClose, invoice, kmPerDay = 200, onDone }: { open: boolean; onClose: () => void; invoice: EWayInvoice | null; kmPerDay?: number; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [mode, setMode] = useState<TransportMode>("road");
  const [km, setKm] = useState("");
  const [vehicle, setVehicle] = useState("");
  const [transporter, setTransporter] = useState("");
  const [transporterName, setTransporterName] = useState("");
  const [docNo, setDocNo] = useState("");
  const [docDate, setDocDate] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [pin, setPin] = useState("");

  useEffect(() => {
    if (!open) return;
    s.reset();
    setMode("road");
    setKm("");
    setVehicle("");
    setTransporter("");
    setTransporterName("");
    setDocNo("");
    setDocDate("");
    setFrom("");
    setTo("");
    setPin("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, invoice?.invoice_id]);

  if (!invoice) return null;
  const v = cleanVehicle(vehicle);
  const t = transporter.toUpperCase();
  const kmN = Number(km);
  const why = !km || kmN < 1 || kmN > 4000
    ? "Enter the distance, 1 to 4000 km"
    : !PIN_RE.test(pin)
      ? "Enter the delivery PIN code"
      : mode === "road" && !v && !t
        ? "Give the vehicle number, or the transporter's GSTIN for Part A only"
        : v && !VEHICLE_RE.test(v)
          ? "Vehicle number should look like MH12AB1234"
          : t && !GSTIN_RE.test(t)
            ? "Transporter GSTIN has 15 characters"
            : mode !== "road" && !docNo.trim()
              ? `Give the ${mode === "rail" ? "railway receipt" : mode === "air" ? "airway bill" : "bill of lading"} number`
              : null;
  const days = kmN > 0 ? Math.ceil(kmN / kmPerDay) : 0;

  const submit = () =>
    s.run(async () => {
      const out = await generateEWayBill({
        invoice_id: invoice.invoice_id,
        distance_km: kmN,
        transport_mode: mode,
        vehicle_no: v || null,
        transporter_gstin: t || null,
        transporter_name: transporterName.trim(),
        transport_doc_no: docNo.trim() || null,
        transport_doc_date: docDate || null,
        from_place: from.trim(),
        to_place: to.trim(),
        to_pincode: pin,
      });
      onDone?.();
      reportOutcome(toast, out, {
        title: out.result?.number ? `E-way bill ${ewayNumber(out.result.number)} generated` : "E-way bill generated",
        body: out.result?.status === "part_a" ? "Part A only. Add the vehicle before the goods move." : out.result?.valid_until ? `Valid until ${dateTime(out.result.valid_until)}.` : undefined,
        href: out.result?.id ? `/gst/eway-bills/${out.result.id}` : undefined,
        hrefLabel: "Open the e-way bill",
      });
      onClose();
    });

  return (
    <Sheet open={open} onClose={onClose} title={`E-way bill for ${invoice.number}`} footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Generate" />}>
      <div className="space-y-4">
        <KV
          rows={[
            ["Customer", invoice.customer],
            ...(invoice.date ? ([["Invoice date", date(invoice.date)]] as [string, string][]) : []),
            ["Value", <span key="v" className="num">{money(invoice.grand_total)}</span>],
            ...(invoice.place_of_supply ? ([["Place of supply", stateName(invoice.place_of_supply)]] as [string, string][]) : []),
          ]}
        />
        <div className="grid grid-cols-2 gap-3">
          <Field label="Mode" required>
            <select className="input" value={mode} onChange={(e) => setMode(e.target.value as TransportMode)}>
              {MODES.map((m) => (
                <option key={m.value} value={m.value}>
                  {m.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Distance (km)" required error={s.errors.distance_km} hint={days ? `Valid for ${days} day${days === 1 ? "" : "s"}, to midnight` : undefined}>
            <input className="input text-right tabular-nums" inputMode="numeric" value={km} onChange={(e) => setKm(digits(e.target.value, 4))} />
          </Field>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Vehicle number" error={s.errors.vehicle_no} hint={mode === "road" ? "Leave empty for Part A only" : undefined}>
            <input className="input font-mono uppercase" value={vehicle} maxLength={15} placeholder="MH12AB1234" onChange={(e) => setVehicle(e.target.value)} />
          </Field>
          <Field label="Transporter GSTIN" error={s.errors.transporter_gstin}>
            <input className="input font-mono uppercase" value={transporter} maxLength={15} onChange={(e) => setTransporter(e.target.value.replace(/\s/g, ""))} />
          </Field>
        </div>
        {transporter ? (
          <Field label="Transporter name">
            <input className="input" value={transporterName} maxLength={120} onChange={(e) => setTransporterName(e.target.value)} />
          </Field>
        ) : null}
        <div className="grid grid-cols-2 gap-3">
          <Field label={mode === "road" ? "LR number" : "Transport document"} required={mode !== "road"} error={s.errors.transport_doc_no}>
            <input className="input" value={docNo} maxLength={30} onChange={(e) => setDocNo(e.target.value)} />
          </Field>
          <Field label="Document date">
            <input className="input" type="date" value={docDate} onChange={(e) => setDocDate(e.target.value)} />
          </Field>
        </div>
        <div className="grid grid-cols-3 gap-3">
          <Field label="From">
            <input className="input" value={from} maxLength={80} placeholder="Our godown" onChange={(e) => setFrom(e.target.value)} />
          </Field>
          <Field label="To">
            <input className="input" value={to} maxLength={80} onChange={(e) => setTo(e.target.value)} />
          </Field>
          <Field label="PIN code" required error={s.errors.to_pincode}>
            <input className="input tabular-nums" inputMode="numeric" value={pin} onChange={(e) => setPin(digits(e.target.value, 6))} />
          </Field>
        </div>
        <Note tone="neutral">Goods worth more than ₹50,000 need an e-way bill before they move. It can be cancelled within 24 hours, and while it is live the invoice cannot be cancelled.</Note>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ vehicle */

const VEHICLE_REASONS: { value: VehicleReason; label: string }[] = [
  { value: "breakdown", label: "Vehicle broke down" },
  { value: "transhipment", label: "Transhipment" },
  { value: "others", label: "Other reason" },
];

export function VehicleSheet({ open, onClose, id, number, firstTime, onDone }: { open: boolean; onClose: () => void; id: string; number: string; firstTime: boolean; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [vehicle, setVehicle] = useState("");
  const [reason, setReason] = useState<VehicleReason>("breakdown");
  const [place, setPlace] = useState("");
  const [remark, setRemark] = useState("");

  useEffect(() => {
    if (!open) return;
    s.reset();
    setVehicle("");
    setReason(firstTime ? "first_time" : "breakdown");
    setPlace("");
    setRemark("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const v = cleanVehicle(vehicle);
  const why = !VEHICLE_RE.test(v) ? "Vehicle number should look like MH12AB1234" : place.trim().length < 2 ? "Say where the goods are" : null;

  const submit = () =>
    s.run(async () => {
      const out = await updateEWayVehicle({ eway_bill_id: id, vehicle_no: v, reason: firstTime ? "first_time" : reason, place: place.trim(), remark: remark.trim() });
      onDone?.();
      reportOutcome(toast, out, {
        title: firstTime ? `Vehicle ${v} added` : `Vehicle changed to ${v}`,
        body: out.result?.valid_until ? `E-way bill ${ewayNumber(number)} is valid until ${dateTime(out.result.valid_until)}.` : undefined,
      });
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={firstTime ? "Add the vehicle (Part B)" : "Change the vehicle"}
      footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label={firstTime ? "Add vehicle" : "Change vehicle"} />}
    >
      <div className="space-y-4">
        {firstTime ? <Note tone="neutral">The bill becomes valid from now, for as many days as the distance needs.</Note> : null}
        <div className="grid grid-cols-2 gap-3">
          <Field label="Vehicle number" required error={s.errors.vehicle_no}>
            <input className="input font-mono uppercase" value={vehicle} maxLength={15} placeholder="MH12AB1234" onChange={(e) => setVehicle(e.target.value)} data-autofocus />
          </Field>
          <Field label="Where the goods are" required error={s.errors.place}>
            <input className="input" value={place} maxLength={80} onChange={(e) => setPlace(e.target.value)} />
          </Field>
        </div>
        {firstTime ? null : (
          <Field label="Reason" required>
            <select className="input" value={reason} onChange={(e) => setReason(e.target.value as VehicleReason)}>
              {VEHICLE_REASONS.map((r) => (
                <option key={r.value} value={r.value}>
                  {r.label}
                </option>
              ))}
            </select>
          </Field>
        )}
        <Field label="Remark">
          <input className="input" value={remark} maxLength={100} onChange={(e) => setRemark(e.target.value)} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ extend */

const EXTEND_REASONS: { value: ExtendReason; label: string }[] = [
  { value: "natural_calamity", label: "Natural calamity" },
  { value: "law_and_order", label: "Law and order" },
  { value: "transhipment", label: "Transhipment" },
  { value: "accident", label: "Accident" },
  { value: "others", label: "Other reason" },
];

export function ExtendSheet({ open, onClose, id, number, kmPerDay = 200, onDone }: { open: boolean; onClose: () => void; id: string; number: string; kmPerDay?: number; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [km, setKm] = useState("");
  const [place, setPlace] = useState("");
  const [reason, setReason] = useState<ExtendReason>("transhipment");
  const [remark, setRemark] = useState("");

  useEffect(() => {
    if (!open) return;
    s.reset();
    setKm("");
    setPlace("");
    setReason("transhipment");
    setRemark("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const kmN = Number(km);
  const why = !km || kmN < 1 || kmN > 4000 ? "Enter the distance left, 1 to 4000 km" : place.trim().length < 2 ? "Say where the goods are" : null;
  const days = kmN > 0 ? Math.ceil(kmN / kmPerDay) : 0;

  const submit = () =>
    s.run(async () => {
      const out = await extendEWayBill({ eway_bill_id: id, remaining_km: kmN, place: place.trim(), reason, remark: remark.trim() });
      onDone?.();
      reportOutcome(toast, out, {
        title: `E-way bill ${ewayNumber(number)} extended`,
        body: out.result?.valid_until ? `Valid until ${dateTime(out.result.valid_until)}.` : undefined,
      });
      onClose();
    });

  return (
    <Sheet open={open} onClose={onClose} title="Extend the validity" footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Extend" />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">The portal lets you extend within 8 hours either side of the expiry. The new validity counts from now, for the distance left.</p>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Distance left (km)" required error={s.errors.remaining_km} hint={days ? `${days} more day${days === 1 ? "" : "s"}` : undefined}>
            <input className="input text-right tabular-nums" inputMode="numeric" value={km} onChange={(e) => setKm(digits(e.target.value, 4))} data-autofocus />
          </Field>
          <Field label="Where the goods are" required error={s.errors.place}>
            <input className="input" value={place} maxLength={80} onChange={(e) => setPlace(e.target.value)} />
          </Field>
        </div>
        <Field label="Reason" required>
          <select className="input" value={reason} onChange={(e) => setReason(e.target.value as ExtendReason)}>
            {EXTEND_REASONS.map((r) => (
              <option key={r.value} value={r.value}>
                {r.label}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Remark">
          <input className="input" value={remark} maxLength={100} onChange={(e) => setRemark(e.target.value)} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ cancel */

const CANCEL_REASONS: { value: EWayCancelReason; label: string }[] = [
  { value: "data_entry_mistake", label: "Data entry mistake" },
  { value: "order_cancelled", label: "Order cancelled" },
  { value: "duplicate", label: "Duplicate" },
  { value: "others", label: "Other reason" },
];

export function CancelEWaySheet({ open, onClose, id, number, until, onDone }: { open: boolean; onClose: () => void; id: string; number: string; until: string | null; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [reason, setReason] = useState<EWayCancelReason>("data_entry_mistake");
  const [remark, setRemark] = useState("");

  useEffect(() => {
    if (!open) return;
    s.reset();
    setReason("data_entry_mistake");
    setRemark("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const why = remark.trim().length < 3 ? "Add a short remark" : null;
  const submit = () =>
    s.run(async () => {
      const out = await cancelEWayBill({ eway_bill_id: id, reason, remark: remark.trim() });
      onDone?.();
      reportOutcome(toast, out, { title: `E-way bill ${ewayNumber(number)} cancelled` });
      onClose();
    });

  return (
    <Sheet open={open} onClose={onClose} title={`Cancel e-way bill ${ewayNumber(number)}`} footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Cancel e-way bill" variant="danger" />}>
      <div className="space-y-4">
        {until ? <Note>It can be cancelled until {dateTime(until)}. A cancelled bill can&apos;t be brought back; generate a new one if the goods still move.</Note> : null}
        <Field label="Reason" required>
          <select className="input" value={reason} onChange={(e) => setReason(e.target.value as EWayCancelReason)}>
            {CANCEL_REASONS.map((r) => (
              <option key={r.value} value={r.value}>
                {r.label}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Remark" required error={s.errors.remark}>
          <input className="input" value={remark} maxLength={100} onChange={(e) => setRemark(e.target.value)} data-autofocus />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}
