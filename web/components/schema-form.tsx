"use client";

import clsx from "clsx";
import { Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { date, money, qty as fmtQty } from "@/lib/format";
import { labelFor, pathKey, resolve, setAt, type Path, type Resolved } from "@/lib/schema";
import type { Customer, Item, JsonSchema } from "@/lib/types";

export interface RefLabel {
  label: string;
  href?: string;
}

export interface Lookups {
  customers?: Customer[];
  items?: Item[];
  /** Any uuid -> a readable label (invoice numbers, order numbers, ...). */
  refs?: Record<string, RefLabel>;
}

type Obj = Record<string, unknown>;

/** Links the system keeps for itself. A person reads the bank narration instead. */
const INTERNAL = new Set(["bank_line_id"]);

interface Props {
  schema: JsonSchema;
  value: Obj;
  editing?: boolean;
  onChange?: (v: Obj) => void;
  lookups?: Lookups;
  errors?: Record<string, string>;
}

/** Renders a command payload as a readable form, generated from its JSON schema. */
export function SchemaForm({ schema, value, editing = false, onChange, lookups = {}, errors = {} }: Props) {
  const props = schema.properties ?? {};
  const required = schema.required ?? [];
  const keys = Object.keys(props).filter((k) => !INTERNAL.has(k) && (editing || value[k] !== undefined || required.includes(k)));
  // Values the schema doesn't know about still get shown.
  const extra = editing ? [] : Object.keys(value).filter((k) => !(k in props));

  const set = (path: Path, v: unknown) => onChange?.(setAt(value, path, v));

  if (keys.length === 0 && extra.length === 0) return <div className="text-[13px] text-fg-subtle">No details.</div>;

  return (
    <div className="space-y-3.5">
      {keys.map((key) => {
        const s = resolve(props[key], schema, key);
        const isRequired = required.includes(key);
        const err = errors[key];
        const wide = s.kind === "objects" || s.kind === "longtext";
        return (
          <div key={key} className={clsx(wide ? "" : "grid gap-1 sm:grid-cols-[150px_1fr] sm:gap-4")}>
            <div className="pt-1.5 text-[13px] text-fg-subtle">
              {labelFor(key, s)}
              {editing && isRequired ? <span className="text-accent"> *</span> : null}
            </div>
            <div className={clsx("min-w-0", wide && "mt-1")}>
              {editing ? (
                <EditField fieldKey={key} s={s} value={value[key]} required={isRequired} lookups={lookups} errors={errors} path={[key]} onSet={set} root={schema} />
              ) : (
                <ReadField fieldKey={key} s={s} value={value[key]} lookups={lookups} root={schema} />
              )}
              {err ? <div className="mt-1 text-[12px] text-danger">{err}</div> : null}
            </div>
          </div>
        );
      })}
      {extra.map((key) => (
        <div key={key} className="grid gap-1 sm:grid-cols-[150px_1fr] sm:gap-4">
          <div className="pt-1.5 text-[13px] text-fg-subtle">{key.replace(/_/g, " ")}</div>
          <div className="pt-1.5 text-[13px] break-words">{plain(value[key])}</div>
        </div>
      ))}
    </div>
  );
}

function plain(v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "string") {
    if (/^\d{4}-\d{2}-\d{2}$/.test(v)) return date(v);
    // Stored codes like "bank" or "goods_returned" read as words.
    if (/^[a-z][a-z0-9_]*$/.test(v)) {
      const w = v.replace(/_/g, " ");
      return w.charAt(0).toUpperCase() + w.slice(1);
    }
    return v;
  }
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (typeof v === "number") return String(v);
  return JSON.stringify(v);
}

function refLabel(key: string, id: string, lookups: Lookups): RefLabel | null {
  if (lookups.refs?.[id]) return lookups.refs[id];
  if (key === "customer_id") {
    const c = lookups.customers?.find((x) => x.id === id);
    if (c) return { label: c.name, href: `/sales/customers/${c.id}` };
  }
  if (key === "item_id") {
    const it = lookups.items?.find((x) => x.id === id);
    if (it) return { label: `${it.name} (${it.sku})` };
  }
  return null;
}

