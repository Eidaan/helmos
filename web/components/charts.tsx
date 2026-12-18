"use client";

import clsx from "clsx";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { lakhs, money, toNumber } from "@/lib/format";

/** Width of an element, kept current as the layout changes. */
function useWidth<T extends HTMLElement>(): [React.RefObject<T | null>, number] {
  const ref = useRef<T | null>(null);
  const [w, setW] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setW(Math.round(e.contentRect.width)));
    ro.observe(el);
    setW(Math.round(el.getBoundingClientRect().width));
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

/** A round step for the axis so grid lines land on ₹50K, ₹1L, ₹2L and so on. */
function niceMax(v: number): number {
  if (v <= 0) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  for (const m of [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}

function Tip({ x, w, children }: { x: number; w: number; children: ReactNode }) {
  const left = Math.min(Math.max(x - 90, 0), Math.max(w - 180, 0));
  return (
    <div
      className="pointer-events-none absolute top-0 z-10 w-[180px] rounded-lg border border-line bg-bg-elevated px-3 py-2 text-[12px] shadow-sm"
      style={{ left }}
    >
      {children}
    </div>
  );
}

export function Legend({ items }: { items: { label: string; tone: "accent" | "muted" | "danger" }[] }) {
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-fg-muted">
      {items.map((i) => (
        <span key={i.label} className="inline-flex items-center gap-1.5">
          <span className={clsx("size-2 rounded-sm", i.tone === "accent" ? "bg-accent" : i.tone === "danger" ? "bg-danger" : "bg-fg-subtle/40")} />
          {i.label}
        </span>
      ))}
    </div>
  );
}

const PAD = { top: 16, right: 8, bottom: 24, left: 52 };

/**
 * Two series side by side per period, the first quiet and the second in the accent,
 * for "what we billed" against "what came in".
 */
export function PairedBars({
  data,
  height = 240,
  names,
  onPick,
}: {
  data: { key: string; label: string; long: string; a: unknown; b: unknown }[];
  height?: number;
  names: [string, string];
  onPick?: (key: string) => void;
}) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const vals = data.flatMap((d) => [toNumber(d.a) || 0, toNumber(d.b) || 0]);
  const max = niceMax(Math.max(0, ...vals));
  const iw = Math.max(w - PAD.left - PAD.right, 0);
  const ih = height - PAD.top - PAD.bottom;
  const slot = data.length ? iw / data.length : 0;
  const bw = Math.max(Math.min(slot * 0.28, 28), 3);
  const y = (v: number) => PAD.top + ih - (Math.max(v, 0) / max) * ih;
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((t) => t * max);

  return (
    <div ref={ref} className="relative w-full" onMouseLeave={() => setHover(null)}>
      {w > 0 ? (
        <svg width={w} height={height} role="img" aria-label={`${names[0]} and ${names[1]} by month`}>
          {ticks.map((t) => (
            <g key={t}>
              <line x1={PAD.left} x2={w - PAD.right} y1={y(t)} y2={y(t)} stroke="var(--line)" />
              <text x={PAD.left - 8} y={y(t)} dy="0.32em" textAnchor="end" className="fill-fg-subtle font-mono text-[10px]">
                {lakhs(t)}
              </text>
            </g>
          ))}
          {data.map((d, i) => {
            const cx = PAD.left + slot * i + slot / 2;
            const a = toNumber(d.a) || 0;
            const b = toNumber(d.b) || 0;
            const dim = hover !== null && hover !== i;
            return (
              <g
                key={d.key}
                onMouseEnter={() => setHover(i)}
                onClick={onPick ? () => onPick(d.key) : undefined}
                className={clsx(onPick && "cursor-pointer")}
                opacity={dim ? 0.45 : 1}
              >
                <rect x={PAD.left + slot * i} y={PAD.top} width={slot} height={ih} fill="transparent" />
                <rect x={cx - bw - 1} y={y(a)} width={bw} height={Math.max(PAD.top + ih - y(a), a > 0 ? 1 : 0)} rx={2} fill="var(--fg-subtle)" fillOpacity={0.35} />
                <rect x={cx + 1} y={y(b)} width={bw} height={Math.max(PAD.top + ih - y(b), b > 0 ? 1 : 0)} rx={2} fill="var(--accent)" />
                <text x={cx} y={height - 6} textAnchor="middle" className="fill-fg-subtle text-[11px]">
                  {d.label}
                </text>
              </g>
            );
          })}
        </svg>
      ) : (
        <div style={{ height }} />
      )}
      {hover !== null && data[hover] ? (
        <Tip x={PAD.left + slot * hover + slot / 2} w={w}>
          <div className="mb-1 font-medium">{data[hover].long}</div>
          <Row label={names[0]} value={money(data[hover].a)} />
          <Row label={names[1]} value={money(data[hover].b)} accent />
        </Tip>
      ) : null}
    </div>
  );
}

