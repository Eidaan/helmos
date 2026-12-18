"use client";

import { Check, Minus, Plus, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { ApiError, cancelStockCount, createStockCount, recordInspection, scrapRejected, setItemStock } from "@/lib/api";
import { isoDay, money, qty, toNumber } from "@/lib/format";
import type { InspectionCheckResult, InspectionLotRow, StockCountDetail, StockItem, Warehouse } from "@/lib/types";
import { reportOutcome } from "./books";
import { Note } from "./books-actions";
import { WarehouseSelect } from "./stock";
import { useToast } from "./toast";
import { Button, Field, InlineError, Sheet } from "./ui";

/* ------------------------------------------------------------------ shared */

function useSheetState(open: boolean) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  useEffect(() => {
    if (!open) return;
    setBusy(false);
    setError(null);
    setFieldErrors({});
  }, [open]);
  const fail = (e: unknown) => {
    if (e instanceof ApiError) {
      setFieldErrors(e.fieldErrors);
      setError(e.friendly);
    } else setError(String(e));
  };
  return { busy, setBusy, error, setError, fieldErrors, fail };
}

/** A decimal typed by hand: digits and one point, up to three places. */
function cleanQty(v: string): string {
  const s = v.replace(/[^0-9.]/g, "");
  const [a, ...rest] = s.split(".");
  return rest.length ? `${a}.${rest.join("").slice(0, 3)}` : a;
}

const CHECK_PRESETS = ["Visual condition", "Quantity matches the challan", "Packing and labels", "Moisture", "Grade and size", "Expiry date"];
const DEFECTS = ["Damaged in transit", "Wrong grade", "Short shipped", "Moisture or mould", "Wrong item", "Near expiry", "Poor packing"];

/* ------------------------------------------------------------------ record an inspection decision */

