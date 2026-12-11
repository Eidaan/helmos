// Helpers for rendering command payloads from their JSON schema (pydantic output).
import type { JsonSchema } from "./types";

export type FieldKind =
  | "text" // short string
  | "longtext"
  | "date"
  | "uuid"
  | "decimal" // number or numeric string; kept as a string
  | "integer"
  | "number"
  | "boolean"
  | "enum"
  | "objects" // array of objects (lines)
  | "list" // array of scalars
  | "object"
  | "unknown";

export interface Resolved extends JsonSchema {
  nullable?: boolean;
  kind: FieldKind;
}

export function deref(s: JsonSchema | undefined, root: JsonSchema): JsonSchema {
  if (!s) return {};
  if (s.$ref) {
    const name = s.$ref.split("/").pop() ?? "";
    return deref(root.$defs?.[name], root);
  }
  return s;
}

/** Collapse $ref and anyOf into one schema with a field kind. */
export function resolve(raw: JsonSchema | undefined, root: JsonSchema, key = ""): Resolved {
  let s = deref(raw, root);
  let nullable = false;
  let decimal = false;
  if (s.anyOf) {
    const variants = s.anyOf.map((v) => deref(v, root));
    nullable = variants.some((v) => v.type === "null");
    const nonNull = variants.filter((v) => v.type !== "null");
    const types = new Set(nonNull.map((v) => v.type));
    decimal = types.has("number") && types.has("string");
    const primary = nonNull.find((v) => v.type === "number") ?? nonNull[0] ?? {};
    s = { ...primary, title: s.title ?? primary.title, default: s.default, description: s.description ?? primary.description };
  }
  const base: Resolved = { ...s, nullable, kind: "unknown" };
  if (decimal) return { ...base, kind: "decimal" };
  switch (s.type) {
    case "boolean":
      return { ...base, kind: "boolean" };
    case "integer":
      return { ...base, kind: "integer" };
    case "number":
      return { ...base, kind: "number" };
    case "array": {
      const it = deref(s.items, root);
      return { ...base, items: it, kind: it.type === "object" || it.properties ? "objects" : "list" };
    }
    case "object":
      return { ...base, kind: "object" };
    case "string":
      if (s.enum) return { ...base, kind: "enum" };
      if (s.format === "uuid") return { ...base, kind: "uuid" };
      if (s.format === "date") return { ...base, kind: "date" };
      if ((s.maxLength ?? 0) > 300 || /body|notes|address|message/.test(key)) return { ...base, kind: "longtext" };
      return { ...base, kind: "text" };
    default:
      if (s.enum) return { ...base, kind: "enum" };
      return base;
  }
}

export function labelFor(key: string, s: JsonSchema): string {
  const t = s.title ?? key;
  if (t === key) return key.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
  return t.replace(/\bId\b/, "").replace(/\bIds\b/, "").trim() || t;
}

export type Path = (string | number)[];

export function pathKey(p: Path): string {
  return p.join(".");
}

export function setAt<T>(obj: T, path: Path, value: unknown): T {
  if (path.length === 0) return value as T;
  const [head, ...rest] = path;
  const clone: Record<string | number, unknown> | unknown[] = Array.isArray(obj) ? [...obj] : { ...(obj as Record<string, unknown>) };
  const cur = (clone as Record<string | number, unknown>)[head];
  const next = setAt(cur ?? (typeof rest[0] === "number" ? [] : {}), rest, value);
  if (next === undefined && !Array.isArray(clone)) delete (clone as Record<string, unknown>)[head as string];
  else (clone as Record<string | number, unknown>)[head] = next;
  return clone as T;
}

export interface Change {
  path: string;
  before: unknown;
  after: unknown;
}

function isPlainObject(v: unknown): v is Record<string, unknown> {
  return !!v && typeof v === "object" && !Array.isArray(v);
}

/** Field-level differences between two payloads. Arrays of objects are compared row by row. */
export function diff(a: unknown, b: unknown, base = ""): Change[] {
  if (JSON.stringify(a) === JSON.stringify(b)) return [];
  if (isPlainObject(a) && isPlainObject(b)) {
    const keys = Array.from(new Set([...Object.keys(a), ...Object.keys(b)]));
    return keys.flatMap((k) => diff(a[k], b[k], base ? `${base}.${k}` : k));
  }
  if (Array.isArray(a) && Array.isArray(b) && (a.some(isPlainObject) || b.some(isPlainObject))) {
    const n = Math.max(a.length, b.length);
    const out: Change[] = [];
    for (let i = 0; i < n; i++) {
      const p = `${base}[${i}]`;
      if (i >= a.length) out.push({ path: p, before: undefined, after: b[i] });
      else if (i >= b.length) out.push({ path: p, before: a[i], after: undefined });
      else out.push(...diff(a[i], b[i], p));
    }
    return out;
  }
  return [{ path: base, before: a, after: b }];
}

/** Client-side check for required fields and simple bounds. Keys match server error keys (lines.0.qty). */
export function validate(value: Record<string, unknown>, schema: JsonSchema, root: JsonSchema = schema, base: Path = []): Record<string, string> {
  const errors: Record<string, string> = {};
  const props = schema.properties ?? {};
  for (const [key, raw] of Object.entries(props)) {
    const s = resolve(raw, root, key);
    const v = value?.[key];
    const p = [...base, key];
    const empty = v === undefined || v === null || v === "" || (Array.isArray(v) && v.length === 0);
    if (empty) {
      if ((schema.required ?? []).includes(key) && !(s.kind === "boolean")) errors[pathKey(p)] = "Required";
      if (Array.isArray(v) && s.minItems && v.length < s.minItems) errors[pathKey(p)] = `Add at least ${s.minItems}`;
      continue;
    }
    if (typeof v === "string") {
      if (s.minLength && v.length < s.minLength) errors[pathKey(p)] = `At least ${s.minLength} characters`;
      if (s.maxLength && v.length > s.maxLength) errors[pathKey(p)] = `At most ${s.maxLength} characters`;
    }
    if (s.kind === "decimal" || s.kind === "number" || s.kind === "integer") {
      const n = Number(v);
      if (!Number.isFinite(n)) errors[pathKey(p)] = "Must be a number";
      else if (s.exclusiveMinimum !== undefined && n <= s.exclusiveMinimum) errors[pathKey(p)] = `Must be more than ${s.exclusiveMinimum}`;
      else if (s.minimum !== undefined && n < s.minimum) errors[pathKey(p)] = `Must be at least ${s.minimum}`;
      else if (s.maximum !== undefined && n > s.maximum) errors[pathKey(p)] = `Must be at most ${s.maximum}`;
    }
    if (s.kind === "objects" && Array.isArray(v) && s.items) {
      v.forEach((row, i) => Object.assign(errors, validate(row as Record<string, unknown>, s.items as JsonSchema, root, [...p, i])));
    }
  }
  return errors;
}
