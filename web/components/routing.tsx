"use client";

import clsx from "clsx";
import { Check, Pencil, Plus, Trash2, Undo2 } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { actorName, reportOutcome } from "@/components/books";
import { Footer, isNum, NumInput, positive, useSubmit } from "@/components/make-actions";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, Field, InlineError, Sheet, type Tone } from "@/components/ui";
import { cancelConfirmation, confirmOperation, createWorkCentre, getCostCentres, listWorkCentres, setBomRouting, updateWorkCentre, type OperationIn } from "@/lib/api";
import { date, isoDay, money, qty, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { BomDetail, OperationConfirmationRow, OperationStatus, WorkCentre, WorkOrderDetail, WorkOrderOperation } from "@/lib/types";

/** Hours as "1.5 h". */
export const hrs = (v: unknown) => `${toNumber(v).toLocaleString("en-IN", { maximumFractionDigits: 2 })} h`;

const OP_TONE: Record<OperationStatus, Tone> = { pending: "neutral", started: "warn", done: "ok" };
const OP_LABEL: Record<OperationStatus, string> = { pending: "Not started", started: "Under way", done: "Done" };

export function OperationStatusBadge({ status }: { status: OperationStatus }) {
  return <Badge tone={OP_TONE[status] ?? "neutral"}>{OP_LABEL[status] ?? status}</Badge>;
}

/* ------------------------------------------------------------------ work centre master */

export function WorkCentreSheet({ open, onClose, centre, onDone }: { open: boolean; onClose: () => void; centre: WorkCentre | null; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const centres = useApi(open ? getCostCentres : null, [open]);
  const editing = !!centre;
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [cc, setCc] = useState("");
  const [perDay, setPerDay] = useState("8");
  const [days, setDays] = useState("6");
  const [labour, setLabour] = useState("");
  const [overhead, setOverhead] = useState("");
  const [notes, setNotes] = useState("");
  const [active, setActive] = useState(true);

  useEffect(() => {
    if (!open) return;
    setCode(centre?.code ?? "");
    setName(centre?.name ?? "");
    setCc(centre?.cost_centre ?? "");
    setPerDay(centre ? String(toNumber(centre.hours_per_day)) : "8");
    setDays(centre ? String(centre.days_per_week) : "6");
    setLabour(centre ? String(toNumber(centre.labour_rate)) : "");
    setOverhead(centre ? String(toNumber(centre.overhead_rate)) : "");
    setNotes(centre?.notes ?? "");
    setActive(centre?.is_active ?? true);
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, centre]);

  const choices = (centres.data?.enabled ? centres.data.rows : []).filter((c) => c.is_active && c.kind !== "profit");
  const rate = toNumber(labour) + toNumber(overhead);
  const weekly = toNumber(perDay) * toNumber(days);

  const why = !editing && !/^[A-Z0-9][A-Z0-9_-]{0,19}$/.test(code)
    ? "Give a short code in capitals, like PRESS1"
    : name.trim().length < 2
      ? "Name the work centre"
      : !positive(perDay) || toNumber(perDay) > 24
        ? "Hours a day are between 0 and 24"
        : labour && !isNum(labour)
          ? "Enter the labour rate in rupees an hour"
          : overhead && !isNum(overhead)
            ? "Enter the overhead rate in rupees an hour"
            : null;

  const submit = () =>
    s.run(async () => {
      const base = {
        code,
        name: name.trim(),
        hours_per_day: perDay,
        days_per_week: Number(days),
        labour_rate: labour || "0",
        overhead_rate: overhead || "0",
        notes: notes.trim(),
      };
      const out = editing
        ? await updateWorkCentre({ ...base, ...(cc ? { cost_centre: cc } : { clear_cost_centre: !!centre?.cost_centre }), is_active: active })
        : await createWorkCentre({ ...base, ...(cc ? { cost_centre: cc } : {}) });
      if (reportOutcome(toast, out, { title: editing ? `${code} updated` : `Work centre ${code} added`, body: `${money(rate)} an hour, ${weekly.toLocaleString("en-IN")} hours a week.` })) {
        onDone?.();
        onClose();
      }
    });

  return (
    <Sheet open={open} onClose={onClose} title={editing ? `Edit ${centre?.code}` : "New work centre"} footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label={editing ? "Save changes" : "Add work centre"} />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          A machine, line or desk where routing steps run. Confirmed hours are charged to work in progress at its rate and credited to its cost centre, so the cost centre&apos;s report shows what production
          absorbed.
        </p>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Code" required error={s.errors.code}>
            <input className="input font-mono" maxLength={20} disabled={editing} value={code} onChange={(e) => setCode(e.target.value.toUpperCase().replace(/[^A-Z0-9_-]/g, ""))} />
          </Field>
          <Field label="Name" required error={s.errors.name}>
            <input className="input" maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field label="Hours a day" required error={s.errors.hours_per_day}>
            <NumInput value={perDay} onChange={setPerDay} places={2} label="Hours a day" />
          </Field>
          <Field label="Days a week" hint={weekly ? `${weekly.toLocaleString("en-IN")} hours of capacity a week` : undefined}>
            <select className="input" value={days} onChange={(e) => setDays(e.target.value)}>
              {[1, 2, 3, 4, 5, 6, 7].map((d) => (
                <option key={d} value={d}>
                  {d}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Labour, ₹ an hour" error={s.errors.labour_rate}>
            <NumInput value={labour} onChange={setLabour} places={2} label="Labour rate" placeholder="0" />
          </Field>
          <Field label="Overhead, ₹ an hour" hint="Power, rent and upkeep of the machine" error={s.errors.overhead_rate}>
            <NumInput value={overhead} onChange={setOverhead} places={2} label="Overhead rate" placeholder="0" />
          </Field>
          <Field label="Cost centre" hint={centres.data && !centres.data.enabled ? "Cost centres are off for this company" : "Where its absorbed cost is credited"} error={s.errors.cost_centre}>
            <select className="input" value={cc} onChange={(e) => setCc(e.target.value)} disabled={!choices.length && !cc}>
              <option value="">None</option>
              {cc && !choices.some((c) => c.code === cc) ? <option value={cc}>{cc}</option> : null}
              {choices.map((c) => (
                <option key={c.code} value={c.code}>
                  {c.code} · {c.name}
                </option>
              ))}
            </select>
          </Field>
          {editing ? (
            <Field label="Status" hint={centre?.boms ? `Routed by ${centre.boms} active BOM${centre.boms === 1 ? "" : "s"}` : undefined}>
              <select className="input" value={active ? "1" : "0"} onChange={(e) => setActive(e.target.value === "1")}>
                <option value="1">In use</option>
                <option value="0">Switched off</option>
              </select>
            </Field>
          ) : null}
        </div>
        <Field label="Notes">
          <textarea className="input min-h-[60px]" maxLength={1000} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ BOM routing */

interface StepDraft {
  seq: string;
  work_centre: string;
  description: string;
  setup: string;
  run: string;
}

const toDraft = (b: BomDetail): StepDraft[] =>
  b.operations.map((o) => ({ seq: String(o.seq), work_centre: o.work_centre, description: o.description, setup: String(toNumber(o.setup_minutes)), run: String(toNumber(o.run_minutes)) }));

export function RoutingCard({ bom: b, canEdit, onEdit }: { bom: BomDetail; canEdit: boolean; onEdit: () => void }) {
  const out = toNumber(b.output_qty) || 1;
  const total = b.operations.reduce((t, o) => t + toNumber(o.cost), 0);
  return (
    <Card
      title={`Routing (${b.operations.length})`}
      actions={
        canEdit && b.is_active ? (
          <Button size="sm" variant="ghost" onClick={onEdit}>
            <Pencil className="size-3.5" /> {b.operations.length ? "Edit steps" : "Add steps"}
          </Button>
        ) : null
      }
    >
      {!b.operations.length ? (
        <div className="px-4 py-5 text-[13px] text-fg-muted">
          No routing. Labour and overhead come from the flat conversion cost of {money(b.conversion_cost)} a batch. Add steps to cost each work centre&apos;s hours and to see load against capacity.
        </div>
      ) : (
        <>
          <div className="overflow-x-auto">
            <table className="table">
              <thead>
                <tr>
                  <th className="w-12">Step</th>
                  <th>What happens</th>
                  <th>Work centre</th>
                  <th className="num">Setup</th>
                  <th className="num">Run a unit</th>
                  <th className="num">Rate</th>
                  <th className="num">Cost a unit</th>
                </tr>
              </thead>
              <tbody>
                {b.operations.map((o) => (
                  <tr key={o.seq}>
                    <td className="font-mono text-[12px] text-fg-muted">{o.seq}</td>
                    <td className="max-w-[260px]">{o.description}</td>
                    <td className="whitespace-nowrap">
                      <span className="font-mono text-[12px]">{o.work_centre}</span> <span className="text-fg-muted">{o.work_centre_name}</span>
                    </td>
                    <td className="num text-fg-muted">{toNumber(o.setup_minutes) ? `${qty(o.setup_minutes)} min` : "—"}</td>
                    <td className="num">{qty(o.run_minutes)} min</td>
                    <td className="num text-fg-muted">{money(o.rate)}/h</td>
                    <td className="num">{money(toNumber(o.cost) / out)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="flex items-baseline justify-between border-t border-line px-4 py-3 text-[13px]">
            <span className="text-fg-subtle">Setup is spread over a batch of {qty(b.output_qty)} {b.item.uom}; a work order spreads it over its own quantity.</span>
            <span className="num shrink-0 font-medium">{money(total / out)} a unit</span>
          </div>
        </>
      )}
    </Card>
  );
}

export function RoutingSheet({ open, onClose, bom: b, onDone }: { open: boolean; onClose: () => void; bom: BomDetail; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const wcs = useApi(open ? listWorkCentres : null, [open]);
  const [steps, setSteps] = useState<StepDraft[]>([]);
  const [conversion, setConversion] = useState("");
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (!open) return;
    setSteps(b.operations.length ? toDraft(b) : [{ seq: "10", work_centre: "", description: "", setup: "", run: "" }]);
    setConversion(String(toNumber(b.conversion_cost)));
    setReason("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, b]);

  const centres = (wcs.data?.rows ?? []).filter((w) => w.is_active);
  const rates = new Map(centres.map((w) => [w.code, toNumber(w.rate)]));
  const out = toNumber(b.output_qty) || 1;
  const used = steps.filter((st) => st.work_centre || st.description || st.setup || st.run);
  const perUnit = used.reduce((t, st) => t + ((toNumber(st.setup) + toNumber(st.run) * out) / 60) * (rates.get(st.work_centre) ?? 0), 0) / out;
  const set = (i: number, patch: Partial<StepDraft>) => setSteps((xs) => xs.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  const add = () => setSteps((xs) => [...xs, { seq: String((Math.max(0, ...xs.map((x) => Number(x.seq) || 0)) || 0) + 10), work_centre: "", description: "", setup: "", run: "" }]);

  const why = useMemo((): string | null => {
    const seen = new Set<string>();
    for (const [i, st] of used.entries()) {
      const n = i + 1;
      if (!/^\d{1,4}$/.test(st.seq) || Number(st.seq) < 1) return `Step ${n}: give it a number like 10`;
      if (seen.has(st.seq)) return `Step ${st.seq} appears twice`;
      seen.add(st.seq);
      if (!st.work_centre) return `Step ${st.seq}: choose a work centre`;
      if (st.description.trim().length < 2) return `Step ${st.seq}: say what happens`;
      if ((st.setup && !isNum(st.setup)) || (st.run && !isNum(st.run))) return `Step ${st.seq}: minutes are numbers`;
      if (!toNumber(st.setup) && !toNumber(st.run)) return `Step ${st.seq}: give its setup or run minutes`;
    }
    if (!used.length && conversion && !isNum(conversion)) return "Enter the conversion cost in rupees";
    if (reason.trim().length < 3) return "Say why the routing changes";
    return null;
  }, [used, conversion, reason]);

  const submit = () =>
    s.run(async () => {
      const operations: OperationIn[] = used
        .map((st) => ({ seq: Number(st.seq), work_centre: st.work_centre, description: st.description.trim(), setup_minutes: st.setup || "0", run_minutes: st.run || "0" }))
        .sort((x, y) => (x.seq ?? 0) - (y.seq ?? 0));
      const res = await setBomRouting({ code: b.code, operations, ...(operations.length ? {} : { conversion_cost: conversion || "0" }), reason: reason.trim() });
      if (
        reportOutcome(toast, res, {
          title: operations.length ? `Routing of ${b.code} saved` : `Routing taken off ${b.code}`,
          body: res.result ? `Conversion is now ${money(res.result.conversion_per_unit)} a unit. Work orders already raised keep their steps.` : undefined,
        })
      ) {
        onDone?.();
        onClose();
      }
    });

  return (
    <Sheet open={open} onClose={onClose} width="max-w-3xl" title={`Routing of ${b.code}`} footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Save routing" />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          The steps to make {b.item.name}, in order. Setup minutes are once per work order; run minutes are for one {b.item.uom}. A work order copies these steps and their rates when it is raised.
        </p>
        <div className="overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th className="w-16">Step</th>
                <th>Work centre</th>
                <th>What happens</th>
                <th className="num w-24">Setup min</th>
                <th className="num w-24">Run min</th>
                <th className="w-8" />
              </tr>
            </thead>
            <tbody>
              {steps.map((st, i) => (
                <tr key={i}>
                  <td>
                    <input className="input font-mono" inputMode="numeric" maxLength={4} aria-label="Step number" value={st.seq} onChange={(e) => set(i, { seq: e.target.value.replace(/\D/g, "") })} />
                  </td>
                  <td>
                    <select className="input min-w-[150px]" aria-label="Work centre" value={st.work_centre} onChange={(e) => set(i, { work_centre: e.target.value })}>
                      <option value="">Choose</option>
                      {centres.map((w) => (
                        <option key={w.code} value={w.code}>
                          {w.code} · {w.name}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td>
                    <input className="input min-w-[180px]" maxLength={200} aria-label="What happens" value={st.description} onChange={(e) => set(i, { description: e.target.value })} />
                  </td>
                  <td>
                    <NumInput value={st.setup} onChange={(v) => set(i, { setup: v })} places={2} label="Setup minutes" placeholder="0" />
                  </td>
                  <td>
                    <NumInput value={st.run} onChange={(v) => set(i, { run: v })} places={3} label="Run minutes a unit" placeholder="0" />
                  </td>
                  <td>
                    <button className="rounded p-1 text-fg-subtle hover:bg-bg-hover hover:text-fg" aria-label="Remove step" onClick={() => setSteps((xs) => xs.filter((_, j) => j !== i))}>
                      <Trash2 className="size-3.5" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="flex items-center justify-between">
          <Button size="sm" variant="ghost" onClick={add} disabled={steps.length >= 30}>
            <Plus className="size-3.5" /> Add a step
          </Button>
          {used.length ? <span className="text-[13px] text-fg-muted">About {money(perUnit)} a unit of labour and overhead</span> : null}
        </div>
        {!used.length ? (
          <Field label="Conversion cost a batch (₹)" hint="With no steps, the BOM goes back to a flat labour and overhead cost" error={s.errors.conversion_cost}>
            <NumInput value={conversion} onChange={setConversion} places={2} label="Conversion cost" />
          </Field>
        ) : null}
        <Field label="Reason" required error={s.errors.reason}>
          <input className="input" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Example: lids are engraved in-house now" />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ work order operations */

export function OperationsCard({ wo: w, canConfirm, onConfirm }: { wo: WorkOrderDetail; canConfirm: boolean; onConfirm: (op: WorkOrderOperation) => void }) {
  const running = w.status === "released" || w.status === "in_progress";
  return (
    <Card title={`Operations (${w.operations.length})`}>
      <div className="overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th className="w-12">Step</th>
              <th>Operation</th>
              <th className="num">Good</th>
              <th className="num">Scrap</th>
              <th className="num">Hours</th>
              <th className="num">Cost</th>
              <th>Status</th>
              {canConfirm && running ? <th className="w-28" /> : null}
            </tr>
          </thead>
          <tbody>
            {w.operations.map((o) => {
              const over = toNumber(o.actual_hours) > toNumber(o.planned_hours) && o.status === "done";
              return (
                <tr key={o.id}>
                  <td className="font-mono text-[12px] text-fg-muted">{o.seq}</td>
                  <td className="max-w-[260px]">
                    <div className="truncate">{o.description}</div>
                    <div className="text-[12px] text-fg-subtle">
                      <span className="font-mono">{o.work_centre}</span> {o.work_centre_name} · {money(o.rate)}/h
                    </div>
                  </td>
                  <td className="num">
                    {qty(o.qty_good)}
                    <span className="text-fg-subtle"> / {qty(w.qty)}</span>
                  </td>
                  <td className={clsx("num", toNumber(o.qty_scrap) ? "text-danger" : "text-fg-subtle")}>{toNumber(o.qty_scrap) ? qty(o.qty_scrap) : "—"}</td>
                  <td className="num" title={`Standard ${hrs(o.planned_setup_hours)} setup and ${hrs(o.planned_run_hours)} run for the whole order`}>
                    <span className={over ? "text-danger" : undefined}>{hrs(o.actual_hours)}</span>
                    <span className="text-fg-subtle"> / {hrs(o.planned_hours)}</span>
                  </td>
                  <td className="num">{toNumber(o.cost) ? money(o.cost) : <span className="text-fg-subtle">—</span>}</td>
                  <td>
                    <OperationStatusBadge status={o.status} />
                  </td>
                  {canConfirm && running ? (
                    <td className="text-right">
                      {o.status !== "done" ? (
                        <Button size="sm" variant={toNumber(o.ready_qty) ? "secondary" : "ghost"} onClick={() => onConfirm(o)} title={toNumber(o.ready_qty) ? `${qty(o.ready_qty)} ready at this step` : "Book hours or mark it finished"}>
                          <Check className="size-3.5" /> Confirm
                        </Button>
                      ) : null}
                    </td>
                  ) : null}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="border-t border-line px-4 py-3 text-[12px] text-fg-subtle">
        Each step can only take the good units the step before passed on. Finished goods can be received up to the good quantity of the last step.
      </div>
    </Card>
  );
}

export function ConfirmSheet({ open, onClose, wo: w, op, onDone }: { open: boolean; onClose: () => void; wo: WorkOrderDetail; op: WorkOrderOperation | null; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [good, setGood] = useState("");
  const [scrap, setScrap] = useState("");
  const [reason, setReason] = useState("");
  const [setup, setSetup] = useState("");
  const [run, setRun] = useState("");
  const [final, setFinal] = useState(false);
  const [operator, setOperator] = useState("");
  const [note, setNote] = useState("");
  const [day, setDay] = useState("");

  const first = !!op && toNumber(op.actual_hours) === 0 && toNumber(op.qty_good) === 0 && toNumber(op.qty_scrap) === 0;
  const ready = op ? toNumber(op.ready_qty) : 0;
  const perUnit = op ? toNumber(op.standard_run_hours_per_unit) : 0;
  const moved = toNumber(good) + toNumber(scrap);
  const stdRun = Math.round(perUnit * moved * 1000) / 1000;
  const stdSetup = first && op ? toNumber(op.planned_setup_hours) : 0;

  useEffect(() => {
    if (!open || !op) return;
    setGood(ready ? String(ready) : "");
    setScrap("");
    setReason("");
    setSetup("");
    setRun("");
    setFinal(false);
    setOperator("");
    setNote("");
    setDay("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, op]);

  // Finishing every unit that reached this step closes it.
  useEffect(() => {
    if (op && moved > 0 && moved >= ready) setFinal(true);
  }, [moved, ready, op]);

  if (!op) return null;
  const hoursUsed = (setup ? toNumber(setup) : stdSetup) + (run ? toNumber(run) : stdRun);
  const cost = hoursUsed * toNumber(op.rate);

  const why =
    (good && !isNum(good)) || (scrap && !isNum(scrap))
      ? "Quantities are numbers"
      : moved > ready
        ? `Only ${qty(ready)} ${w.item.uom} ${ready === 1 ? "has" : "have"} reached this step`
        : toNumber(scrap) > 0 && reason.trim().length < 3
          ? "Say why units were scrapped"
          : (setup && !isNum(setup)) || (run && !isNum(run))
            ? "Hours are numbers"
            : !moved && !hoursUsed && !final
              ? "Enter what was made, the hours, or mark the step finished"
              : null;

  const submit = () =>
    s.run(async () => {
      const out = await confirmOperation({
        work_order_id: w.id,
        seq: op.seq,
        ...(toNumber(good) ? { qty_good: good } : {}),
        ...(toNumber(scrap) ? { qty_scrap: scrap, scrap_reason: reason.trim() } : {}),
        ...(setup ? { setup_hours: setup } : {}),
        ...(run ? { run_hours: run } : {}),
        final,
        ...(operator.trim() ? { operator: operator.trim() } : {}),
        ...(note.trim() ? { note: note.trim() } : {}),
        ...(day ? { date: day } : {}),
      });
      const r = out.result;
      if (
        reportOutcome(toast, out, {
          title: `Step ${op.seq} on ${w.number} confirmed`,
          body: r ? `${hrs(r.hours)} at ${money(op.rate)} an hour: ${money(r.cost)} into work in progress.${r.status === "done" ? " The step is finished." : ""}` : undefined,
        })
      ) {
        onDone?.();
        onClose();
      }
    });

  return (
    <Sheet open={open} onClose={onClose} title={`Confirm step ${op.seq}: ${op.description}`} footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Confirm" />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          At <span className="font-mono text-[12px] text-fg">{op.work_centre}</span> {op.work_centre_name}. {qty(ready)} {w.item.uom} {ready === 1 ? "is" : "are"} ready here. Hours are charged to work in progress at{" "}
          {money(op.rate)} an hour; leave them empty to book the standard time.
        </p>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label={`Good (${w.item.uom})`} error={s.errors.qty_good}>
            <NumInput value={good} onChange={setGood} label="Good quantity" />
          </Field>
          <Field label={`Scrapped (${w.item.uom})`} error={s.errors.qty_scrap}>
            <NumInput value={scrap} onChange={setScrap} label="Scrapped quantity" placeholder="0" />
          </Field>
          {toNumber(scrap) > 0 ? (
            <div className="sm:col-span-2">
              <Field label="Why scrapped" required error={s.errors.scrap_reason}>
                <input className="input" maxLength={200} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Example: ribbon torn while tying" />
              </Field>
            </div>
          ) : null}
          <Field label="Setup hours" hint={first ? `Standard ${hrs(op.planned_setup_hours)}` : "Already set up"} error={s.errors.setup_hours}>
            <NumInput value={setup} onChange={setSetup} places={3} label="Setup hours" placeholder={String(stdSetup)} />
          </Field>
          <Field label="Run hours" hint={`Standard ${hrs(stdRun)} for ${qty(moved)}`} error={s.errors.run_hours}>
            <NumInput value={run} onChange={setRun} places={3} label="Run hours" placeholder={String(stdRun)} />
          </Field>
          <Field label="Operator">
            <input className="input" maxLength={80} value={operator} onChange={(e) => setOperator(e.target.value)} />
          </Field>
          <Field label="Date" hint="Today if left empty" error={s.errors.date}>
            <input className="input" type="date" min={w.date} max={isoDay()} value={day} onChange={(e) => setDay(e.target.value)} />
          </Field>
        </div>
        <label className="flex items-start gap-2 text-[13px]">
          <input type="checkbox" className="mt-0.5" checked={final} onChange={(e) => setFinal(e.target.checked)} />
          <span>
            This step is finished
            <span className="block text-[12px] text-fg-subtle">No more hours or units will be booked on it. Leave it open for a partial report.</span>
          </span>
        </label>
        <Field label="Note">
          <input className="input" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
        <div className="flex items-baseline justify-between rounded-md border border-line bg-bg-subtle px-3 py-2 text-[13px]">
          <span className="text-fg-muted">Booked to work in progress</span>
          <span className="num font-medium">
            {hrs(hoursUsed)} · {money(cost)}
          </span>
        </div>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

export function ConfirmationsCard({ wo: w, canCancel, onCancel }: { wo: WorkOrderDetail; canCancel: boolean; onCancel: (c: OperationConfirmationRow) => void }) {
  if (!w.confirmations.length) return null;
  return (
    <Card title="Confirmations">
      <div className="overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th>Date</th>
              <th className="w-12">Step</th>
              <th className="num">Good</th>
              <th className="num">Scrap</th>
              <th className="num">Hours</th>
              <th className="num">Cost</th>
              <th>Details</th>
              {canCancel ? <th className="w-24" /> : null}
            </tr>
          </thead>
          <tbody>
            {w.confirmations.map((c) => (
              <tr key={c.id} className={c.cancelled || c.is_cancellation ? "text-fg-subtle" : undefined}>
                <td className="whitespace-nowrap">
                  {date(c.date)}
                  <div className="text-[12px] text-fg-subtle">{c.operator || actorName(c.by)}</div>
                </td>
                <td className="font-mono text-[12px]">{c.seq ?? "—"}</td>
                <td className="num">{qty(c.qty_good)}</td>
                <td className={clsx("num", toNumber(c.qty_scrap) > 0 && !c.cancelled ? "text-danger" : undefined)}>{toNumber(c.qty_scrap) ? qty(c.qty_scrap) : "—"}</td>
                <td className="num">{hrs(c.hours)}</td>
                <td className="num">{money(c.cost)}</td>
                <td className="max-w-[260px] text-[13px] text-fg-muted">
                  <div className="flex flex-wrap items-baseline gap-x-2">
                    {c.is_cancellation ? <Badge>Cancellation</Badge> : null}
                    {c.cancelled ? <Badge>Cancelled</Badge> : null}
                    {c.final && !c.is_cancellation ? <span>step finished</span> : null}
                    {c.scrap_reason && toNumber(c.qty_scrap) > 0 ? <span>{c.scrap_reason}</span> : null}
                    {c.note ? <span className="truncate">{c.note}</span> : null}
                    {c.journal_entry_id ? (
                      <Link href={`/books/journals/${c.journal_entry_id}`} className="hover:text-fg hover:underline">
                        journal
                      </Link>
                    ) : null}
                  </div>
                </td>
                {canCancel ? (
                  <td className="text-right">
                    {!c.cancelled && !c.is_cancellation ? (
                      <Button size="sm" variant="ghost" onClick={() => onCancel(c)} title="Take this confirmation back">
                        <Undo2 className="size-3.5" /> Cancel
                      </Button>
                    ) : null}
                  </td>
                ) : null}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

export function CancelConfirmationSheet({ open, onClose, wo: w, conf, onDone }: { open: boolean; onClose: () => void; wo: WorkOrderDetail; conf: OperationConfirmationRow | null; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [reason, setReason] = useState("");
  useEffect(() => {
    if (!open) return;
    setReason("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  if (!conf) return null;
  const why = reason.trim().length < 3 ? "Say why it is taken back" : null;
  const submit = () =>
    s.run(async () => {
      const out = await cancelConfirmation({ confirmation_id: conf.id, reason: reason.trim() });
      if (reportOutcome(toast, out, { title: `Confirmation on step ${conf.seq} cancelled`, body: `${money(conf.cost)} comes out of work in progress and the journal is reversed.` })) {
        onDone?.();
        onClose();
      }
    });
  return (
    <Sheet open={open} onClose={onClose} title={`Cancel a confirmation on ${w.number}`} footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Cancel confirmation" variant="danger" />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          Step {conf.seq} on {date(conf.date)}: {qty(conf.qty_good)} good
          {toNumber(conf.qty_scrap) ? `, ${qty(conf.qty_scrap)} scrapped` : ""}, {hrs(conf.hours)} costing {money(conf.cost)}. A reversing row and a reversing journal are added; nothing is deleted.
        </p>
        <Field label="Reason" required error={s.errors.reason}>
          <input className="input" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Example: booked on the wrong order" />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

/* ------------------------------------------------------------------ cost comparison */

function VarianceCell({ v }: { v: unknown }) {
  const n = toNumber(v);
  if (!n) return <span className="text-fg-subtle">—</span>;
  return <span className={n > 0 ? "text-danger" : "text-ok"}>{n > 0 ? "+" : "−"}{money(Math.abs(n))}</span>;
}

export function ComparisonCard({ wo: w }: { wo: WorkOrderDetail }) {
  const c = w.comparison;
  const done = toNumber(c.qty_done);
  const open = w.status === "released" || w.status === "in_progress" || w.status === "completed";
  return (
    <Card title="Cost comparison">
      <div className="overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th>Line</th>
              <th className="num">Planned</th>
              <th className="num" title="Planned cost for the quantity finished so far">
                Target
              </th>
              <th className="num">Actual</th>
              <th className="num">Variance</th>
              <th>Why</th>
            </tr>
          </thead>
          <tbody>
            {c.rows.map((r, i) => {
              const parts: string[] = [];
              if (toNumber(r.quantity_variance)) parts.push(`usage ${toNumber(r.quantity_variance) > 0 ? "+" : "−"}${money(Math.abs(toNumber(r.quantity_variance)))}`);
              if (toNumber(r.price_variance)) parts.push(`price ${toNumber(r.price_variance) > 0 ? "+" : "−"}${money(Math.abs(toNumber(r.price_variance)))}`);
              if (toNumber(r.efficiency_variance)) parts.push(`hours ${toNumber(r.efficiency_variance) > 0 ? "+" : "−"}${money(Math.abs(toNumber(r.efficiency_variance)))}`);
              return (
                <tr key={i}>
                  <td className="max-w-[260px]">
                    <div className="truncate">{r.label}</div>
                    {r.actual_qty !== null && r.target_qty !== null ? (
                      <div className="text-[12px] text-fg-subtle">
                        {r.uom === "hours" ? `${hrs(r.actual_qty)} against ${hrs(r.target_qty)}` : `${qty(r.actual_qty)} against ${qty(r.target_qty)} ${r.uom ?? ""}`}
                      </div>
                    ) : null}
                  </td>
                  <td className="num text-fg-muted">{money(r.planned)}</td>
                  <td className="num text-fg-muted">{money(r.target)}</td>
                  <td className="num">{money(r.actual)}</td>
                  <td className="num">
                    <VarianceCell v={r.variance} />
                  </td>
                  <td className="text-[12px] text-fg-muted">{parts.join(", ") || "—"}</td>
                </tr>
              );
            })}
            <tr>
              <td className="border-t border-line-strong font-medium">Total</td>
              <td className="num border-t border-line-strong text-fg-muted">{money(c.planned)}</td>
              <td className="num border-t border-line-strong text-fg-muted">{money(c.target)}</td>
              <td className="num border-t border-line-strong font-medium">{money(c.actual)}</td>
              <td className="num border-t border-line-strong font-medium">
                <VarianceCell v={c.variance} />
              </td>
              <td className="border-t border-line-strong" />
            </tr>
          </tbody>
        </table>
      </div>
      <div className="grid gap-x-8 gap-y-1.5 border-t border-line px-4 py-3 text-[13px] sm:grid-cols-2">
        <div className="flex items-baseline justify-between gap-4">
          <span className="text-fg-muted">Planned unit cost</span>
          <span className="num">{c.planned_unit_cost !== null ? money(c.planned_unit_cost) : "—"}</span>
        </div>
        <div className="flex items-baseline justify-between gap-4">
          <span className="text-fg-muted">Actual unit cost</span>
          <span className="num">{c.actual_unit_cost !== null ? money(c.actual_unit_cost) : "—"}</span>
        </div>
      </div>
      {open && done < toNumber(c.qty) ? (
        <div className="border-t border-line px-4 py-3 text-[12px] text-fg-subtle">
          Target is the planned cost of the {qty(done)} finished so far. Actual includes everything issued and confirmed, so the variance narrows as more is finished and settles when the order closes.
        </div>
      ) : null}
    </Card>
  );
}