export function RecordInspectionSheet({ open, onClose, lot, onDone }: { open: boolean; onClose: () => void; lot: InspectionLotRow; onDone?: () => void }) {
  const toast = useToast();
  const st = useSheetState(open);
  const [accepted, setAccepted] = useState("");
  const [checks, setChecks] = useState<InspectionCheckResult[]>([]);
  const [defect, setDefect] = useState("");
  const [notes, setNotes] = useState("");

  useEffect(() => {
    if (!open) return;
    setAccepted(String(toNumber(lot.qty)));
    setChecks(CHECK_PRESETS.slice(0, 3).map((name) => ({ name, result: "pass", note: "" })));
    setDefect("");
    setNotes("");
  }, [open, lot.qty]);

  const total = toNumber(lot.qty);
  const acc = accepted === "" ? NaN : toNumber(accepted);
  const rej = Number.isFinite(acc) ? Math.round((total - acc) * 1000) / 1000 : NaN;
  const anyFail = checks.some((c) => c.result === "fail");
  const valid = Number.isFinite(acc) && acc >= 0 && acc <= total && (rej === 0 || defect.trim() || anyFail) && checks.every((c) => c.name.trim().length >= 2);

  const setCheck = (i: number, patch: Partial<InspectionCheckResult>) => setChecks((cs) => cs.map((c, j) => (j === i ? { ...c, ...patch } : c)));

  const submit = async () => {
    st.setBusy(true);
    st.setError(null);
    try {
      const out = await recordInspection({
        lot_id: lot.id,
        accepted_qty: String(acc),
        rejected_qty: String(rej),
        checks: checks.map((c) => ({ ...c, name: c.name.trim(), note: c.note.trim() })),
        defect: defect.trim(),
        notes: notes.trim(),
      });
      onDone?.();
      reportOutcome(toast, out, {
        title: `${lot.number} decided`,
        body: rej > 0 ? `${qty(acc)} ${lot.uom} is free to use and ${qty(rej)} is blocked until it goes back to the supplier or is scrapped.` : `All ${qty(acc)} ${lot.uom} is free to use.`,
      });
      onClose();
    } catch (e) {
      st.fail(e);
    } finally {
      st.setBusy(false);
    }
  };

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Record the inspection of ${lot.number}`}
      width="max-w-2xl"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Not now
          </Button>
          <Button variant="primary" loading={st.busy} disabled={!valid} onClick={submit}>
            <Check className="size-3.5" /> Record decision
          </Button>
        </>
      }
    >
      <div className="space-y-5">
        <p className="text-[13px] text-fg-muted">
          {qty(lot.qty)} {lot.uom} of <span className="text-fg">{lot.name}</span> arrived in {lot.warehouse}
          {lot.supplier ? <> from {lot.supplier}</> : null} and is held in quality inspection. Accepted stock becomes free to sell or use; rejected stock stays blocked.
        </p>

        <div className="grid grid-cols-2 gap-3">
          <Field label={`Accepted (${lot.uom})`} required error={st.fieldErrors.accepted_qty}>
            <div className="flex items-center gap-1">
              <input className="input num" inputMode="decimal" value={accepted} onChange={(e) => setAccepted(cleanQty(e.target.value))} aria-invalid={!!st.fieldErrors.accepted_qty} />
              <Button variant="ghost" onClick={() => setAccepted(String(total))} title="Accept everything">
                All
              </Button>
            </div>
          </Field>
          <Field label={`Rejected (${lot.uom})`} hint="The rest of the lot">
            <div className={`input num flex items-center ${rej > 0 ? "text-danger" : "text-fg-muted"}`}>{Number.isFinite(rej) && rej >= 0 ? qty(rej) : "—"}</div>
          </Field>
        </div>

        <div>
          <div className="mb-2 flex items-center justify-between">
            <span className="text-[13px] font-medium">Checks</span>
            <Button variant="ghost" onClick={() => setChecks((cs) => [...cs, { name: CHECK_PRESETS.find((p) => !cs.some((c) => c.name === p)) ?? "", result: "pass", note: "" }])} disabled={checks.length >= 20}>
              <Plus className="size-3.5" /> Add check
            </Button>
          </div>
          <div className="space-y-2">
            {checks.map((c, i) => (
              <div key={i} className="grid grid-cols-[1fr_auto_1fr_auto] items-center gap-2">
                <input className="input" value={c.name} maxLength={60} placeholder="What was checked" onChange={(e) => setCheck(i, { name: e.target.value })} list="qc-checks" />
                <div className="flex overflow-hidden rounded-md border border-line text-[12px]">
                  {(["pass", "fail"] as const).map((r) => (
                    <button
                      key={r}
                      type="button"
                      onClick={() => setCheck(i, { result: r })}
                      className={`px-2.5 py-1.5 transition-colors ${c.result === r ? (r === "pass" ? "bg-ok-soft text-ok" : "bg-danger-soft text-danger") : "text-fg-muted hover:bg-bg-subtle"}`}
                    >
                      {r === "pass" ? "Pass" : "Fail"}
                    </button>
                  ))}
                </div>
                <input className="input" value={c.note} maxLength={200} placeholder="Note" onChange={(e) => setCheck(i, { note: e.target.value })} />
                <button type="button" className="rounded p-1 text-fg-subtle hover:text-fg" onClick={() => setChecks((cs) => cs.filter((_, j) => j !== i))} aria-label="Remove check">
                  <Minus className="size-3.5" />
                </button>
              </div>
            ))}
            <datalist id="qc-checks">
              {CHECK_PRESETS.map((p) => (
                <option key={p} value={p} />
              ))}
            </datalist>
          </div>
        </div>

        <Field label="Defect" required={rej > 0 && !anyFail} hint={rej > 0 ? "Why part of the lot was rejected" : undefined} error={st.fieldErrors.defect}>
          <input className="input" maxLength={40} list="qc-defects" value={defect} onChange={(e) => setDefect(e.target.value)} placeholder={rej > 0 ? "Damaged in transit" : "None"} />
          <datalist id="qc-defects">
            {DEFECTS.map((p) => (
              <option key={p} value={p} />
            ))}
          </datalist>
        </Field>
        <Field label="Notes">
          <textarea className="input min-h-[64px]" maxLength={500} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
        {rej > 0 ? <Note tone="neutral">Rejected stock is not moved. It stays in {lot.warehouse} as blocked stock until you return it to the supplier from the goods receipt, or scrap it here.</Note> : null}
        <InlineError>{st.error}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ scrap rejected stock */

export function ScrapRejectedSheet({ open, onClose, lot, onDone }: { open: boolean; onClose: () => void; lot: InspectionLotRow; onDone?: () => void }) {
  const toast = useToast();
  const st = useSheetState(open);
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  useEffect(() => {
    if (!open) return;
    setAmount(String(toNumber(lot.rejected_left)));
    setReason("");
  }, [open, lot.rejected_left]);

  const left = toNumber(lot.rejected_left);
  const n = toNumber(amount);
  const value = n * toNumber(lot.rate);
  const valid = n > 0 && n <= left && reason.trim().length >= 3;

  const submit = async () => {
    st.setBusy(true);
    st.setError(null);
    try {
      const out = await scrapRejected({ lot_id: lot.id, qty: String(n), reason: reason.trim() });
      onDone?.();
      reportOutcome(toast, out, { title: `${qty(n)} ${lot.uom} scrapped`, body: `${money(value)} is written off to Stock written off.` });
      onClose();
    } catch (e) {
      st.fail(e);
    } finally {
      st.setBusy(false);
    }
  };

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Scrap rejected stock from ${lot.number}`}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Keep it
          </Button>
          <Button variant="danger" loading={st.busy} disabled={!valid} onClick={submit}>
            Scrap {n > 0 ? `${qty(n)} ${lot.uom}` : ""}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          {qty(left)} {lot.uom} is blocked. Scrapping takes it out of stock and writes off its cost: Dr Stock written off, Cr Inventory.
        </p>
        <Field label={`Quantity (${lot.uom})`} required error={st.fieldErrors.qty}>
          <input className="input num" inputMode="decimal" value={amount} onChange={(e) => setAmount(cleanQty(e.target.value))} />
        </Field>
        <Field label="Reason" required error={st.fieldErrors.reason}>
          <input className="input" maxLength={200} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Supplier will not take it back" />
        </Field>
        <div className="flex items-center justify-between rounded-md border border-line px-3 py-2 text-[13px]">
          <span className="text-fg-muted">Write-off value</span>
          <span className="num font-medium">{money(value)}</span>
        </div>
        {value > 10000 ? <Note>Scrapping more than ₹10,000 of stock goes to a finance head for approval first.</Note> : null}
        <InlineError>{st.error}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ open a physical count */

