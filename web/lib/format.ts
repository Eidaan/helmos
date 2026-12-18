const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", minimumFractionDigits: 2, maximumFractionDigits: 2 });
const inrCompact = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
const num = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 3 });

export function toNumber(v: unknown): number {
  if (typeof v === "number") return v;
  if (typeof v === "string" && v.trim() !== "") {
    const n = Number(v);
    return Number.isFinite(n) ? n : NaN;
  }
  return NaN;
}

/** ₹3,415.00 (en-IN grouping, so 1,13,167.00 for a lakh). */
export function money(v: unknown, fallback = "—"): string {
  const n = toNumber(v);
  return Number.isFinite(n) ? inr.format(n) : fallback;
}

/** ₹1,13,167 without paise, for headline figures. */
export function moneyShort(v: unknown, fallback = "—"): string {
  const n = toNumber(v);
  return Number.isFinite(n) ? inrCompact.format(n) : fallback;
}

export function qty(v: unknown): string {
  const n = toNumber(v);
  return Number.isFinite(n) ? num.format(n) : String(v ?? "");
}

export function pct(v: unknown, digits = 0): string {
  const n = toNumber(v);
  if (!Number.isFinite(n)) return "—";
  return `${(n * 100).toFixed(digits)}%`;
}

export function rate(v: unknown): string {
  const n = toNumber(v);
  return Number.isFinite(n) ? `${num.format(n)}%` : "—";
}

