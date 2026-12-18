"use client";

import clsx from "clsx";
import { Plus, Trash2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import {
  ApiError,
  capitaliseAsset,
  createAsset,
  createRecurring,
  disposeAsset,
  getDepreciationPreview,
  listGlAccounts,
  runDepreciation,
  type NewAssetIn,
} from "@/lib/api";
import { addDays, date, isoDay, money, monthLabel, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { AssetClassSummary, AssetDetail, GlAccount } from "@/lib/types";
import { AccountSelect, CostCentreSelect, FigureRow, postable, reportOutcome, takesCentre, useCostCentres } from "./books";
import { Note } from "./books-actions";
import { useToast } from "./toast";
import { Button, Field, InlineError, Sheet, Spinner } from "./ui";

/* ------------------------------------------------------------------ shared */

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
  return { busy, errors, formError, reset, run };
}

/** Digits and one decimal point, at most two places. */
function cleanAmount(v: string): string {
  const s = v.replace(/[^0-9.]/g, "");
  const [whole, ...rest] = s.split(".");
  return rest.length ? `${whole}.${rest.join("").slice(0, 2)}` : whole;
}

/** Rupees typed by a person, as whole paise. NaN when it isn't an amount. */
function paise(v: string): number {
  if (!v.trim()) return 0;
  if (!/^\d+(\.\d{0,2})?$/.test(v.trim())) return NaN;
  return Math.round(Number(v) * 100);
}

const METHOD_LABEL = { slm: "Straight line", wdv: "Written down value" } as const;

export function methodText(c: { method: "slm" | "wdv"; life_years?: number; wdv_rate?: string; life_months?: number }): string {
  if (c.method === "slm") {
    const months = c.life_months ?? (c.life_years ? c.life_years * 12 : 0);
    const years = months / 12;
    return `Straight line over ${Number.isInteger(years) ? years : years.toFixed(1)} ${years === 1 ? "year" : "years"}`;
  }
  return `Written down value at ${Number(c.wdv_rate ?? 0)}% a year`;
}

/* ------------------------------------------------------------------ new asset */

export function NewAssetSheet({
  open,
  onClose,
  classes,
  capitaliseAbove,
  onDone,
}: {
  open: boolean;
  onClose: () => void;
  classes: AssetClassSummary[];
  capitaliseAbove: string;
  onDone?: (id: string) => void;
}) {
  const toast = useToast();
  const s = useSubmit();
  const [f, setF] = useState({ name: "", class_code: "", cost: "", put_to_use: "", residual: "", location: "", serial_no: "", custodian: "", supplier: "", notes: "", cost_centre: "" });
  const centres = useCostCentres(open);
  const set = (patch: Partial<typeof f>) => setF((x) => ({ ...x, ...patch }));

  useEffect(() => {
    if (!open) return;
    setF({ name: "", class_code: classes[0]?.class_code ?? "", cost: "", put_to_use: isoDay(), residual: "", location: "", serial_no: "", custodian: "", supplier: "", notes: "", cost_centre: "" });
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const cls = classes.find((c) => c.class_code === f.class_code);
  const cost = toNumber(f.cost);
  const small = Number.isFinite(cost) && cost > 0 && cost < toNumber(capitaliseAbove);
  const ok = f.name.trim().length >= 2 && !!f.class_code && cost > 0 && !!f.put_to_use;

  const submit = () =>
    s.run(async () => {
      const payload: NewAssetIn = {
        name: f.name.trim(),
        class_code: f.class_code,
        cost: f.cost,
        put_to_use: f.put_to_use,
        residual: f.residual || null,
        location: f.location.trim(),
        serial_no: f.serial_no.trim(),
        custodian: f.custodian.trim(),
        supplier: f.supplier.trim(),
        notes: f.notes.trim(),
        cost_centre: f.cost_centre || null,
      };
      const out = await createAsset(payload);
      reportOutcome(toast, out, {
        title: out.result ? `Asset ${out.result.number} added as a draft` : "Asset added",
        body: "Capitalise it to start depreciation.",
        href: out.result ? `/books/assets/${out.result.id}` : undefined,
        hrefLabel: "Open the asset",
      });
      if (out.result) onDone?.(out.result.id);
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="New fixed asset"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={s.busy} disabled={!ok} onClick={submit}>
            Add draft asset
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <Field label="Name" required error={s.errors.name}>
          <input className="input" maxLength={200} placeholder="Laptop for Eidaan" value={f.name} onChange={(e) => set({ name: e.target.value })} />
        </Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Class" required error={s.errors.class_code} hint={cls ? methodText(cls) : undefined}>
            <select className="input" value={f.class_code} onChange={(e) => set({ class_code: e.target.value })}>
              {classes.map((c) => (
                <option key={c.class_code} value={c.class_code}>
                  {c.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Put to use on" required error={s.errors.put_to_use} hint="Depreciation runs from this day">
            <input className="input" type="date" max={isoDay()} value={f.put_to_use} onChange={(e) => set({ put_to_use: e.target.value })} />
          </Field>
          <Field label="Cost" required error={s.errors.cost} hint="Before any GST you claim back">
            <input className="input text-right font-mono tabular-nums" inputMode="decimal" value={f.cost} onChange={(e) => set({ cost: cleanAmount(e.target.value) })} />
          </Field>
          <Field label="Residual value" error={s.errors.residual} hint="5% of cost if left empty">
            <input className="input text-right font-mono tabular-nums" inputMode="decimal" value={f.residual} onChange={(e) => set({ residual: cleanAmount(e.target.value) })} />
          </Field>
          <Field label="Location" error={s.errors.location}>
            <input className="input" maxLength={120} placeholder="Pune office" value={f.location} onChange={(e) => set({ location: e.target.value })} />
          </Field>
          <Field label="Custodian" error={s.errors.custodian}>
            <input className="input" maxLength={120} placeholder="Mansi" value={f.custodian} onChange={(e) => set({ custodian: e.target.value })} />
          </Field>
          <Field label="Serial number" error={s.errors.serial_no}>
            <input className="input" maxLength={120} value={f.serial_no} onChange={(e) => set({ serial_no: e.target.value })} />
          </Field>
          <Field label="Supplier" error={s.errors.supplier}>
            <input className="input" maxLength={200} value={f.supplier} onChange={(e) => set({ supplier: e.target.value })} />
          </Field>
          {centres.length ? (
            <Field label="Cost centre" error={s.errors.cost_centre} hint="Its depreciation is charged here">
              <CostCentreSelect centres={centres} value={f.cost_centre} onChange={(c) => set({ cost_centre: c })} />
            </Field>
          ) : null}
        </div>
        <Field label="Notes" error={s.errors.notes}>
          <input className="input" maxLength={500} value={f.notes} onChange={(e) => set({ notes: e.target.value })} />
        </Field>
        {small ? <Note>Items under {money(capitaliseAbove)} are expensed, not capitalised. You can add it, but capitalising will be refused.</Note> : null}
        <p className="text-[12px] text-fg-subtle">
          A new asset starts as a draft and posts nothing. Bill the purchase to the asset clearing account first, then capitalise the asset from its page.
        </p>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ capitalise */

export function CapitaliseSheet({ open, onClose, asset, clearingAccount, onDone }: { open: boolean; onClose: () => void; asset: AssetDetail; clearingAccount: string | null; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const accounts = useApi(open ? () => listGlAccounts() : null, [open]);
  const [day, setDay] = useState("");
  const [credit, setCredit] = useState("");

  useEffect(() => {
    if (!open) return;
    setDay("");
    setCredit("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const choices = useMemo(() => postable(accounts.data).filter((a) => a.type === "asset" || a.type === "liability" || a.type === "equity"), [accounts.data]);
  const submit = () =>
    s.run(async () => {
      const out = await capitaliseAsset({ asset_id: asset.id, date: day || null, credit_account: credit || null });
      onDone?.();
      reportOutcome(toast, out, { title: `${asset.number} capitalised`, body: out.result ? `Journal ${out.result.journal} posted.` : undefined });
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Capitalise ${asset.number}`}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={s.busy} onClick={submit}>
            Capitalise
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          Helmos debits the asset account for <span className="num text-fg">{money(asset.cost)}</span> and starts depreciating it from {date(asset.put_to_use)}.
        </p>
        <Field label="Posting date" hint="Today if left empty" error={s.errors.date}>
          <input className="input" type="date" min={asset.put_to_use} max={isoDay()} value={day} onChange={(e) => setDay(e.target.value)} />
        </Field>
        <Field label="Credit" hint={`The asset clearing account${clearingAccount ? ` ${clearingAccount}` : ""} if left empty, where the supplier bill was booked`} error={s.errors.credit_account}>
          {accounts.loading ? (
            <Spinner />
          ) : (
            <AccountSelect accounts={choices} value={credit} onChange={setCredit} label="Credit account" placeholder="Asset clearing" />
          )}
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ run depreciation */

export function RunDepreciationSheet({ open, onClose, periodEnd, onDone }: { open: boolean; onClose: () => void; periodEnd: string; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const preview = useApi(open ? () => getDepreciationPreview(periodEnd) : null, [open, periodEnd]);
  const p = preview.data;

  useEffect(() => {
    if (open) s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const submit = () =>
    s.run(async () => {
      const out = await runDepreciation(periodEnd);
      onDone?.();
      reportOutcome(toast, out, {
        title: `Depreciation for ${monthLabel(periodEnd)} posted`,
        body: out.result ? `${money(out.result.total)} on ${out.result.assets} ${out.result.assets === 1 ? "asset" : "assets"}${out.result.journal ? `, journal ${out.result.journal}` : ""}.` : undefined,
      });
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Depreciation for ${monthLabel(periodEnd)}`}
      width="max-w-2xl"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={s.busy} disabled={!p || !!p.problem} onClick={submit}>
            Post depreciation
          </Button>
        </>
      }
    >
      {preview.loading ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : preview.error ? (
        <InlineError>{preview.error.friendly}</InlineError>
      ) : p ? (
        <div className="space-y-4">
          {p.problem ? <Note>{p.problem}</Note> : null}
          <p className="text-[13px] text-fg-muted">
            One journal: depreciation expense debited, accumulated depreciation credited for each class. Up to {date(p.period_end)}.
          </p>
          {p.lines.length ? (
            <div className="overflow-x-auto rounded-md border border-line">
              <table className="table">
                <thead>
                  <tr>
                    <th>Asset</th>
                    <th>Days</th>
                    <th className="num">Opening</th>
                    <th className="num">Charge</th>
                    <th className="num">Closing</th>
                  </tr>
                </thead>
                <tbody>
                  {p.lines.map((l) => (
                    <tr key={l.asset_id}>
                      <td>
                        <div className="font-medium">{l.name}</div>
                        <div className="text-[12px] text-fg-subtle">
                          {l.number} · {l.class_label} · {l.method === "slm" ? "SLM" : "WDV"}
                        </div>
                      </td>
                      <td className="whitespace-nowrap text-fg-muted">
                        {date(l.from_date)} to {date(l.to_date)}
                      </td>
                      <td className="num">{money(l.opening)}</td>
                      <td className="num font-medium">{money(l.amount)}</td>
                      <td className="num text-fg-muted">{money(l.closing)}</td>
                    </tr>
                  ))}
                </tbody>
                <tfoot>
                  <tr>
                    <td colSpan={3} className="border-t border-line px-3 py-2 font-medium">
                      Total
                    </td>
                    <td className="num border-t border-line px-3 py-2 font-medium">{money(p.total)}</td>
                    <td className="border-t border-line" />
                  </tr>
                </tfoot>
              </table>
            </div>
          ) : (
            <Note tone="neutral">No active asset has anything to depreciate this month. The run is still recorded so the next month can follow.</Note>
          )}
          <InlineError>{s.formError}</InlineError>
        </div>
      ) : null}
    </Sheet>
  );
}

/* ------------------------------------------------------------------ dispose */

export function DisposeAssetSheet({ open, onClose, asset, onDone }: { open: boolean; onClose: () => void; asset: AssetDetail; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const accounts = useApi(open ? () => listGlAccounts() : null, [open]);
  const [kind, setKind] = useState<"sale" | "scrap" | "lost">("sale");
  const [day, setDay] = useState("");
  const [proceeds, setProceeds] = useState("");
  const [account, setAccount] = useState("");
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (!open) return;
    setKind("sale");
    setDay("");
    setProceeds("");
    setAccount("");
    setReason("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const banks = useMemo(() => postable(accounts.data).filter((a: GlAccount) => a.type === "asset"), [accounts.data]);
  const minDay = [asset.depreciated_to, asset.capitalised_on, asset.put_to_use].filter(Boolean).sort().pop() ?? undefined;
  const ok = reason.trim().length >= 3 && (kind !== "sale" || toNumber(proceeds) > 0);

  const submit = () =>
    s.run(async () => {
      const out = await disposeAsset({ asset_id: asset.id, date: day || null, kind, proceeds: kind === "sale" ? proceeds : "0", proceeds_account: kind === "sale" ? account || null : null, reason: reason.trim() });
      onDone?.();
      const gain = out.result ? toNumber(out.result.gain) : 0;
      reportOutcome(toast, out, {
        title: `${asset.number} disposed`,
        body: out.result ? `${gain >= 0 ? "Gain" : "Loss"} of ${money(Math.abs(gain))}, journal ${out.result.journal}.` : undefined,
      });
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Dispose of ${asset.number}`}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="danger" loading={s.busy} disabled={!ok} onClick={submit}>
            Dispose
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <div className="rounded-md border border-line px-3 py-1">
          <FigureRow label="Cost" value={money(asset.cost)} />
          <FigureRow label="Depreciated so far" hint={asset.depreciated_to ? `to ${date(asset.depreciated_to)}` : undefined} value={money(asset.accumulated)} />
          <FigureRow label="Book value" value={money(asset.book_value)} strong />
        </div>
        <Field label="What happened" required>
          <div className="flex gap-2">
            {(["sale", "scrap", "lost"] as const).map((k) => (
              <button
                key={k}
                type="button"
                onClick={() => setKind(k)}
                className={clsx("rounded-md border px-3 py-1.5 text-[13px]", kind === k ? "border-fg bg-bg-subtle font-medium" : "border-line text-fg-muted hover:bg-bg-hover")}
              >
                {k === "sale" ? "Sold" : k === "scrap" ? "Scrapped" : "Lost or stolen"}
              </button>
            ))}
          </div>
        </Field>
        <Field label="Date" hint="Today if left empty. Depreciation is charged up to this day first." error={s.errors.date}>
          <input className="input" type="date" min={minDay} max={isoDay()} value={day} onChange={(e) => setDay(e.target.value)} />
        </Field>
        {kind === "sale" ? (
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Sale price" required hint="Before GST" error={s.errors.proceeds}>
              <input className="input text-right font-mono tabular-nums" inputMode="decimal" value={proceeds} onChange={(e) => setProceeds(cleanAmount(e.target.value))} />
            </Field>
            <Field label="Received into" hint="The bank account if left empty" error={s.errors.proceeds_account}>
              <AccountSelect accounts={banks} value={account} onChange={setAccount} label="Received into" placeholder="Bank" />
            </Field>
          </div>
        ) : null}
        <Field label="Reason" required error={s.errors.reason}>
          <input className="input" maxLength={500} placeholder="Replaced with a newer model" value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <p className="text-[12px] text-fg-subtle">Disposals go to a finance head for approval. The gain or loss is the price less the book value on the day.</p>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ recurring journal */

interface RLine {
  account: string;
  debit: string;
  credit: string;
  note: string;
  centre: string;
}
const emptyLine = (): RLine => ({ account: "", debit: "", credit: "", note: "", centre: "" });

export function NewRecurringSheet({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const accounts = useApi(open ? () => listGlAccounts() : null, [open]);
  const [name, setName] = useState("");
  const [memo, setMemo] = useState("");
  const [frequency, setFrequency] = useState<"monthly" | "quarterly" | "yearly">("monthly");
  const [day, setDay] = useState("1");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [accrual, setAccrual] = useState(false);
  const [lines, setLines] = useState<RLine[]>([emptyLine(), emptyLine()]);

  useEffect(() => {
    if (!open) return;
    setName("");
    setMemo("");
    setFrequency("monthly");
    setDay("1");
    setStart(isoDay());
    setEnd("");
    setAccrual(false);
    setLines([emptyLine(), emptyLine()]);
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const choices = useMemo(() => postable(accounts.data), [accounts.data]);
  const typeOf = useMemo(() => new Map((accounts.data ?? []).map((a) => [a.code, a.type])), [accounts.data]);
  const centres = useCostCentres(open);
  const setLine = (i: number, patch: Partial<RLine>) => setLines((ls) => ls.map((l, j) => (j === i ? { ...l, ...patch } : l)));
  const used = lines.filter((l) => l.account || paise(l.debit) || paise(l.credit));
  const dr = used.reduce((t, l) => t + (paise(l.debit) || 0), 0);
  const cr = used.reduce((t, l) => t + (paise(l.credit) || 0), 0);
  const linesOk = used.length >= 2 && used.every((l) => l.account && (paise(l.debit) > 0) !== (paise(l.credit) > 0));
  const ok = name.trim().length >= 3 && memo.trim().length >= 3 && !!start && dr === cr && dr > 0 && linesOk;

  const submit = () =>
    s.run(async () => {
      const out = await createRecurring({
        name: name.trim(),
        memo: memo.trim(),
        frequency,
        day: Number(day),
        start_date: start,
        end_date: end || null,
        auto_reverse: accrual,
        lines: used.map((l) => ({
          account: l.account,
          debit: l.debit || "0",
          credit: l.credit || "0",
          note: l.note.trim(),
          cost_centre: takesCentre(typeOf.get(l.account)) ? l.centre || null : null,
        })),
      });
      onDone?.();
      reportOutcome(toast, out, {
        title: `${name.trim()} set up`,
        body: out.result?.next_date ? `First posting on ${date(out.result.next_date)}.` : undefined,
      });
      onClose();
    });

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="New recurring journal"
      width="max-w-2xl"
      footer={
        <>
          <span className="mr-auto text-[12px] text-fg-subtle">{dr !== cr ? `Debits and credits differ by ${money(Math.abs(dr - cr) / 100)}` : ""}</span>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={s.busy} disabled={!ok} onClick={submit}>
            Set up
          </Button>
        </>
      }
    >
      {accounts.loading ? (
        <div className="flex justify-center py-10">
          <Spinner />
        </div>
      ) : (
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Name" required error={s.errors.name}>
              <input className="input" maxLength={120} placeholder="Office rent" value={name} onChange={(e) => setName(e.target.value)} />
            </Field>
            <Field label="Memo" required hint="The period is added to it" error={s.errors.memo}>
              <input className="input" maxLength={400} placeholder="Office rent paid to Eidaan" value={memo} onChange={(e) => setMemo(e.target.value)} />
            </Field>
          </div>
          <div className="grid gap-4 sm:grid-cols-4">
            <Field label="Every" error={s.errors.frequency}>
              <select className="input" value={frequency} onChange={(e) => setFrequency(e.target.value as typeof frequency)}>
                <option value="monthly">Month</option>
                <option value="quarterly">Quarter</option>
                <option value="yearly">Year</option>
              </select>
            </Field>
            <Field label="On day" error={s.errors.day}>
              <select className="input" value={day} onChange={(e) => setDay(e.target.value)}>
                {Array.from({ length: 28 }, (_, i) => String(i + 1)).map((d) => (
                  <option key={d} value={d}>
                    {d}
                  </option>
                ))}
                <option value="31">Last day</option>
              </select>
            </Field>
            <Field label="Starts" required error={s.errors.start_date}>
              <input className="input" type="date" value={start} onChange={(e) => setStart(e.target.value)} />
            </Field>
            <Field label="Ends" hint="Runs on if empty" error={s.errors.end_date}>
              <input className="input" type="date" min={start ? addDays(start, 1) : undefined} value={end} onChange={(e) => setEnd(e.target.value)} />
            </Field>
          </div>
          <label className="flex items-start gap-2 text-[13px]">
            <input type="checkbox" className="mt-0.5" checked={accrual} onChange={(e) => setAccrual(e.target.checked)} />
            <span>
              It is an accrual
              <span className="block text-[12px] text-fg-subtle">Each posting reverses on the first day of the next month, so the real bill can be booked in full.</span>
            </span>
          </label>

          <div className="overflow-x-auto rounded-md border border-line">
            <table className="table">
              <thead>
                <tr>
                  <th>Account</th>
                  <th className="num w-32">Debit</th>
                  <th className="num w-32">Credit</th>
                  <th className="w-8" />
                </tr>
              </thead>
              <tbody>
                {lines.map((l, i) => (
                  <tr key={i}>
                    <td className="min-w-[220px] py-1.5">
                      <AccountSelect accounts={choices} value={l.account} onChange={(code) => setLine(i, { account: code })} className="h-7 text-[13px]" label={`Account for line ${i + 1}`} />
                      <input className="input mt-1 h-6 text-[12px]" maxLength={200} placeholder="Line note" value={l.note} onChange={(e) => setLine(i, { note: e.target.value })} aria-label={`Note for line ${i + 1}`} />
                      {centres.length && takesCentre(typeOf.get(l.account)) ? (
                        <CostCentreSelect centres={centres} value={l.centre} onChange={(c) => setLine(i, { centre: c })} className="mt-1 h-6 text-[12px]" label={`Cost centre for line ${i + 1}`} />
                      ) : null}
                    </td>
                    <td className="py-1.5">
                      <input
                        className="input h-7 text-right font-mono text-[13px] tabular-nums"
                        inputMode="decimal"
                        aria-label={`Debit for line ${i + 1}`}
                        value={l.debit}
                        onChange={(e) => {
                          const v = cleanAmount(e.target.value);
                          setLine(i, v ? { debit: v, credit: "" } : { debit: v });
                        }}
                      />
                    </td>
                    <td className="py-1.5">
                      <input
                        className="input h-7 text-right font-mono text-[13px] tabular-nums"
                        inputMode="decimal"
                        aria-label={`Credit for line ${i + 1}`}
                        value={l.credit}
                        onChange={(e) => {
                          const v = cleanAmount(e.target.value);
                          setLine(i, v ? { credit: v, debit: "" } : { credit: v });
                        }}
                      />
                    </td>
                    <td className="py-1.5">
                      <button
                        type="button"
                        onClick={() => setLines((ls) => (ls.length > 2 ? ls.filter((_, j) => j !== i) : ls.map((x, j) => (j === i ? emptyLine() : x))))}
                        className="rounded p-1 text-fg-subtle hover:bg-bg-hover hover:text-danger"
                        aria-label={`Remove line ${i + 1}`}
                      >
                        <Trash2 className="size-3.5" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr>
                  <td className="border-t border-line px-3 py-2 text-[13px] font-medium">Total</td>
                  <td className="num border-t border-line px-3 py-2 font-medium">{money(dr / 100)}</td>
                  <td className="num border-t border-line px-3 py-2 font-medium">{money(cr / 100)}</td>
                  <td className="border-t border-line" />
                </tr>
              </tfoot>
            </table>
          </div>
          <button type="button" onClick={() => setLines((ls) => [...ls, emptyLine()])} className="inline-flex items-center gap-1 text-[13px] font-medium text-fg-muted hover:text-fg">
            <Plus className="size-3.5" /> Add line
          </button>
          {s.errors.lines ? <InlineError>{s.errors.lines}</InlineError> : null}
          <p className="text-[12px] text-fg-subtle">Nothing posts now. Entries post on their dates when someone runs the due entries or the daily run picks them up. Templates over {money(100000)} or touching GST need a finance head.</p>
          <InlineError>{s.formError}</InlineError>
        </div>
      )}
    </Sheet>
  );
}

export { METHOD_LABEL };