function Row({ label, value, accent, danger }: { label: string; value: string; accent?: boolean; danger?: boolean }) {
  return (
    <div className="flex items-center justify-between gap-3">
      <span className="text-fg-muted">{label}</span>
      <span className={clsx("font-mono tabular-nums", accent && "text-accent", danger && "text-danger")}>{value}</span>
    </div>
  );
}

/** One line over time with a soft fill, for a balance such as cash at month end. */
export function TrendLine({ data, height = 140, name }: { data: { key: string; label: string; long: string; v: unknown }[]; height?: number; name: string }) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const vals = data.map((d) => toNumber(d.v) || 0);
  const lo = Math.min(0, ...vals);
  const hi = niceMax(Math.max(...vals, 1));
  const pad = { ...PAD, left: 44 };
  const iw = Math.max(w - pad.left - pad.right, 0);
  const ih = height - pad.top - pad.bottom;
  const x = (i: number) => pad.left + (data.length > 1 ? (iw * i) / (data.length - 1) : iw / 2);
  const y = (v: number) => pad.top + ih - ((v - lo) / (hi - lo || 1)) * ih;
  const line = vals.map((v, i) => `${i ? "L" : "M"}${x(i)},${y(v)}`).join(" ");
  const area = vals.length ? `${line} L${x(vals.length - 1)},${y(lo)} L${x(0)},${y(lo)} Z` : "";

  return (
    <div ref={ref} className="relative w-full" onMouseLeave={() => setHover(null)}>
      {w > 0 ? (
        <svg width={w} height={height} role="img" aria-label={`${name} by month`}>
          {[lo, (lo + hi) / 2, hi].map((t) => (
            <g key={t}>
              <line x1={pad.left} x2={w - pad.right} y1={y(t)} y2={y(t)} stroke="var(--line)" />
              <text x={pad.left - 8} y={y(t)} dy="0.32em" textAnchor="end" className="fill-fg-subtle font-mono text-[10px]">
                {lakhs(t)}
              </text>
            </g>
          ))}
          <path d={area} fill="var(--accent)" fillOpacity={0.08} />
          <path d={line} fill="none" stroke="var(--accent)" strokeWidth={1.75} strokeLinejoin="round" strokeLinecap="round" />
          {data.map((d, i) => (
            <g key={d.key} onMouseEnter={() => setHover(i)}>
              <rect x={x(i) - iw / Math.max(data.length, 1) / 2} y={pad.top} width={iw / Math.max(data.length, 1)} height={ih} fill="transparent" />
              <circle cx={x(i)} cy={y(vals[i])} r={hover === i ? 4 : i === data.length - 1 ? 3 : 0} fill="var(--accent)" />
              <text x={x(i)} y={height - 6} textAnchor="middle" className="fill-fg-subtle text-[11px]">
                {d.label}
              </text>
            </g>
          ))}
        </svg>
      ) : (
        <div style={{ height }} />
      )}
      {hover !== null && data[hover] ? (
        <Tip x={x(hover)} w={w}>
          <div className="mb-1 font-medium">{data[hover].long}</div>
          <Row label={name} value={money(data[hover].v)} accent />
        </Tip>
      ) : null}
    </div>
  );
}