const dateFmt = new Intl.DateTimeFormat("en-IN", { day: "2-digit", month: "short", year: "numeric" });
const dateTimeFmt = new Intl.DateTimeFormat("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });

function parse(v: string): Date | null {
  // Bare dates are calendar days: parse at local midnight so they never shift a day.
  const d = /^\d{4}-\d{2}-\d{2}$/.test(v) ? new Date(`${v}T00:00:00`) : new Date(v);
  return Number.isNaN(d.getTime()) ? null : d;
}

export function date(v: string | null | undefined): string {
  if (!v) return "—";
  const d = parse(v);
  return d ? dateFmt.format(d) : v;
}

export function dateTime(v: string | null | undefined): string {
  if (!v) return "—";
  const d = parse(v);
  return d ? dateTimeFmt.format(d) : v;
}

export function ago(v: string | null | undefined, now: number = Date.now()): string {
  if (!v) return "";
  const d = parse(v);
  if (!d) return "";
  const s = Math.max(0, Math.round((now - d.getTime()) / 1000));
  if (s < 60) return "just now";
  const m = Math.round(s / 60);
  if (m < 60) return `${m}m`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h}h`;
  const days = Math.round(h / 24);
  if (days < 30) return `${days}d`;
  return date(v);
}

/** "just now", "5m ago", or the date once it is older than a month. */
export function agoText(v: string | null | undefined, now: number = Date.now()): string {
  const a = ago(v, now);
  return !a || a === "just now" || !/^\d+[mhd]$/.test(a) ? a : `${a} ago`;
}

const ACRONYMS = new Set(["gst", "tds", "tcs", "msme", "pf", "esi", "pt", "bom", "wip", "irn", "itc", "gstr", "llm", "mcp"]);

/** order_intake -> Order intake; o2c.create_sales_order -> Create sales order. */
export function humanize(v: string | null | undefined): string {
  if (!v) return "";
  const last = v.includes(".") ? v.slice(v.lastIndexOf(".") + 1) : v;
  const words = last.replace(/[_-]+/g, " ").trim().split(/\s+/);
  const s = words.map((w) => (ACRONYMS.has(w.toLowerCase()) ? w.toUpperCase() : w)).join(" ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export function initials(name: string): string {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase())
    .join("");
}

export function ms(v: number): string {
  if (v < 1) return "<1 ms";
  if (v < 1000) return `${Math.round(v)} ms`;
  return `${(v / 1000).toFixed(2)} s`;
}

/** Keys that hold rupee amounts in free-form evidence. */
export function looksLikeMoneyKey(key: string): boolean {
  return /(amount|exposure|limit|total|outstanding|value|balance|gross|taxable|collected)/i.test(key);
}

export const GST_STATES: Record<string, string> = {
  "01": "Jammu and Kashmir",
  "02": "Himachal Pradesh",
  "03": "Punjab",
  "04": "Chandigarh",
  "05": "Uttarakhand",
  "06": "Haryana",
  "07": "Delhi",
  "08": "Rajasthan",
  "09": "Uttar Pradesh",
  "10": "Bihar",
  "11": "Sikkim",
  "12": "Arunachal Pradesh",
  "13": "Nagaland",
  "14": "Manipur",
  "15": "Mizoram",
  "16": "Tripura",
  "17": "Meghalaya",
  "18": "Assam",
  "19": "West Bengal",
  "20": "Jharkhand",
  "21": "Odisha",
  "22": "Chhattisgarh",
  "23": "Madhya Pradesh",
  "24": "Gujarat",
  "26": "Dadra and Nagar Haveli and Daman and Diu",
  "27": "Maharashtra",
  "29": "Karnataka",
  "30": "Goa",
  "31": "Lakshadweep",
  "32": "Kerala",
  "33": "Tamil Nadu",
  "34": "Puducherry",
  "35": "Andaman and Nicobar Islands",
  "36": "Telangana",
  "37": "Andhra Pradesh",
  "38": "Ladakh",
  "97": "Other Territory",
};

export function stateName(code: string | null | undefined): string {
  if (!code) return "—";
  return GST_STATES[code] ? `${GST_STATES[code]} (${code})` : code;
}

/* ------------------------------------------------------------------ calendar days as ISO strings */

const pad = (n: number) => String(n).padStart(2, "0");

/** A local calendar day as 2026-12-11. */
export function isoDay(d: Date = new Date()): string {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function day(v: string): Date {
  return new Date(`${v}T00:00:00`);
}

export function addDays(v: string, n: number): string {
  const d = day(v);
  d.setDate(d.getDate() + n);
  return isoDay(d);
}

export function monthStart(v: string = isoDay()): string {
  return `${v.slice(0, 7)}-01`;
}

export function monthEnd(v: string = isoDay()): string {
  const d = day(monthStart(v));
  return isoDay(new Date(d.getFullYear(), d.getMonth() + 1, 0));
}

/** Last day of the month before the one holding v. */
export function previousMonthEnd(v: string = isoDay()): string {
  return addDays(monthStart(v), -1);
}

/** "Nov 2026" for a month input value or any day in it. */
export function monthLabel(v: string): string {
  const d = day(`${v.slice(0, 7)}-01`);
  return Number.isNaN(d.getTime()) ? v : new Intl.DateTimeFormat("en-IN", { month: "short", year: "numeric" }).format(d);
}

/** Indian short form for chart axes and tight spots: ₹950, ₹42K, ₹4.2L, ₹1.3Cr. */
export function lakhs(v: unknown): string {
  const n = toNumber(v);
  if (!Number.isFinite(n)) return "—";
  const a = Math.abs(n);
  const sign = n < 0 ? "-" : "";
  const trim = (x: number) => (x >= 100 ? x.toFixed(0) : x.toFixed(1).replace(/\.0$/, ""));
  if (a >= 1e7) return `${sign}₹${trim(a / 1e7)}Cr`;
  if (a >= 1e5) return `${sign}₹${trim(a / 1e5)}L`;
  if (a >= 1e3) return `${sign}₹${trim(a / 1e3)}K`;
  return `${sign}₹${a.toFixed(0)}`;
}

const monthFmt = new Intl.DateTimeFormat("en-IN", { month: "short" });
const monthYearFmt = new Intl.DateTimeFormat("en-IN", { month: "long", year: "numeric" });

/** "2026-07" to "Jul". */
export function monthShort(ym: string): string {
  const d = day(`${ym.slice(0, 7)}-01`);
  return Number.isNaN(d.getTime()) ? ym : monthFmt.format(d);
}

/** "2026-07" to "July 2026". */
export function monthLong(ym: string): string {
  const d = day(`${ym.slice(0, 7)}-01`);
  return Number.isNaN(d.getTime()) ? ym : monthYearFmt.format(d);
}