function UuidValue({ fieldKey, id, lookups }: { fieldKey: string; id: string; lookups: Lookups }) {
  const r = refLabel(fieldKey, id, lookups);
  if (!r) return <span className="font-mono text-[12px] text-fg-muted" title={id}>{id.slice(0, 8)}…</span>;
  return r.href ? (
    <Link href={r.href} className="underline decoration-line-strong underline-offset-2 hover:decoration-accent">
      {r.label}
    </Link>
  ) : (
    <span>{r.label}</span>
  );
}

function ReadField({ fieldKey, s, value, lookups, root }: { fieldKey: string; s: Resolved; value: unknown; lookups: Lookups; root: JsonSchema }): ReactNode {
  if (value === undefined || value === null || value === "") return <div className="pt-1.5 text-[13px] text-fg-subtle">—</div>;
  switch (s.kind) {
    case "boolean":
      return <div className="pt-1.5 text-[13px]">{value ? "Yes" : "No"}</div>;
    case "uuid":
      return (
        <div className="pt-1.5 text-[13px]">
          <UuidValue fieldKey={fieldKey} id={String(value)} lookups={lookups} />
        </div>
      );
    case "longtext":
      return <div className="rounded-md border border-line bg-bg-subtle px-3 py-2.5 text-[13px] leading-relaxed whitespace-pre-wrap">{String(value)}</div>;
    case "decimal":
    case "number":
      return <div className="pt-1.5 text-[13px] tabular-nums">{/(rate|amount|limit|price)/.test(fieldKey) ? money(value) : fmtQty(value)}</div>;
    case "list":
      return (
        <div className="flex flex-wrap gap-1.5 pt-1">
          {(value as unknown[]).map((v, i) => (
            <span key={i} className="rounded bg-bg-muted px-1.5 py-0.5 text-[13px]">
              {s.items?.format === "uuid" ? <UuidValue fieldKey={fieldKey.replace(/s$/, "")} id={String(v)} lookups={lookups} /> : plain(v)}
            </span>
          ))}
        </div>
      );
    case "objects":
      return <ObjectsTable rows={value as Obj[]} itemSchema={s.items ?? {}} root={root} lookups={lookups} />;
    default:
      return <div className="pt-1.5 text-[13px] break-words">{plain(value)}</div>;
  }
}

function columnsFor(rows: Obj[], itemSchema: JsonSchema, root: JsonSchema, editing: boolean): string[] {
  const props = itemSchema.properties ?? {};
  const required = itemSchema.required ?? [];
  return Object.keys(props).filter((k) => {
    if (required.includes(k) || rows.some((r) => r[k] !== undefined && r[k] !== null)) return true;
    if (!editing) return false;
    const s = resolve(props[k], root, k);
    // Offer short editable scalars (qty, rate, discount) but not raw ids or long text.
    return s.kind === "decimal" || s.kind === "number" || s.kind === "integer" || (s.kind === "text" && (s.maxLength ?? 0) <= 80);
  });
}

