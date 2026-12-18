"use client";

import { Plus, Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { Fragment, useEffect, useMemo, useState } from "react";
import { ApiError, createStockEntry, getStock, listBatches, listWarehouses, type StockEntryLineIn } from "@/lib/api";
import { isoDay, money, qty as fmtQty, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { ReasonCode, StockEntryKind, StockRow } from "@/lib/types";
import { reportOutcome } from "./books";
import { entryKindLabel, inventoryOff, InventoryOff, REASON_OPTIONS, WarehouseSelect } from "./stock";
import { useToast } from "./toast";
import { Button, Field, InlineError, Sheet, Spinner, Tabs } from "./ui";

interface Line {
  sku: string;
  qty: string;
  rate: string;
  batch: string;
  mfg: string;
  expiry: string;
}

const emptyLine = (): Line => ({ sku: "", qty: "", rate: "", batch: "", mfg: "", expiry: "" });

const KINDS: { value: StockEntryKind; label: string }[] = [
  { value: "receipt", label: "Receipt" },
  { value: "transfer", label: "Transfer" },
  { value: "adjustment", label: "Adjustment" },
];

/** Digits and one decimal point, at most `places` decimals; a leading minus when `signed`. */
function cleanNumber(v: string, places: number, signed = false): string {
  const neg = signed && v.trim().startsWith("-");
  const s = v.replace(/[^0-9.]/g, "");
  const [whole, ...rest] = s.split(".");
  const out = rest.length ? `${whole}.${rest.join("").slice(0, places)}` : whole;
  return neg ? `-${out}` : out;
}

const isNum = (v: string) => /^-?(\d+\.?\d*|\.\d+)$/.test(v.trim());

export function NewStockEntrySheet({ open, onClose, initialKind = "receipt" }: { open: boolean; onClose: () => void; initialKind?: StockEntryKind }) {
  const toast = useToast();
  const router = useRouter();
  const warehouses = useApi(open ? () => listWarehouses() : null, [open]);
  const stock = useApi(open ? () => getStock() : null, [open]);
  const batches = useApi(open ? () => listBatches() : null, [open]);

  const [kind, setKind] = useState<StockEntryKind>(initialKind);
  const [day, setDay] = useState("");
  const [purpose, setPurpose] = useState<"purchase" | "opening">("purchase");
  const [warehouse, setWarehouse] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [supplier, setSupplier] = useState("");
  const [reference, setReference] = useState("");
  const [reason, setReason] = useState("");
  const [reasonCode, setReasonCode] = useState<ReasonCode>("damaged");
  const [counted, setCounted] = useState(true);
  const [lines, setLines] = useState<Line[]>([emptyLine()]);
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setKind(initialKind);
    setDay("");
    setWarehouse("");
    setPurpose("purchase");
    setFrom("");
    setTo("");
    setSupplier("");
    setReference("");
    setReason("");
    setReasonCode("damaged");
    setCounted(true);
    setLines([emptyLine()]);
    setErrors({});
    setFormError(null);
  }, [open, initialKind]);

  const active = useMemo(() => (warehouses.data ?? []).filter((w) => w.is_active), [warehouses.data]);
  const defaultCode = active.find((w) => w.is_default)?.code ?? active[0]?.code ?? "";

  useEffect(() => {
    if (open && !warehouse && defaultCode) setWarehouse(defaultCode);
  }, [open, warehouse, defaultCode]);

  const items = useMemo(() => stock.data?.items ?? [], [stock.data]);
  const bySku = useMemo(() => new Map(items.map((i) => [i.sku, i])), [items]);

  /** Where stock leaves from (transfer) or is counted (adjustment). */
  const sourceWh = kind === "transfer" ? from : warehouse;
  const onHand = (it: StockRow | undefined) => (it ? toNumber(it.warehouses.find((w) => w.code === sourceWh)?.qty ?? 0) : 0);

  const batchOptions = (sku: string) => {
    const rows = (batches.data?.batches ?? []).filter((b) => b.sku === sku && (kind === "receipt" || !sourceWh || b.warehouse === sourceWh));
    return Array.from(new Set(rows.map((b) => b.batch)));
  };

  const setLine = (i: number, patch: Partial<Line>) => setLines((ls) => ls.map((l, j) => (j === i ? { ...l, ...patch } : l)));
  const used = useMemo(() => lines.map((l, i) => ({ l, i })).filter(({ l }) => l.sku || l.qty || l.rate || l.batch), [lines]);

  const why = useMemo((): string | null => {
    if (kind === "transfer") {
      if (!from || !to) return "Choose where the stock moves from and to";
      if (from === to) return "Choose two different warehouses";
    } else if (!warehouse) return "Choose a warehouse";
    if (kind === "adjustment" && reason.trim().length < 5) return "Say why the stock is being adjusted (at least 5 characters)";
    if (!used.length) return "Add at least one item";
    const seen = new Set<string>();
    for (const { l, i } of used) {
      const n = i + 1;
      const it = bySku.get(l.sku);
      if (!it) return `Line ${n}: choose an item`;
      if (!l.qty.trim() || !isNum(l.qty)) return `Line ${n}: enter a quantity`;
      const q = Number(l.qty);
      if (kind === "adjustment") {
        if (counted && q < 0) return `Line ${n}: a counted quantity can't be negative`;
        if (!counted && q === 0) return `Line ${n}: the change can't be zero`;
      } else if (q <= 0) return `Line ${n}: the quantity must be more than zero`;
      if (kind === "receipt" && (!l.rate.trim() || !isNum(l.rate))) return `Line ${n}: enter the unit cost`;
      if (it.has_batch && !l.batch.trim()) return `Line ${n}: ${it.sku} is tracked by batch; enter the batch number`;
      if (l.batch.trim() && !/^[A-Za-z0-9._/-]+$/.test(l.batch.trim())) return `Line ${n}: batch numbers use letters, digits and . _ / - only`;
      if (kind === "receipt" && l.mfg && l.expiry && l.expiry <= l.mfg) return `Line ${n}: the expiry date must be after the manufacture date`;
      const key = `${l.sku}|${l.batch.trim()}`;
      if (seen.has(key)) return `Line ${n}: ${it.sku} is already on another line; combine them`;
      seen.add(key);
    }
    return null;
  }, [kind, from, to, warehouse, reason, used, bySku, counted]);

  const total = useMemo(
    () => (kind === "receipt" ? used.reduce((s, { l }) => s + (isNum(l.qty) && isNum(l.rate) ? Number(l.qty) * Number(l.rate) : 0), 0) : null),
    [kind, used],
  );

  const submit = async () => {
    if (why) return;
    setBusy(true);
    setFormError(null);
    setErrors({});
    const payloadLines: StockEntryLineIn[] = used.map(({ l }) => {
      const it = bySku.get(l.sku);
      const out: StockEntryLineIn = { sku: l.sku };
      if (kind === "adjustment" && counted) out.counted_qty = l.qty.trim();
      else out.qty = l.qty.trim();
      if (kind === "receipt") out.rate = l.rate.trim();
      if (it?.has_batch && l.batch.trim()) out.batch_no = l.batch.trim();
      if (kind === "receipt" && it?.has_batch) {
        if (l.mfg) out.mfg_date = l.mfg;
        if (l.expiry) out.expiry_date = l.expiry;
      }
      return out;
    });
    try {
      const out = await createStockEntry({
        kind,
        ...(day ? { date: day } : {}),
        ...(kind === "receipt" ? { purpose } : {}),
        ...(kind === "transfer" ? { from_warehouse: from, to_warehouse: to } : { warehouse }),
        ...(kind === "receipt" && purpose === "purchase" && supplier.trim() ? { supplier: supplier.trim() } : {}),
        ...(reference.trim() ? { reference: reference.trim() } : {}),
        ...(kind === "adjustment" ? { reason: reason.trim(), reason_code: reasonCode } : {}),
        lines: payloadLines,
      });
      const ran = reportOutcome(toast, out, {
        title: out.result?.number ? `${entryKindLabel(kind, purpose)} ${out.result.number} drafted` : "Stock entry drafted",
        body: "Nothing moves until it is submitted.",
      });
      onClose();
      if (ran && out.result?.id) router.push(`/stock/entries/${out.result.id}`);
    } catch (e) {
      if (e instanceof ApiError) {
        const mapped: Record<string, string> = {};
        for (const [k, v] of Object.entries(e.fieldErrors)) {
          const m = /^lines\.(\d+)(\..+)?$/.exec(k);
          mapped[m ? `lines.${used[Number(m[1])]?.i ?? m[1]}` : k] = v;
        }
        setErrors(mapped);
        setFormError(e.friendly);
      } else setFormError(String(e));
    } finally {
      setBusy(false);
    }
  };

  const loading = warehouses.loading || stock.loading;
  const loadError = warehouses.error ?? stock.error;
  const qtyHeader = kind === "adjustment" ? (counted ? "Counted" : "Change") : "Qty";
  const cols = kind === "receipt" ? 5 : 4;

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="New stock entry"
      width="max-w-3xl"
      footer={
        <>
          <span className="mr-auto text-[12px] text-fg-subtle">{loading || loadError ? null : why}</span>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={busy} onClick={submit} disabled={!!why || loading || !!loadError}>
            Save draft
          </Button>
        </>
      }
    >
      {loading ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : loadError ? (
        inventoryOff(loadError) ? (
          <InventoryOff />
        ) : (
          <InlineError>{loadError.friendly}</InlineError>
        )
      ) : (
        <div className="space-y-5">
          <Tabs value={kind} onChange={setKind} tabs={KINDS} />
          <p className="-mt-2 text-[13px] text-fg-muted">
            {kind === "receipt"
              ? "Goods coming in: a purchase from a supplier, or the stock you hold when you start."
              : kind === "transfer"
                ? "Goods moving between two warehouses. The value stays the same."
                : "Bring the books in line with a physical count, or write off damaged or lost goods."}
          </p>

          {kind === "receipt" ? (
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Purpose" required error={errors.purpose}>
                <select className="input" value={purpose} onChange={(e) => setPurpose(e.target.value as "purchase" | "opening")}>
                  <option value="purchase">Purchase</option>
                  <option value="opening">Opening stock</option>
                </select>
              </Field>
              <Field label="Into warehouse" required error={errors.warehouse}>
                <WarehouseSelect warehouses={warehouses.data ?? []} activeOnly value={warehouse} onChange={setWarehouse} placeholder="Choose a warehouse" invalid={!!errors.warehouse} />
              </Field>
              {purpose === "purchase" ? (
                <Field label="Supplier" error={errors.supplier}>
                  <input className="input" maxLength={200} value={supplier} onChange={(e) => setSupplier(e.target.value)} />
                </Field>
              ) : null}
              <Field label="Reference" hint={purpose === "purchase" ? "Supplier's challan or bill number" : undefined} error={errors.reference}>
                <input className="input" maxLength={80} value={reference} onChange={(e) => setReference(e.target.value)} />
              </Field>
            </div>
          ) : kind === "transfer" ? (
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="From warehouse" required error={errors.from_warehouse}>
                <WarehouseSelect warehouses={warehouses.data ?? []} activeOnly value={from} onChange={setFrom} placeholder="Choose a warehouse" invalid={!!errors.from_warehouse} />
              </Field>
              <Field label="To warehouse" required error={errors.to_warehouse}>
                <WarehouseSelect warehouses={(warehouses.data ?? []).filter((w) => w.code !== from)} activeOnly value={to} onChange={setTo} placeholder="Choose a warehouse" invalid={!!errors.to_warehouse} />
              </Field>
              <Field label="Reference" hint="Transfer note or vehicle number, if any" error={errors.reference}>
                <input className="input" maxLength={80} value={reference} onChange={(e) => setReference(e.target.value)} />
              </Field>
            </div>
          ) : (
            <div className="space-y-4">
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Warehouse" required error={errors.warehouse}>
                  <WarehouseSelect warehouses={warehouses.data ?? []} activeOnly value={warehouse} onChange={setWarehouse} placeholder="Choose a warehouse" invalid={!!errors.warehouse} />
                </Field>
                <Field label="Reference" hint="Count sheet number, if any" error={errors.reference}>
                  <input className="input" maxLength={80} value={reference} onChange={(e) => setReference(e.target.value)} />
                </Field>
              </div>
              <div className="grid gap-4 sm:grid-cols-[200px_1fr]">
                <Field label="Reason code" required hint={REASON_OPTIONS.find((o) => o.value === reasonCode)?.hint} error={errors.reason_code}>
                  <select className="input" value={reasonCode} onChange={(e) => setReasonCode(e.target.value as ReasonCode)}>
                    {REASON_OPTIONS.map((o) => (
                      <option key={o.value} value={o.value}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                </Field>
                <Field label="Reason" required error={errors.reason}>
                  <input className="input" maxLength={500} placeholder="Two cartons crushed while unloading" value={reason} onChange={(e) => setReason(e.target.value)} aria-invalid={!!errors.reason} />
                </Field>
              </div>
              <p className="-mt-2 text-[12px] text-fg-subtle">For a full warehouse count, use Counts instead: it freezes book quantities and posts the differences in one go.</p>
              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[13px]">
                <span className="text-fg-muted">Enter</span>
                <label className="inline-flex items-center gap-1.5">
                  <input type="radio" name="adj-mode" checked={counted} onChange={() => setCounted(true)} className="accent-[var(--accent)]" />
                  what was counted
                </label>
                <label className="inline-flex items-center gap-1.5">
                  <input type="radio" name="adj-mode" checked={!counted} onChange={() => setCounted(false)} className="accent-[var(--accent)]" />
                  the change, plus or minus
                </label>
              </div>
            </div>
          )}

          <Field label="Date" hint="Today if left empty" error={errors.date}>
            <input className="input sm:w-[180px]" type="date" max={isoDay()} value={day} onChange={(e) => setDay(e.target.value)} aria-invalid={!!errors.date} />
          </Field>

          <div>
            <div className="mb-1.5 flex items-center justify-between">
              <span className="text-[13px] font-medium text-fg-muted">
                Items<span className="text-accent"> *</span>
              </span>
              {errors.lines ? <span className="text-[12px] text-danger">{errors.lines}</span> : null}
            </div>
            {!items.length ? (
              <div className="rounded-md border border-line px-3 py-6 text-center text-[13px] text-fg-muted">No stocked items yet. Mark an item as stocked first.</div>
            ) : (
              <div className="overflow-x-auto rounded-md border border-line">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Item</th>
                      {kind !== "receipt" ? <th className="num w-28">On hand</th> : null}
                      <th className="num w-32">{qtyHeader}</th>
                      {kind === "receipt" ? <th className="num w-32">Unit cost</th> : null}
                      {kind === "receipt" ? <th className="num w-32">Value</th> : null}
                      <th className="w-8" />
                    </tr>
                  </thead>
                  <tbody>
                    {lines.map((l, i) => {
                      const it = bySku.get(l.sku);
                      const err = errors[`lines.${i}`];
                      const value = isNum(l.qty) && isNum(l.rate) ? Number(l.qty) * Number(l.rate) : null;
                      const listId = `batches-${i}`;
                      return (
                        <Fragment key={i}>
                          <tr>
                            <td className="min-w-[220px] py-1.5">
                              <select
                                className="input h-7 text-[13px]"
                                value={l.sku}
                                onChange={(e) => setLine(i, { sku: e.target.value, batch: "", mfg: "", expiry: "" })}
                                aria-invalid={!!err}
                                aria-label={`Item for line ${i + 1}`}
                              >
                                <option value="">Choose an item</option>
                                {items.map((x) => (
                                  <option key={x.sku} value={x.sku}>
                                    {x.sku} {x.name}
                                  </option>
                                ))}
                              </select>
                              {err ? <div className="mt-0.5 text-[11px] text-danger">{err}</div> : null}
                            </td>
                            {kind !== "receipt" ? (
                              <td className="num py-1.5 text-fg-muted">
                                {it && sourceWh ? (
                                  <>
                                    {fmtQty(onHand(it))}
                                    <span className="ml-1 font-sans text-[12px] text-fg-subtle">{it.uom}</span>
                                  </>
                                ) : (
                                  "—"
                                )}
                              </td>
                            ) : null}
                            <td className="py-1.5">
                              <input
                                className="input h-7 text-right font-mono text-[13px] tabular-nums"
                                inputMode="decimal"
                                aria-label={`${qtyHeader} for line ${i + 1}`}
                                placeholder={kind === "adjustment" && !counted ? "-2 or 5" : undefined}
                                value={l.qty}
                                onChange={(e) => setLine(i, { qty: cleanNumber(e.target.value, 3, kind === "adjustment" && !counted) })}
                              />
                            </td>
                            {kind === "receipt" ? (
                              <td className="py-1.5">
                                <input
                                  className="input h-7 text-right font-mono text-[13px] tabular-nums"
                                  inputMode="decimal"
                                  aria-label={`Unit cost for line ${i + 1}`}
                                  placeholder={it?.avg_cost ? fmtQty(it.avg_cost) : undefined}
                                  title={it?.avg_cost ? `Average cost now ${money(it.avg_cost)}` : undefined}
                                  value={l.rate}
                                  onChange={(e) => setLine(i, { rate: cleanNumber(e.target.value, 4) })}
                                />
                              </td>
                            ) : null}
                            {kind === "receipt" ? <td className="num py-1.5 text-fg-muted">{value !== null ? money(value) : "—"}</td> : null}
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
                          {it?.has_batch ? (
                            <tr>
                              <td colSpan={cols} className="bg-bg-subtle py-1.5">
                                <div className="flex flex-wrap items-center gap-2 pl-3 text-[12px] text-fg-muted">
                                  <span>Batch</span>
                                  <input
                                    className="input h-7 w-36 font-mono text-[13px]"
                                    maxLength={40}
                                    list={listId}
                                    aria-label={`Batch for line ${i + 1}`}
                                    value={l.batch}
                                    onChange={(e) => setLine(i, { batch: e.target.value.replace(/\s+/g, "") })}
                                  />
                                  <datalist id={listId}>
                                    {batchOptions(l.sku).map((b) => (
                                      <option key={b} value={b} />
                                    ))}
                                  </datalist>
                                  {kind === "receipt" ? (
                                    <>
                                      <span className="ml-2">Made</span>
                                      <input className="input h-7 w-[150px] text-[13px]" type="date" max={isoDay()} aria-label={`Manufacture date for line ${i + 1}`} value={l.mfg} onChange={(e) => setLine(i, { mfg: e.target.value })} />
                                      <span className="ml-2">Expires</span>
                                      <input className="input h-7 w-[150px] text-[13px]" type="date" min={l.mfg || undefined} aria-label={`Expiry date for line ${i + 1}`} value={l.expiry} onChange={(e) => setLine(i, { expiry: e.target.value })} />
                                    </>
                                  ) : null}
                                </div>
                              </td>
                            </tr>
                          ) : null}
                        </Fragment>
                      );
                    })}
                  </tbody>
                  {kind === "receipt" ? (
                    <tfoot>
                      <tr>
                        <td colSpan={3} className="border-t border-line px-3 py-2 text-[13px] font-medium">
                          Total
                        </td>
                        <td className="num border-t border-line px-3 py-2 font-medium">{money(total ?? 0)}</td>
                        <td className="border-t border-line" />
                      </tr>
                    </tfoot>
                  ) : null}
                </table>
              </div>
            )}
            <div className="mt-2">
              <button type="button" onClick={() => setLines((ls) => [...ls, emptyLine()])} className="inline-flex items-center gap-1 text-[13px] font-medium text-fg-muted hover:text-fg">
                <Plus className="size-3.5" /> Add line
              </button>
            </div>
          </div>

          <p className="text-[12px] text-fg-subtle">
            This saves a draft. Nothing moves and nothing is posted to the books until the entry is submitted.
            {kind === "receipt" && purpose === "purchase" ? " A purchase receipt posts to goods received not invoiced until the supplier's bill arrives." : ""}
          </p>
          <InlineError>{formError}</InlineError>
        </div>
      )}
    </Sheet>
  );
}