export function NewStockCountSheet({ open, onClose, warehouses, onDone }: { open: boolean; onClose: () => void; warehouses: Warehouse[]; onDone?: (id: string) => void }) {
  const toast = useToast();
  const st = useSheetState(open);
  const active = useMemo(() => warehouses.filter((w) => w.is_active), [warehouses]);
  const [warehouse, setWarehouse] = useState("");
  const [day, setDay] = useState(isoDay());
  const [notes, setNotes] = useState("");
  useEffect(() => {
    if (!open) return;
    setWarehouse(active[0]?.code ?? "");
    setDay(isoDay());
    setNotes("");
  }, [open, active]);

  const submit = async () => {
    st.setBusy(true);
    st.setError(null);
    try {
      const out = await createStockCount({ warehouse: warehouse || undefined, date: day, notes: notes.trim() });
      if (reportOutcome(toast, out, { title: `Count ${out.result?.number} opened`, body: `${out.result?.lines ?? 0} lines to count. Book quantities are frozen as of now.` }) && out.result) onDone?.(out.result.id);
      onClose();
    } catch (e) {
      st.fail(e);
    } finally {
      st.setBusy(false);
    }
  };

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="New physical count"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Not now
          </Button>
          <Button variant="primary" loading={st.busy} disabled={!day} onClick={submit}>
            Open count
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          Helmos lists every item the warehouse holds, batch by batch, and freezes its book quantity now. Count the shelves, enter what you find, then post: the differences go to the books as one
          adjustment.
        </p>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Warehouse" required error={st.fieldErrors.warehouse}>
            <WarehouseSelect warehouses={active} value={warehouse} onChange={setWarehouse} label="Warehouse" />
          </Field>
          <Field label="Count date" required error={st.fieldErrors.date}>
            <input className="input" type="date" max={isoDay()} value={day} onChange={(e) => setDay(e.target.value)} />
          </Field>
        </div>
        <Field label="Notes">
          <input className="input" maxLength={500} value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Year-end count, racks A to D" />
        </Field>
        <Note tone="neutral">Only one count can be open per warehouse. Stock that moves while the count is open is flagged on its line, so you can recount it.</Note>
        <InlineError>{st.error}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ cancel a count */

export function CancelStockCountSheet({ open, onClose, count, onDone }: { open: boolean; onClose: () => void; count: StockCountDetail; onDone?: () => void }) {
  const toast = useToast();
  const st = useSheetState(open);
  const [reason, setReason] = useState("");
  useEffect(() => {
    if (open) setReason("");
  }, [open]);
  const submit = async () => {
    st.setBusy(true);
    st.setError(null);
    try {
      const out = await cancelStockCount({ count_id: count.id, reason: reason.trim() });
      onDone?.();
      reportOutcome(toast, out, { title: `Count ${count.number} cancelled`, body: "Nothing was posted. The count stays on record." });
      onClose();
    } catch (e) {
      st.fail(e);
    } finally {
      st.setBusy(false);
    }
  };
  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Cancel ${count.number}`}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Keep it
          </Button>
          <Button variant="danger" loading={st.busy} disabled={reason.trim().length < 3} onClick={submit}>
            <X className="size-3.5" /> Cancel count
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">The count has not touched stock or the books. Cancelling frees the warehouse for a new count.</p>
        <Field label="Reason" required error={st.fieldErrors.reason}>
          <input className="input" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Started on the wrong warehouse" />
        </Field>
        <InlineError>{st.error}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ item stock settings */

export function ItemStockSettingsSheet({ open, onClose, item, onDone }: { open: boolean; onClose: () => void; item: StockItem; onDone?: () => void }) {
  const toast = useToast();
  const st = useSheetState(open);
  const [reorderLevel, setReorderLevel] = useState("");
  const [reorderQty, setReorderQty] = useState("");
  const [lead, setLead] = useState("");
  const [shelf, setShelf] = useState("");
  const [inspect, setInspect] = useState(false);
  useEffect(() => {
    if (!open) return;
    setReorderLevel(item.reorder_level !== null ? String(toNumber(item.reorder_level)) : "");
    setReorderQty(item.reorder_qty !== null ? String(toNumber(item.reorder_qty)) : "");
    setLead(item.lead_time_days !== null ? String(item.lead_time_days) : "");
    setShelf(item.shelf_life_days !== null ? String(item.shelf_life_days) : "");
    setInspect(!!item.inspect_on_receipt);
  }, [open, item]);

  const submit = async () => {
    st.setBusy(true);
    st.setError(null);
    try {
      const out = await setItemStock({
        item_id: item.id,
        reorder_level: reorderLevel === "" ? undefined : reorderLevel,
        reorder_qty: reorderQty === "" ? undefined : reorderQty,
        lead_time_days: lead === "" ? undefined : Number(lead),
        shelf_life_days: shelf === "" || !item.has_batch ? undefined : Number(shelf),
        inspect_on_receipt: inspect,
      });
      onDone?.();
      reportOutcome(toast, out, { title: `${item.sku} settings saved` });
      onClose();
    } catch (e) {
      st.fail(e);
    } finally {
      st.setBusy(false);
    }
  };

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Stock settings for ${item.sku}`}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Not now
          </Button>
          <Button variant="primary" loading={st.busy} onClick={submit}>
            Save
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <div className="grid grid-cols-2 gap-3">
          <Field label={`Reorder level (${item.uom})`} hint="Flag the item as low at or below this" error={st.fieldErrors.reorder_level}>
            <input className="input num" inputMode="decimal" value={reorderLevel} onChange={(e) => setReorderLevel(cleanQty(e.target.value))} />
          </Field>
          <Field label={`Reorder quantity (${item.uom})`} hint="What the reorder planner suggests buying" error={st.fieldErrors.reorder_qty}>
            <input className="input num" inputMode="decimal" value={reorderQty} onChange={(e) => setReorderQty(cleanQty(e.target.value))} />
          </Field>
          <Field label="Lead time (days)" error={st.fieldErrors.lead_time_days}>
            <input className="input num" inputMode="numeric" value={lead} onChange={(e) => setLead(e.target.value.replace(/\D/g, "").slice(0, 3))} />
          </Field>
          {item.has_batch ? (
            <Field label="Shelf life (days)" error={st.fieldErrors.shelf_life_days}>
              <input className="input num" inputMode="numeric" value={shelf} onChange={(e) => setShelf(e.target.value.replace(/\D/g, "").slice(0, 4))} />
            </Field>
          ) : null}
        </div>
        <label className="flex cursor-pointer items-start gap-3 rounded-md border border-line px-3 py-3 text-[13px]">
          <input type="checkbox" className="mt-0.5" checked={inspect} onChange={(e) => setInspect(e.target.checked)} />
          <span>
            <span className="font-medium">Inspect on receipt</span>
            <span className="mt-0.5 block text-fg-muted">Goods received from suppliers are held in quality inspection until someone records a decision. Opening stock and transfers are not inspected.</span>
          </span>
        </label>
        <InlineError>{st.error}</InlineError>
      </div>
    </Sheet>
  );
}
