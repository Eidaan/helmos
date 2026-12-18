"use client";

import { Plus, Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import {
  ApiError,
  cancelWorkOrder,
  closeWorkOrder,
  completeWorkOrder,
  createBom,
  createWorkOrder,
  getStock,
  issueMaterials,
  listBoms,
  returnMaterials,
  setBomStatus,
  type BomLineIn,
  type MaterialQtyIn,
} from "@/lib/api";
import { isoDay, money, qty as fmtQty, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { loadLookups } from "@/lib/lookups";
import { useSession } from "@/lib/session";
import type { BomDetail, WorkOrderDetail, WorkOrderMaterial } from "@/lib/types";
import { reportOutcome } from "./books";
import { Note } from "./books-actions";
import { bomHref, mfgOff, MfgOff, workOrderHref } from "./make";
import { useToast } from "./toast";
import { Button, Field, InlineError, Sheet, Spinner } from "./ui";

/* ------------------------------------------------------------------ small helpers */

/** Digits and one decimal point, at most `places` decimals. */
export function cleanNumber(v: string, places: number): string {
  const s = v.replace(/[^0-9.]/g, "");
  const [whole, ...rest] = s.split(".");
  return rest.length ? `${whole}.${rest.join("").slice(0, places)}` : whole;
}

export const isNum = (v: string) => /^(\d+\.?\d*|\.\d+)$/.test(v.trim());
export const positive = (v: string) => isNum(v) && Number(v) > 0;
const BATCH_RE = /^[A-Za-z0-9._/-]+$/;

/** Shared submit state for the small forms here. */
export function useSubmit() {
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
  return { busy, errors, formError, reset, run };
}

export function NumInput({ value, onChange, places = 3, label, invalid, placeholder, className }: { value: string; onChange: (v: string) => void; places?: number; label: string; invalid?: boolean; placeholder?: string; className?: string }) {
  return (
    <input
      className={className ?? "input text-right font-mono tabular-nums"}
      inputMode="decimal"
      aria-label={label}
      aria-invalid={invalid}
      placeholder={placeholder}
      value={value}
      onChange={(e) => onChange(cleanNumber(e.target.value, places))}
    />
  );
}

export function Footer({ why, onClose, busy, disabled, onSubmit, label, variant = "primary" }: { why?: string | null; onClose: () => void; busy: boolean; disabled?: boolean; onSubmit: () => void; label: ReactNode; variant?: "primary" | "danger" }) {
  return (
    <>
      <span className="mr-auto text-[12px] text-fg-subtle">{why}</span>
      <Button variant="ghost" onClick={onClose}>
        Cancel
      </Button>
      <Button variant={variant} loading={busy} disabled={!!why || disabled} onClick={onSubmit}>
        {label}
      </Button>
    </>
  );
}

/* ------------------------------------------------------------------ new work order */

interface ItemOption {
  sku: string;
  name: string;
  uom: string;
}

export function NewWorkOrderSheet({ open, onClose, preset }: { open: boolean; onClose: () => void; preset?: { sku?: string; bom?: string } }) {
  const toast = useToast();
  const router = useRouter();
  const { can } = useSession();
  const seeBoms = can("read:mfg.boms");
  const boms = useApi(open && seeBoms ? () => listBoms() : null, [open, seeBoms]);
  const lookups = useApi(open && !seeBoms ? () => loadLookups() : null, [open, seeBoms]);
  const s = useSubmit();

  const [sku, setSku] = useState("");
  const [qtyIn, setQtyIn] = useState("");
  const [bom, setBom] = useState("");
  const [due, setDue] = useState("");
  const [notes, setNotes] = useState("");

  useEffect(() => {
    if (!open) return;
    setSku(preset?.sku ?? "");
    setBom(preset?.bom ?? "");
    setQtyIn("");
    setDue("");
    setNotes("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, preset?.sku, preset?.bom]);

  /** Items that can be made: those with an active BOM, or every item when BOMs can't be read. */
  const items = useMemo<ItemOption[]>(() => {
    if (seeBoms) {
      const m = new Map<string, ItemOption>();
      for (const b of boms.data ?? []) if (!m.has(b.item.sku)) m.set(b.item.sku, b.item);
      return [...m.values()].sort((a, b) => a.sku.localeCompare(b.sku));
    }
    return (lookups.data?.items ?? []).filter((i) => i.is_active).map((i) => ({ sku: i.sku, name: i.name, uom: i.uom }));
  }, [seeBoms, boms.data, lookups.data]);
  const item = items.find((i) => i.sku === sku);
  const itemBoms = useMemo(() => (boms.data ?? []).filter((b) => b.item.sku === sku), [boms.data, sku]);
  const defaultBom = itemBoms.find((b) => b.is_default);

  const why = useMemo((): string | null => {
    if (!sku) return "Choose an item";
    if (!positive(qtyIn)) return "Enter how many to make";
    if (seeBoms && !itemBoms.length) return `${sku} has no bill of materials yet`;
    if (seeBoms && !bom && !defaultBom) return `${sku} has no default BOM; choose one`;
    if (due && due < isoDay()) return "The due date can't be in the past";
    return null;
  }, [sku, qtyIn, seeBoms, itemBoms, bom, defaultBom, due]);

  const submit = () =>
    s.run(async () => {
      const out = await createWorkOrder({
        sku,
        qty: qtyIn.trim(),
        ...(bom ? { bom } : {}),
        ...(due ? { due_date: due } : {}),
        ...(notes.trim() ? { notes: notes.trim() } : {}),
      });
      const short = out.result?.shortages?.length ?? 0;
      const ran = reportOutcome(toast, out, {
        title: out.result?.number ? `Work order ${out.result.number} drafted` : "Work order drafted",
        body: short ? `${short} component${short === 1 ? " is" : "s are"} short in the stores. Nothing moves until it is released and materials are issued.` : "Nothing moves until it is released and materials are issued.",
      });
      onClose();
      if (ran && out.result?.id) router.push(workOrderHref(out.result.id));
    });

  const loading = boms.loading || lookups.loading;
  const loadError = boms.error ?? lookups.error;

  return (
    <Sheet open={open} onClose={onClose} title="New work order" footer={<Footer why={loading || loadError ? null : why} onClose={onClose} busy={s.busy} disabled={loading || !!loadError} onSubmit={submit} label="Save draft" />}>
      {loading ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : loadError ? (
        mfgOff(loadError) ? (
          <MfgOff />
        ) : (
          <InlineError>{loadError.friendly}</InlineError>
        )
      ) : (
        <div className="space-y-4">
          <p className="text-[13px] text-fg-muted">Plan to make a quantity of an item. Helmos works out the materials from its bill of materials.</p>
          <Field label="Item" required error={s.errors.sku}>
            <select
              className="input"
              value={sku}
              onChange={(e) => {
                setSku(e.target.value);
                setBom("");
              }}
              aria-invalid={!!s.errors.sku}
            >
              <option value="">Choose an item</option>
              {items.map((i) => (
                <option key={i.sku} value={i.sku}>
                  {i.sku} {i.name}
                </option>
              ))}
            </select>
          </Field>
          {seeBoms && !items.length ? <Note tone="neutral">No item has a bill of materials yet. Create one under Bills of materials first.</Note> : null}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label={`Quantity${item ? ` (${item.uom})` : ""}`} required error={s.errors.qty}>
              <NumInput value={qtyIn} onChange={setQtyIn} label="Quantity" invalid={!!s.errors.qty} />
            </Field>
            <Field label="Due date" hint="When it should be ready" error={s.errors.due_date}>
              <input className="input" type="date" min={isoDay()} value={due} onChange={(e) => setDue(e.target.value)} aria-invalid={!!s.errors.due_date} />
            </Field>
          </div>
          <Field label="Bill of materials" hint={seeBoms ? undefined : "Leave empty to use the item's default"} error={s.errors.bom}>
            {seeBoms ? (
              <select className="input" value={bom} onChange={(e) => setBom(e.target.value)} disabled={!sku} aria-invalid={!!s.errors.bom}>
                <option value="">{defaultBom ? `Default (${defaultBom.code})` : "Choose a BOM"}</option>
                {itemBoms
                  .filter((b) => !b.is_default)
                  .map((b) => (
                    <option key={b.code} value={b.code}>
                      {b.code}
                    </option>
                  ))}
              </select>
            ) : (
              <input className="input font-mono" maxLength={40} value={bom} onChange={(e) => setBom(e.target.value.trim())} aria-invalid={!!s.errors.bom} />
            )}
          </Field>
          <Field label="Notes" error={s.errors.notes}>
            <textarea className="input" rows={3} maxLength={1000} value={notes} onChange={(e) => setNotes(e.target.value)} />
          </Field>
          <p className="text-[12px] text-fg-subtle">This saves a draft. Release it when you are ready to issue materials.</p>
          <InlineError>{s.formError}</InlineError>
        </div>
      )}
    </Sheet>
  );
}

/* ------------------------------------------------------------------ new BOM */

interface BomLineDraft {
  sku: string;
  qty: string;
  scrap: string;
}
const emptyBomLine = (): BomLineDraft => ({ sku: "", qty: "", scrap: "" });

export function NewBomSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const toast = useToast();
  const router = useRouter();
  const { can } = useSession();
  const seeStock = can("read:inventory.stock");
  const lookups = useApi(open ? () => loadLookups() : null, [open]);
  const stock = useApi(open && seeStock ? () => getStock() : null, [open, seeStock]);
  const boms = useApi(open ? () => listBoms() : null, [open]);
  const s = useSubmit();

  const [sku, setSku] = useState("");
  const [code, setCode] = useState("");
  const [output, setOutput] = useState("1");
  const [conversion, setConversion] = useState("");
  const [makeDefault, setMakeDefault] = useState(true);
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<BomLineDraft[]>([emptyBomLine()]);

  useEffect(() => {
    if (!open) return;
    setSku("");
    setCode("");
    setOutput("1");
    setConversion("");
    setMakeDefault(true);
    setNotes("");
    setLines([emptyBomLine()]);
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  /** Stocked items when stock can be read, every active item otherwise. */
  const items = useMemo<ItemOption[]>(() => {
    if (stock.data) return stock.data.items.map((i) => ({ sku: i.sku, name: i.name, uom: i.uom }));
    return (lookups.data?.items ?? []).filter((i) => i.is_active).map((i) => ({ sku: i.sku, name: i.name, uom: i.uom }));
  }, [stock.data, lookups.data]);
  const bySku = useMemo(() => new Map(items.map((i) => [i.sku, i])), [items]);
  const item = bySku.get(sku);
  const currentDefault = (boms.data ?? []).find((b) => b.item.sku === sku && b.is_default);

  // The first BOM of an item becomes its default; a later one only when asked.
  useEffect(() => {
    if (sku) setMakeDefault(!currentDefault);
  }, [sku, currentDefault]);

  const setLine = (i: number, patch: Partial<BomLineDraft>) => setLines((ls) => ls.map((l, j) => (j === i ? { ...l, ...patch } : l)));
  const used = useMemo(() => lines.map((l, i) => ({ l, i })).filter(({ l }) => l.sku || l.qty || l.scrap), [lines]);

  const why = useMemo((): string | null => {
    if (!sku) return "Choose the item this makes";
    if (code && !/^[A-Za-z0-9][A-Za-z0-9_/-]{0,39}$/.test(code)) return "Codes use letters, digits and _ / - only";
    if (!positive(output)) return "Enter how many one batch makes";
    if (conversion && !isNum(conversion)) return "Enter the conversion cost in rupees";
    if (!used.length) return "Add at least one component";
    const seen = new Set<string>();
    for (const { l, i } of used) {
      const n = i + 1;
      if (!bySku.has(l.sku)) return `Line ${n}: choose a component`;
      if (l.sku === sku) return `Line ${n}: an item can't be a component of itself`;
      if (!positive(l.qty)) return `Line ${n}: enter a quantity`;
      if (l.scrap && (!isNum(l.scrap) || Number(l.scrap) >= 100)) return `Line ${n}: scrap is a percentage below 100`;
      if (seen.has(l.sku)) return `Line ${n}: ${l.sku} is already on another line; combine them`;
      seen.add(l.sku);
    }
    return null;
  }, [sku, code, output, conversion, used, bySku]);

  const submit = () =>
    s.run(async () => {
      const payload: BomLineIn[] = used.map(({ l }) => ({ sku: l.sku, qty: l.qty.trim(), ...(l.scrap && Number(l.scrap) > 0 ? { scrap_pct: l.scrap.trim() } : {}) }));
      const out = await createBom({
        sku,
        ...(code ? { code } : {}),
        output_qty: output.trim(),
        ...(conversion ? { conversion_cost: conversion.trim() } : {}),
        lines: payload,
        make_default: makeDefault,
        ...(notes.trim() ? { notes: notes.trim() } : {}),
      });
      const r = out.result;
      const missing = r?.missing_costs?.length ?? 0;
      const ran = reportOutcome(toast, out, {
        title: r?.code ? `BOM ${r.code} created` : "BOM created",
        body: missing
          ? `${missing} component${missing === 1 ? " has" : "s have"} no cost yet, so the unit cost is incomplete.`
          : r?.unit_cost
            ? `It costs ${money(r.unit_cost)} a unit at today's prices.`
            : undefined,
      });
      onClose();
      if (ran && r?.code) router.push(bomHref(r.code));
    });

  const loading = lookups.loading || stock.loading || boms.loading;
  const loadError = boms.error ?? lookups.error;

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="New bill of materials"
      width="max-w-3xl"
      footer={<Footer why={loading || loadError ? null : why} onClose={onClose} busy={s.busy} disabled={loading || !!loadError} onSubmit={submit} label="Create BOM" />}
    >
      {loading ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : loadError ? (
        mfgOff(loadError) ? (
          <MfgOff />
        ) : (
          <InlineError>{loadError.friendly}</InlineError>
        )
      ) : (
        <div className="space-y-5">
          <p className="text-[13px] text-fg-muted">The components and the labour and overhead that go into one batch of an item.</p>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Makes" required error={s.errors.sku}>
              <select className="input" value={sku} onChange={(e) => setSku(e.target.value)} aria-invalid={!!s.errors.sku}>
                <option value="">Choose an item</option>
                {items.map((i) => (
                  <option key={i.sku} value={i.sku}>
                    {i.sku} {i.name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Code" hint="Numbered for you if left empty" error={s.errors.code}>
              <input className="input font-mono" maxLength={40} value={code} onChange={(e) => setCode(e.target.value.replace(/\s+/g, ""))} aria-invalid={!!s.errors.code} />
            </Field>
            <Field label={`One batch makes${item ? ` (${item.uom})` : ""}`} required error={s.errors.output_qty}>
              <NumInput value={output} onChange={setOutput} label="Output quantity" invalid={!!s.errors.output_qty} />
            </Field>
            <Field label="Conversion cost per batch" hint="Labour and overhead, in rupees" error={s.errors.conversion_cost}>
              <NumInput value={conversion} onChange={setConversion} places={2} label="Conversion cost" placeholder="0.00" invalid={!!s.errors.conversion_cost} />
            </Field>
          </div>

          <div>
            <div className="mb-1.5 flex items-center justify-between">
              <span className="text-[13px] font-medium text-fg-muted">
                Components<span className="text-accent"> *</span>
              </span>
              {s.errors.lines ? <span className="text-[12px] text-danger">{s.errors.lines}</span> : null}
            </div>
            <div className="overflow-x-auto rounded-md border border-line">
              <table className="table">
                <thead>
                  <tr>
                    <th>Component</th>
                    <th className="num w-32">Qty per batch</th>
                    <th className="num w-28">Scrap %</th>
                    <th className="w-8" />
                  </tr>
                </thead>
                <tbody>
                  {lines.map((l, i) => {
                    const it = bySku.get(l.sku);
                    const err = Object.entries(s.errors).find(([k]) => k === `lines.${used.findIndex((u) => u.i === i)}` || k.startsWith(`lines.${used.findIndex((u) => u.i === i)}.`))?.[1];
                    return (
                      <tr key={i}>
                        <td className="min-w-[220px] py-1.5">
                          <select className="input h-7 text-[13px]" value={l.sku} onChange={(e) => setLine(i, { sku: e.target.value })} aria-label={`Component for line ${i + 1}`} aria-invalid={!!err}>
                            <option value="">Choose a component</option>
                            {items
                              .filter((x) => x.sku !== sku)
                              .map((x) => (
                                <option key={x.sku} value={x.sku}>
                                  {x.sku} {x.name}
                                </option>
                              ))}
                          </select>
                          {err ? <div className="mt-0.5 text-[11px] text-danger">{err}</div> : null}
                        </td>
                        <td className="py-1.5">
                          <div className="flex items-center gap-1">
                            <NumInput className="input h-7 text-right font-mono text-[13px] tabular-nums" value={l.qty} onChange={(v) => setLine(i, { qty: v })} label={`Quantity for line ${i + 1}`} />
                            {it ? <span className="text-[12px] text-fg-subtle">{it.uom}</span> : null}
                          </div>
                        </td>
                        <td className="py-1.5">
                          <NumInput className="input h-7 text-right font-mono text-[13px] tabular-nums" places={2} value={l.scrap} onChange={(v) => setLine(i, { scrap: v })} label={`Scrap percent for line ${i + 1}`} placeholder="0" />
                        </td>
                        <td className="py-1.5">
                          <button
                            type="button"
                            onClick={() => setLines((ls) => (ls.length > 1 ? ls.filter((_, j) => j !== i) : [emptyBomLine()]))}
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
            <div className="mt-2">
              <button type="button" onClick={() => setLines((ls) => [...ls, emptyBomLine()])} className="inline-flex items-center gap-1 text-[13px] font-medium text-fg-muted hover:text-fg">
                <Plus className="size-3.5" /> Add component
              </button>
            </div>
          </div>

          <label className="flex items-start gap-2 text-[13px]">
            <input type="checkbox" className="mt-0.5 accent-[var(--accent)]" checked={makeDefault} onChange={(e) => setMakeDefault(e.target.checked)} />
            <span>
              Make it the default for this item
              <span className="block text-[12px] text-fg-subtle">
                {currentDefault ? `New work orders use ${currentDefault.code} today. Work orders already raised keep their BOM.` : "New work orders for the item use the default BOM."}
              </span>
            </span>
          </label>

          <Field label="Notes" error={s.errors.notes}>
            <textarea className="input" rows={2} maxLength={1000} value={notes} onChange={(e) => setNotes(e.target.value)} />
          </Field>
          <p className="text-[12px] text-fg-subtle">Scrap raises what is issued to cover losses. Component costs come from stock on hand, or from the component&apos;s own BOM.</p>
          <InlineError>{s.formError}</InlineError>
        </div>
      )}
    </Sheet>
  );
}

/* ------------------------------------------------------------------ issue materials */

export function IssueMaterialsSheet({ open, onClose, wo, onDone }: { open: boolean; onClose: () => void; wo: WorkOrderDetail; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const pending = useMemo(() => wo.materials.filter((m) => toNumber(m.left_qty) > 0), [wo.materials]);
  const [all, setAll] = useState(true);
  const [picks, setPicks] = useState<Record<string, { qty: string; batch: string }>>({});
  const [day, setDay] = useState("");

  useEffect(() => {
    if (!open) return;
    setAll(true);
    setDay("");
    setPicks(Object.fromEntries(pending.map((m) => [m.sku, { qty: String(toNumber(m.left_qty)), batch: "" }])));
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const chosen = pending.filter((m) => positive(picks[m.sku]?.qty ?? ""));
  const why = useMemo((): string | null => {
    if (all) return pending.length ? null : "Every material is already issued";
    if (!chosen.length) return "Enter a quantity for at least one material";
    for (const m of chosen) {
      const b = picks[m.sku]?.batch.trim() ?? "";
      if (b && !BATCH_RE.test(b)) return `${m.sku}: batch numbers use letters, digits and . _ / - only`;
    }
    return null;
  }, [all, pending, chosen, picks]);

  const short = wo.shortages.length;

  const submit = () =>
    s.run(async () => {
      const lines: MaterialQtyIn[] | undefined = all
        ? undefined
        : chosen.map((m) => {
            const p = picks[m.sku];
            return { sku: m.sku, qty: p.qty.trim(), ...(p.batch.trim() ? { batch_no: p.batch.trim() } : {}) };
          });
      const out = await issueMaterials({ work_order_id: wo.id, ...(lines ? { lines } : {}), ...(day ? { date: day } : {}) });
      onDone?.();
      reportOutcome(toast, out, {
        title: `Materials issued to ${wo.number}`,
        body: out.result?.issued_value !== undefined ? `${money(out.result.issued_value)} moved from the stores into work in progress.` : undefined,
      });
      onClose();
    });

  return (
    <Sheet open={open} onClose={onClose} title={`Issue materials to ${wo.number}`} width="max-w-2xl" footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Issue materials" />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          Components move from <span className="font-mono text-[12px] text-fg">{wo.materials_warehouse ?? "the materials warehouse"}</span> into work in progress, at their cost today.
        </p>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[13px]">
          <label className="inline-flex items-center gap-1.5">
            <input type="radio" name="issue-mode" checked={all} onChange={() => setAll(true)} className="accent-[var(--accent)]" />
            Everything still needed
          </label>
          <label className="inline-flex items-center gap-1.5">
            <input type="radio" name="issue-mode" checked={!all} onChange={() => setAll(false)} className="accent-[var(--accent)]" />
            Choose quantities
          </label>
        </div>
        <div className="overflow-x-auto rounded-md border border-line">
          <table className="table">
            <thead>
              <tr>
                <th>Component</th>
                <th className="num">Still needed</th>
                <th className="num">Available</th>
                {all ? null : <th className="num w-32">Issue</th>}
                {!all && pending.some((m) => m.has_batch) ? <th className="w-32">Batch</th> : null}
              </tr>
            </thead>
            <tbody>
              {pending.map((m) => {
                const low = toNumber(m.available) < toNumber(m.left_qty);
                return (
                  <tr key={m.sku}>
                    <td>
                      <div className="flex min-w-0 items-baseline gap-2">
                        <span className="font-mono text-[12px] text-fg-subtle">{m.sku}</span>
                        <span className="truncate">{m.name}</span>
                      </div>
                    </td>
                    <td className="num">
                      {fmtQty(m.left_qty)}
                      <span className="ml-1 font-sans text-[12px] text-fg-subtle">{m.uom}</span>
                    </td>
                    <td className={low ? "num text-danger" : "num text-fg-muted"}>{fmtQty(m.available)}</td>
                    {all ? null : (
                      <td className="py-1.5">
                        <NumInput
                          className="input h-7 text-right font-mono text-[13px] tabular-nums"
                          value={picks[m.sku]?.qty ?? ""}
                          onChange={(v) => setPicks((p) => ({ ...p, [m.sku]: { ...(p[m.sku] ?? { batch: "" }), qty: v } }))}
                          label={`Quantity of ${m.sku} to issue`}
                        />
                      </td>
                    )}
                    {!all && pending.some((x) => x.has_batch) ? (
                      <td className="py-1.5">
                        {m.has_batch ? (
                          <input
                            className="input h-7 font-mono text-[13px]"
                            maxLength={40}
                            placeholder="Oldest first"
                            aria-label={`Batch of ${m.sku}`}
                            value={picks[m.sku]?.batch ?? ""}
                            onChange={(e) => setPicks((p) => ({ ...p, [m.sku]: { ...(p[m.sku] ?? { qty: "" }), batch: e.target.value.replace(/\s+/g, "") } }))}
                          />
                        ) : null}
                      </td>
                    ) : null}
                  </tr>
                );
              })}
            </tbody>
          </table>
          {!pending.length ? <div className="px-3 py-6 text-center text-[13px] text-fg-muted">Every material is already issued.</div> : null}
        </div>
        {short ? <Note>{short === 1 ? "One component is" : `${short} components are`} short in the stores. Issue what is there now and the rest when it arrives.</Note> : null}
        <Field label="Date" hint="Today if left empty" error={s.errors.date}>
          <input className="input sm:w-[180px]" type="date" min={wo.date} max={isoDay()} value={day} onChange={(e) => setDay(e.target.value)} />
        </Field>
        <p className="text-[12px] text-fg-subtle">Issuing above the bill of materials is allowed up to the company&apos;s over-issue allowance. A large issue may wait for approval.</p>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ return materials */

export function ReturnMaterialSheet({ open, onClose, wo, material, onDone }: { open: boolean; onClose: () => void; wo: WorkOrderDetail; material: WorkOrderMaterial | null; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [qtyIn, setQtyIn] = useState("");
  const [batch, setBatch] = useState("");
  const [day, setDay] = useState("");

  useEffect(() => {
    if (!open) return;
    setQtyIn("");
    setBatch("");
    setDay("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, material?.sku]);

  if (!material) return null;
  const issued = toNumber(material.issued_qty);
  const why = !positive(qtyIn)
    ? "Enter how much comes back"
    : Number(qtyIn) > issued
      ? `Only ${fmtQty(issued)} ${material.uom} was issued`
      : material.has_batch && !batch.trim()
        ? `${material.sku} is tracked by batch; say which batch comes back`
        : batch && !BATCH_RE.test(batch)
          ? "Batch numbers use letters, digits and . _ / - only"
          : null;
  const value = positive(qtyIn) && issued ? (toNumber(material.issued_value) / issued) * Number(qtyIn) : null;

  const submit = () =>
    s.run(async () => {
      const out = await returnMaterials({
        work_order_id: wo.id,
        lines: [{ sku: material.sku, qty: qtyIn.trim(), ...(batch.trim() ? { batch_no: batch.trim() } : {}) }],
        ...(day ? { date: day } : {}),
      });
      onDone?.();
      reportOutcome(toast, out, {
        title: `${fmtQty(qtyIn)} ${material.uom} of ${material.sku} returned`,
        body: out.result?.returned_value !== undefined ? `${money(out.result.returned_value)} came back from work in progress to the stores.` : undefined,
      });
      onClose();
    });

  return (
    <Sheet open={open} onClose={onClose} title={`Return ${material.sku}`} footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Return to stores" />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          Unused {material.name} goes back to <span className="font-mono text-[12px] text-fg">{wo.materials_warehouse ?? "the materials warehouse"}</span> at the cost it went out at.{" "}
          <span className="num text-fg">{fmtQty(issued)}</span> {material.uom} is with {wo.number} now.
        </p>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={`Quantity (${material.uom})`} required error={s.errors["lines.0.qty"] ?? s.errors["lines.0"]} hint={value !== null ? `About ${money(value)}` : undefined}>
            <NumInput value={qtyIn} onChange={setQtyIn} label="Quantity to return" />
          </Field>
          {material.has_batch ? (
            <Field label="Batch" required error={s.errors["lines.0.batch_no"]}>
              <input className="input font-mono" maxLength={40} value={batch} onChange={(e) => setBatch(e.target.value.replace(/\s+/g, ""))} />
            </Field>
          ) : null}
          <Field label="Date" hint="Today if left empty" error={s.errors.date}>
            <input className="input" type="date" min={wo.date} max={isoDay()} value={day} onChange={(e) => setDay(e.target.value)} />
          </Field>
        </div>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ finish a quantity */

export function FinishSheet({ open, onClose, wo, onDone }: { open: boolean; onClose: () => void; wo: WorkOrderDetail; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const last = wo.routed ? wo.operations[wo.operations.length - 1] : undefined;
  const remaining = Math.max(0, Math.min(toNumber(wo.qty), last ? toNumber(last.qty_good) : Infinity) - toNumber(wo.qty_done));
  const [qtyIn, setQtyIn] = useState("");
  const [batch, setBatch] = useState("");
  const [made, setMade] = useState("");
  const [expiry, setExpiry] = useState("");
  const [day, setDay] = useState("");

  useEffect(() => {
    if (!open) return;
    setQtyIn(remaining ? String(remaining) : "");
    setBatch("");
    setMade("");
    setExpiry("");
    setDay("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const why = !positive(qtyIn)
    ? "Enter how many were made"
    : Number(qtyIn) > remaining
      ? last
        ? `Step ${last.seq} has passed ${fmtQty(remaining)} ${wo.item.uom} that can be received`
        : `${fmtQty(remaining)} ${wo.item.uom} is left to make on this order`
      : wo.has_batch && !batch.trim()
        ? `${wo.item.sku} is tracked by batch; enter the batch number`
        : batch && !BATCH_RE.test(batch)
          ? "Batch numbers use letters, digits and . _ / - only"
          : made && expiry && expiry <= made
            ? "The expiry date must be after the manufacture date"
            : null;

  const submit = () =>
    s.run(async () => {
      const out = await completeWorkOrder({
        work_order_id: wo.id,
        qty: qtyIn.trim(),
        ...(day ? { date: day } : {}),
        ...(wo.has_batch && batch.trim() ? { batch_no: batch.trim() } : {}),
        ...(wo.has_batch && made ? { mfg_date: made } : {}),
        ...(wo.has_batch && expiry ? { expiry_date: expiry } : {}),
      });
      onDone?.();
      const r = out.result;
      reportOutcome(toast, out, {
        title: `${fmtQty(qtyIn)} ${wo.item.uom} of ${wo.item.sku} received`,
        body: r?.value !== undefined ? `Valued at ${money(r.value)}${r.unit_cost ? `, ${money(r.unit_cost)} a unit` : ""}.${r.status === "completed" ? ` ${wo.number} is complete.` : ""}` : undefined,
      });
      onClose();
    });

  return (
    <Sheet open={open} onClose={onClose} title={`Finish on ${wo.number}`} footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Receive finished goods" />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          Finished {wo.item.name} goes into <span className="font-mono text-[12px] text-fg">{wo.finished_warehouse ?? "the finished goods warehouse"}</span>. Its cost is the share of materials in work
          in progress for this quantity plus {last ? "the same share of the hours confirmed on its operations" : "the conversion cost from the BOM"}.
        </p>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={`Quantity made (${wo.item.uom})`} required hint={last ? `${fmtQty(remaining)} passed the last step` : `${fmtQty(remaining)} left to make`} error={s.errors.qty}>
            <NumInput value={qtyIn} onChange={setQtyIn} label="Quantity made" invalid={!!s.errors.qty} />
          </Field>
          <Field label="Date" hint="Today if left empty" error={s.errors.date}>
            <input className="input" type="date" min={wo.date} max={isoDay()} value={day} onChange={(e) => setDay(e.target.value)} />
          </Field>
          {wo.has_batch ? (
            <>
              <Field label="Batch" required error={s.errors.batch_no}>
                <input className="input font-mono" maxLength={40} value={batch} onChange={(e) => setBatch(e.target.value.replace(/\s+/g, ""))} aria-invalid={!!s.errors.batch_no} />
              </Field>
              <div />
              <Field label="Made on" hint="The finishing date if left empty" error={s.errors.mfg_date}>
                <input className="input" type="date" max={isoDay()} value={made} onChange={(e) => setMade(e.target.value)} />
              </Field>
              <Field label="Expires on" error={s.errors.expiry_date}>
                <input className="input" type="date" min={made || undefined} value={expiry} onChange={(e) => setExpiry(e.target.value)} />
              </Field>
            </>
          ) : null}
        </div>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ close and cancel */

export function CloseWorkOrderSheet({ open, onClose, wo, onDone }: { open: boolean; onClose: () => void; wo: WorkOrderDetail; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [reason, setReason] = useState("");
  const [day, setDay] = useState("");

  useEffect(() => {
    if (!open) return;
    setReason("");
    setDay("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const left = toNumber(wo.cost.wip);
  const shortQty = Math.max(0, toNumber(wo.qty) - toNumber(wo.qty_done));
  const why = reason.trim().length < 3 ? "Say why it is being closed" : null;

  const submit = () =>
    s.run(async () => {
      const out = await closeWorkOrder({ work_order_id: wo.id, reason: reason.trim(), ...(day ? { date: day } : {}) });
      onDone?.();
      const v = toNumber(out.result?.variance);
      reportOutcome(toast, out, {
        title: `${wo.number} closed`,
        body: Number.isFinite(v) && v !== 0 ? `${money(Math.abs(v))} was written off as a production variance.` : "Nothing was left in work in progress.",
      });
      onClose();
    });

  return (
    <Sheet open={open} onClose={onClose} title={`Close ${wo.number}`} footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Close work order" />}>
      <div className="space-y-4">
        {shortQty > 0 ? (
          <Note>
            Only {fmtQty(wo.qty_done)} of {fmtQty(wo.qty)} {wo.item.uom} was made. Closing now ends the order short; raise another work order for the rest.
          </Note>
        ) : null}
        <p className="text-[13px] text-fg-muted">
          {left ? (
            <>
              <span className="num text-fg">{money(Math.abs(left))}</span> of materials is still in work in progress. Closing writes it off as a production variance. Return unused components first if
              they can go back on the shelf. A large variance waits for a finance head to approve.
            </>
          ) : (
            "Nothing is left in work in progress, so closing posts nothing to the books."
          )}
        </p>
        <Field label="Reason" required error={s.errors.reason}>
          <input className="input" maxLength={500} placeholder="Batch done, offcuts scrapped" value={reason} onChange={(e) => setReason(e.target.value)} aria-invalid={!!s.errors.reason} />
        </Field>
        <Field label="Date" hint="Today if left empty" error={s.errors.date}>
          <input className="input sm:w-[180px]" type="date" min={wo.date} max={isoDay()} value={day} onChange={(e) => setDay(e.target.value)} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

export function CancelWorkOrderSheet({ open, onClose, wo, onDone }: { open: boolean; onClose: () => void; wo: WorkOrderDetail; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (!open) return;
    setReason("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const submit = () =>
    s.run(async () => {
      const out = await cancelWorkOrder({ work_order_id: wo.id, reason: reason.trim() });
      onDone?.();
      reportOutcome(toast, out, { title: `${wo.number} cancelled` });
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Cancel ${wo.number}`}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Keep it
          </Button>
          <Button variant="danger" loading={s.busy} disabled={reason.trim().length < 3} onClick={submit}>
            Cancel work order
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">Nothing has moved on this order yet. Cancelling keeps it on record, marked as cancelled.</p>
        <Field label="Reason" required error={s.errors.reason}>
          <input className="input" maxLength={500} placeholder="Customer cut the order" value={reason} onChange={(e) => setReason(e.target.value)} aria-invalid={!!s.errors.reason} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ BOM status */

export type BomChange = "default" | "retire" | "reactivate";

const BOM_CHANGE: Record<BomChange, { title: string; button: string; done: string }> = {
  default: { title: "Make the default", button: "Make default", done: "is now the default" },
  retire: { title: "Retire", button: "Retire BOM", done: "is retired" },
  reactivate: { title: "Reactivate", button: "Reactivate", done: "is active again" },
};

export function BomStatusSheet({ open, onClose, bom, change, onDone }: { open: boolean; onClose: () => void; bom: BomDetail; change: BomChange | null; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (!open) return;
    setReason("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, change]);

  if (!change) return null;
  const c = BOM_CHANGE[change];

  const submit = () =>
    s.run(async () => {
      const flags = change === "default" ? { is_default: true } : change === "retire" ? { is_active: false } : { is_active: true };
      const out = await setBomStatus({ code: bom.code, ...flags, reason: reason.trim() });
      onDone?.();
      reportOutcome(toast, out, { title: `BOM ${bom.code} ${c.done}` });
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`${c.title}: ${bom.code}`}
      footer={<Footer why={reason.trim().length < 3 ? "Say why" : null} onClose={onClose} busy={s.busy} onSubmit={submit} label={c.button} variant={change === "retire" ? "danger" : "primary"} />}
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          {change === "default"
            ? `New work orders for ${bom.item.sku} will use ${bom.code}. Work orders already raised keep their BOM.`
            : change === "retire"
              ? `${bom.code} can no longer be used on new work orders${bom.is_default ? `, and ${bom.item.sku} is left without a default BOM until you choose another` : ""}. Work orders already raised keep it.`
              : `${bom.code} can be used on new work orders again. Make it the default separately if you want it used by default.`}
        </p>
        <Field label="Reason" required error={s.errors.reason}>
          <input className="input" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} aria-invalid={!!s.errors.reason} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}