function ObjectsTable({ rows, itemSchema, root, lookups }: { rows: Obj[]; itemSchema: JsonSchema; root: JsonSchema; lookups: Lookups }) {
  const cols = columnsFor(rows, itemSchema, root, false);
  const props = itemSchema.properties ?? {};
  return (
    <div className="overflow-x-auto rounded-md border border-line">
      <table className="table">
        <thead>
          <tr>
            <th className="w-8">#</th>
            {cols.map((c) => {
              const s = resolve(props[c], root, c);
              return (
                <th key={c} className={clsx(isNumeric(s) && "num")}>
                  {labelFor(c, s)}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              <td className="text-fg-subtle tabular-nums">{i + 1}</td>
              {cols.map((c) => {
                const s = resolve(props[c], root, c);
                const v = r[c];
                return (
                  <td key={c} className={clsx(isNumeric(s) && "num")}>
                    {v === undefined || v === null || v === "" ? (
                      <span className="text-fg-subtle">—</span>
                    ) : s.kind === "uuid" ? (
                      <UuidValue fieldKey={c} id={String(v)} lookups={lookups} />
                    ) : c === "sku" ? (
                      <SkuLabel sku={String(v)} items={lookups.items} />
                    ) : isNumeric(s) ? (
                      /(rate|amount|price)/.test(c) ? money(v) : fmtQty(v)
                    ) : (
                      plain(v)
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function SkuLabel({ sku, items }: { sku: string; items?: Item[] }) {
  const it = items?.find((x) => x.sku === sku);
  return it ? (
    <span>
      {it.name} <span className="text-fg-subtle">{sku}</span>
    </span>
  ) : (
    <span>{sku}</span>
  );
}

function isNumeric(s: Resolved) {
  return s.kind === "decimal" || s.kind === "number" || s.kind === "integer";
}

/* ------------------------------------------------------------------ edit */

interface EditProps {
  fieldKey: string;
  s: Resolved;
  value: unknown;
  required: boolean;
  lookups: Lookups;
  errors: Record<string, string>;
  path: Path;
  onSet: (path: Path, v: unknown) => void;
  root: JsonSchema;
  compact?: boolean;
}

function EditField({ fieldKey, s, value, required, lookups, errors, path, onSet, root, compact }: EditProps): ReactNode {
  const invalid = !!errors[pathKey(path)];
  const clearOrSet = (v: string, transform: (x: string) => unknown = (x) => x) => onSet(path, v === "" && !required ? undefined : transform(v));
  const cls = clsx("input", compact && "h-7 text-[13px]");

  if (fieldKey === "customer_id" && lookups.customers?.length) {
    return (
      <select className={cls} aria-invalid={invalid} value={String(value ?? "")} onChange={(e) => clearOrSet(e.target.value)}>
        {!value ? <option value="">Choose a customer</option> : null}
        {lookups.customers.map((c) => (
          <option key={c.id} value={c.id}>
            {c.name}
          </option>
        ))}
      </select>
    );
  }
  if ((fieldKey === "sku" || fieldKey === "item_id") && lookups.items?.length) {
    const byId = fieldKey === "item_id";
    const current = String(value ?? "");
    const known = lookups.items.some((it) => (byId ? it.id : it.sku) === current);
    return (
      <select className={cls} aria-invalid={invalid} value={current} onChange={(e) => clearOrSet(e.target.value)}>
        <option value="">{required ? "Choose an item" : "None"}</option>
        {!known && current ? <option value={current}>{current}</option> : null}
        {lookups.items.map((it) => (
          <option key={it.id} value={byId ? it.id : it.sku}>
            {it.name} ({it.sku})
          </option>
        ))}
      </select>
    );
  }

  switch (s.kind) {
    case "boolean":
      return (
        <button
          type="button"
          role="switch"
          aria-checked={!!value}
          onClick={() => onSet(path, !value)}
          className={clsx("mt-1 inline-flex h-5 w-9 items-center rounded-full p-0.5 transition-colors", value ? "bg-accent" : "bg-line-strong")}
        >
          <span className={clsx("size-4 rounded-full bg-white shadow transition-transform", !!value && "translate-x-4")} />
        </button>
      );
    case "enum":
      return (
        <select className={cls} aria-invalid={invalid} value={String(value ?? "")} onChange={(e) => clearOrSet(e.target.value)}>
          {!required || value === undefined ? <option value="">—</option> : null}
          {(s.enum ?? []).map((o) => (
            <option key={String(o)} value={String(o)}>
              {String(o)}
            </option>
          ))}
        </select>
      );
    case "decimal":
      return (
        <input
          className={clsx(cls, "text-right tabular-nums")}
          inputMode="decimal"
          aria-invalid={invalid}
          value={value === undefined || value === null ? "" : String(value)}
          onChange={(e) => clearOrSet(e.target.value.replace(/[^0-9.]/g, ""))}
        />
      );
    case "integer":
    case "number":
      return (
        <input
          className={clsx(cls, "text-right tabular-nums")}
          type="number"
          step={s.kind === "integer" ? 1 : "any"}
          min={s.minimum}
          max={s.maximum}
          aria-invalid={invalid}
          value={value === undefined || value === null ? "" : String(value)}
          onChange={(e) => clearOrSet(e.target.value, (x) => (s.kind === "integer" ? parseInt(x, 10) : Number(x)))}
        />
      );
    case "date":
      return <input className={cls} type="date" aria-invalid={invalid} value={String(value ?? "")} onChange={(e) => clearOrSet(e.target.value)} />;
    case "longtext":
      return (
        <textarea
          className="input font-[inherit]"
          rows={Math.min(14, Math.max(4, String(value ?? "").split("\n").length + 1))}
          aria-invalid={invalid}
          maxLength={s.maxLength}
          value={String(value ?? "")}
          onChange={(e) => clearOrSet(e.target.value)}
        />
      );
    case "uuid":
      // References are not hand-edited; show what they point to.
      return (
        <div className="pt-1.5 text-[13px]">
          {value ? <UuidValue fieldKey={fieldKey} id={String(value)} lookups={lookups} /> : <span className="text-fg-subtle">—</span>}
        </div>
      );
    case "list":
      if (s.items?.format === "uuid") return <ReadField fieldKey={fieldKey} s={s} value={value} lookups={lookups} root={root} />;
      return (
        <input
          className={cls}
          aria-invalid={invalid}
          value={Array.isArray(value) ? value.join(", ") : ""}
          placeholder="Comma separated"
          onChange={(e) =>
            onSet(
              path,
              e.target.value
                .split(",")
                .map((x) => x.trim())
                .filter(Boolean),
            )
          }
        />
      );
    case "objects":
      return <ObjectsEditor rows={(value as Obj[]) ?? []} itemSchema={s.items ?? {}} root={root} lookups={lookups} errors={errors} path={path} onSet={onSet} minItems={s.minItems} />;
    case "object":
      return <pre className="overflow-x-auto rounded-md border border-line bg-bg-subtle px-3 py-2 text-[12px]">{JSON.stringify(value ?? {}, null, 2)}</pre>;
    default:
      return <input className={cls} aria-invalid={invalid} maxLength={s.maxLength} value={String(value ?? "")} onChange={(e) => clearOrSet(e.target.value)} />;
  }
}

function ObjectsEditor({
  rows,
  itemSchema,
  root,
  lookups,
  errors,
  path,
  onSet,
  minItems,
}: {
  rows: Obj[];
  itemSchema: JsonSchema;
  root: JsonSchema;
  lookups: Lookups;
  errors: Record<string, string>;
  path: Path;
  onSet: (path: Path, v: unknown) => void;
  minItems?: number;
}) {
  const cols = columnsFor(rows, itemSchema, root, true);
  const props = itemSchema.properties ?? {};
  const required = itemSchema.required ?? [];
  return (
    <div className="space-y-2">
      <div className="overflow-x-auto rounded-md border border-line">
        <table className="table">
          <thead>
            <tr>
              <th className="w-8">#</th>
              {cols.map((c) => {
                const s = resolve(props[c], root, c);
                return (
                  <th key={c} className={clsx(isNumeric(s) && "num")}>
                    {labelFor(c, s)}
                    {required.includes(c) ? <span className="text-accent"> *</span> : null}
                  </th>
                );
              })}
              <th className="w-8" />
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>
                <td className="text-fg-subtle tabular-nums">{i + 1}</td>
                {cols.map((c) => {
                  const s = resolve(props[c], root, c);
                  const p = [...path, i, c];
                  return (
                    <td key={c} className={clsx("py-1.5", isNumeric(s) ? "w-28" : "min-w-[180px]")}>
                      <EditField fieldKey={c} s={s} value={r[c]} required={required.includes(c)} lookups={lookups} errors={errors} path={p} onSet={onSet} root={root} compact />
                      {errors[pathKey(p)] ? <div className="mt-0.5 text-[12px] text-danger">{errors[pathKey(p)]}</div> : null}
                    </td>
                  );
                })}
                <td className="py-1.5">
                  <button
                    type="button"
                    onClick={() => onSet(path, rows.filter((_, j) => j !== i))}
                    disabled={rows.length <= (minItems ?? 0)}
                    className="rounded p-1 text-fg-subtle hover:bg-bg-hover hover:text-danger disabled:opacity-30"
                    aria-label={`Remove line ${i + 1}`}
                  >
                    <Trash2 className="size-3.5" />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <button type="button" onClick={() => onSet(path, [...rows, {}])} className="inline-flex items-center gap-1 text-[13px] font-medium text-fg-muted hover:text-fg">
        <Plus className="size-3.5" /> Add line
      </button>
    </div>
  );
}