/** Profit or loss per period: losses drop below the line in red. */
export function SignedBars({ data, height = 140, name }: { data: { key: string; label: string; long: string; v: unknown }[]; height?: number; name: string }) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const vals = data.map((d) => toNumber(d.v) || 0);
  const top = niceMax(Math.max(0, ...vals));
  const bottom = -niceMax(Math.max(0, ...vals.map((v) => -v)));
  const lo = Math.min(bottom, 0) === 0 && top > 0 ? 0 : bottom;
  const hi = top || (lo < 0 ? 0 : 1);
  const pad = { ...PAD, left: 44 };
  const iw = Math.max(w - pad.left - pad.right, 0);
  const ih = height - pad.top - pad.bottom;
  const slot = data.length ? iw / data.length : 0;
  const bw = Math.max(Math.min(slot * 0.5, 32), 3);
  const y = (v: number) => pad.top + ih - ((v - lo) / (hi - lo || 1)) * ih;

  return (
    <div ref={ref} className="relative w-full" onMouseLeave={() => setHover(null)}>
      {w > 0 ? (
        <svg width={w} height={height} role="img" aria-label={`${name} by month`}>
          {[lo, 0, hi].filter((t, i, a) => a.indexOf(t) === i).map((t) => (
            <g key={t}>
              <line x1={pad.left} x2={w - pad.right} y1={y(t)} y2={y(t)} stroke={t === 0 ? "var(--line-strong)" : "var(--line)"} />
              <text x={pad.left - 8} y={y(t)} dy="0.32em" textAnchor="end" className="fill-fg-subtle font-mono text-[10px]">
                {lakhs(t)}
              </text>
            </g>
          ))}
          {data.map((d, i) => {
            const v = vals[i];
            const cx = pad.left + slot * i + slot / 2;
            const y0 = y(0);
            const y1 = y(v);
            return (
              <g key={d.key} onMouseEnter={() => setHover(i)} opacity={hover !== null && hover !== i ? 0.45 : 1}>
                <rect x={pad.left + slot * i} y={pad.top} width={slot} height={ih} fill="transparent" />
                <rect x={cx - bw / 2} y={Math.min(y0, y1)} width={bw} height={Math.max(Math.abs(y1 - y0), v ? 1 : 0)} rx={2} fill={v < 0 ? "var(--danger)" : "var(--fg-subtle)"} fillOpacity={v < 0 ? 0.85 : 0.45} />
                <text x={cx} y={height - 6} textAnchor="middle" className="fill-fg-subtle text-[11px]">
                  {d.label}
                </text>
              </g>
            );
          })}
        </svg>
      ) : (
        <div style={{ height }} />
      )}
      {hover !== null && data[hover] ? (
        <Tip x={pad.left + slot * hover + slot / 2} w={w}>
          <div className="mb-1 font-medium">{data[hover].long}</div>
          <Row label={vals[hover] < 0 ? "Loss" : "Profit"} value={money(data[hover].v)} danger={vals[hover] < 0} />
        </Tip>
      ) : null}
    </div>
  );
}

/** A ranked list with thin bars, largest first. */
export function RankBars({ rows, total }: { rows: { name: string; amount: unknown }[]; total?: number }) {
  const sum = total ?? rows.reduce((s, r) => s + (toNumber(r.amount) || 0), 0);
  const max = Math.max(...rows.map((r) => toNumber(r.amount) || 0), 1);
  return (
    <ul className="space-y-3">
      {rows.map((r, i) => {
        const v = toNumber(r.amount) || 0;
        return (
          <li key={r.name}>
            <div className="flex items-baseline justify-between gap-3 text-[13px]">
              <span className="truncate">{r.name}</span>
              <span className="shrink-0 font-mono text-[12px] tabular-nums text-fg-muted">
                {lakhs(v)} <span className="text-fg-subtle">· {sum ? Math.round((v / sum) * 100) : 0}%</span>
              </span>
            </div>
            <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-bg-muted">
              <div className={clsx("h-full rounded-full", i === 0 ? "bg-accent" : "bg-fg-subtle/40")} style={{ width: `${(v / max) * 100}%` }} />
            </div>
          </li>
        );
      })}
    </ul>
  );
}
