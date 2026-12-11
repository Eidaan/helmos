"use client";

import clsx from "clsx";
import { Bot, Boxes, CheckCircle2, CircleAlert } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import type { ApiError } from "@/lib/api";
import { humanize, money, qty, toNumber } from "@/lib/format";
import type { BatchState, StockEntryKind, StockEntryStatus, StockSource, StockStatus, ValuationCheck, Warehouse } from "@/lib/types";
import { Badge, Card, EmptyState, ErrorState, StatusBadge, Tabs, type Tone } from "./ui";

/* ------------------------------------------------------------------ sections */

type StockTab = "/stock" | "/stock/entries" | "/stock/batches";
const SECTIONS: { value: StockTab; label: string }[] = [
  { value: "/stock", label: "On hand" },
  { value: "/stock/entries", label: "Entries" },
  { value: "/stock/batches", label: "Batches" },
];

/** The tabs under the Stock header; each is its own page. */
export function StockTabs({ className }: { className?: string }) {
  const pathname = usePathname();
  const router = useRouter();
  const value: StockTab = pathname.startsWith("/stock/entries") ? "/stock/entries" : pathname.startsWith("/stock/batches") ? "/stock/batches" : "/stock";
  return <Tabs className={className} value={value} onChange={(v) => router.push(v)} tabs={SECTIONS} />;
}

/* ------------------------------------------------------------------ inventory off */

/** The company does not keep inventory: the API answers 400 or 409 saying so. */
export function inventoryOff(e: ApiError | null | undefined): boolean {
  return !!e && (e.status === 400 || e.status === 409) && /does not keep inventory/i.test(e.message);
}

export function InventoryOff() {
  return (
    <EmptyState
      icon={<Boxes className="size-4" />}
      title="This company does not keep inventory"
      hint="Stock on hand, batches and stock entries appear here once inventory is turned on in the company settings."
    />
  );
}

/** An error from an inventory read: the calm empty state when inventory is off, the usual error otherwise. */
export function StockError({ error, onRetry }: { error: ApiError; onRetry?: () => void }) {
  return inventoryOff(error) ? <InventoryOff /> : <ErrorState error={error} onRetry={onRetry} />;
}

/* ------------------------------------------------------------------ labels */

const STATUS: Record<StockStatus, { label: string; tone: Tone }> = {
  ok: { label: "In stock", tone: "neutral" },
  low: { label: "Low", tone: "warn" },
  out: { label: "Out of stock", tone: "danger" },
};

export function StockStatusBadge({ status }: { status: StockStatus }) {
  const s = STATUS[status] ?? { label: status, tone: "neutral" as Tone };
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

const BATCH: Record<BatchState, { label: string; tone: Tone }> = {
  ok: { label: "Good", tone: "neutral" },
  expiring: { label: "Expiring", tone: "warn" },
  expired: { label: "Expired", tone: "danger" },
};

export function BatchStateBadge({ state }: { state: BatchState }) {
  const s = BATCH[state] ?? { label: state, tone: "neutral" as Tone };
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

export const KIND_LABEL: Record<StockEntryKind, string> = { receipt: "Receipt", transfer: "Transfer", adjustment: "Adjustment" };

/** Receipt, Opening stock, Transfer, Adjustment. */
export function entryKindLabel(kind: string, purpose?: string | null): string {
  if (kind === "receipt" && purpose === "opening") return "Opening stock";
  return KIND_LABEL[kind as StockEntryKind] ?? humanize(kind);
}

export function EntryKindBadge({ kind, purpose }: { kind: string; purpose?: string | null }) {
  return <Badge tone={kind === "adjustment" ? "info" : "neutral"}>{entryKindLabel(kind, purpose)}</Badge>;
}

export function EntryStatusBadge({ status }: { status: StockEntryStatus | string }) {
  return <StatusBadge status={status} />;
}

export const VALUATION_LABEL: Record<string, string> = { moving_average: "Moving average", fifo: "FIFO" };

/* ------------------------------------------------------------------ figures */

/** A quantity with its unit, e.g. 1,250 pcs. */
export function Qty({ value, uom, className, signed }: { value: unknown; uom?: string; className?: string; signed?: boolean }) {
  const n = toNumber(value);
  return (
    <span className={clsx(signed && n < 0 && "text-danger", className)}>
      {qty(value)}
      {uom ? <span className="ml-1 font-sans text-[12px] text-fg-subtle">{uom}</span> : null}
    </span>
  );
}

/** A quantity in a ledger column: a dash for zero so the eye finds the movements. */
export function QtyCell({ value }: { value: number }) {
  if (!value) return <span className="text-fg-subtle">—</span>;
  return <span>{qty(value)}</span>;
}

/** Days of stock left at the recent rate of sale. */
export function cover(days: number | null): string {
  if (days === null || days === undefined) return "—";
  if (days === 0) return "Under a day";
  return `${days.toLocaleString("en-IN")} day${days === 1 ? "" : "s"}`;
}

/* ------------------------------------------------------------------ links */

/** Where the document behind a stock movement lives, when it has a page. */
export function stockSourceHref(source: StockSource): string | null {
  if (source.type === "stock_entry") return `/stock/entries/${source.id}`;
  if (source.type === "invoice") return `/sales/invoices/${source.id}`;
  return null;
}

export function stockSourceLabel(source: StockSource): string {
  if (source.kind === "opening") return "Opening stock";
  if (source.type === "stock_entry") return entryKindLabel(source.kind ?? "stock_entry");
  return humanize(source.kind ?? source.type);
}

export function itemHref(skuOrId: string): string {
  return `/stock/items/${encodeURIComponent(skuOrId)}`;
}

export function ItemLink({ sku, name, className }: { sku: string; name?: string; className?: string }) {
  return (
    <Link href={itemHref(sku)} onClick={(e) => e.stopPropagation()} className={clsx("group inline-flex min-w-0 items-baseline gap-2 hover:underline", className)}>
      <span className="font-mono text-[12px] text-fg-subtle">{sku}</span>
      {name ? <span className="truncate">{name}</span> : null}
    </Link>
  );
}

/** "Drafted by the Reorder planner agent", linked to the agent. */
export function AgentDraftedBy({ createdBy, verb = "Drafted" }: { createdBy: string; verb?: string }) {
  if (!createdBy.startsWith("agent:")) return null;
  const agent = createdBy.slice(6);
  return (
    <span className="inline-flex items-center gap-1">
      <Bot className="size-3.5 text-accent" />
      {verb} by the{" "}
      <Link href={`/agents/${agent}`} className="hover:underline">
        {humanize(agent)} agent
      </Link>
    </span>
  );
}

/* ------------------------------------------------------------------ inputs */

export function WarehouseSelect({
  warehouses,
  value,
  onChange,
  placeholder,
  className,
  invalid,
  label,
  activeOnly,
}: {
  warehouses: Warehouse[];
  value: string;
  onChange: (code: string) => void;
  placeholder?: string;
  className?: string;
  invalid?: boolean;
  label?: string;
  activeOnly?: boolean;
}) {
  const rows = activeOnly ? warehouses.filter((w) => w.is_active) : warehouses;
  return (
    <select className={clsx("input", className)} value={value} onChange={(e) => onChange(e.target.value)} aria-invalid={invalid} aria-label={label}>
      {placeholder !== undefined ? <option value="">{placeholder}</option> : null}
      {rows.map((w) => (
        <option key={w.code} value={w.code}>
          {w.code} {w.name}
          {w.is_active ? "" : " (closed)"}
        </option>
      ))}
    </select>
  );
}

/* ------------------------------------------------------------------ valuation check */

/** A quiet line when the stock ledger agrees with the inventory account, a warning when it doesn't. */
export function ValuationLine({ check }: { check: ValuationCheck | undefined }) {
  if (!check) return null;
  const account = check.account ?? "the inventory account";
  const accountLink = check.account ? (
    <Link href={`/books/accounts/${encodeURIComponent(check.account)}`} className="underline decoration-line-strong underline-offset-2 hover:decoration-accent">
      account {check.account}
    </Link>
  ) : (
    account
  );
  const d = toNumber(check.difference);
  if (Number.isFinite(d) && d === 0) {
    return (
      <div className="flex items-center gap-1.5 text-[13px] text-fg-muted">
        <CheckCircle2 className="size-3.5 text-ok" />
        <span>Stock ledger agrees with {accountLink}</span>
      </div>
    );
  }
  return (
    <Card className="border-warn/30 bg-warn-soft">
      <div className="flex items-start gap-2 px-4 py-3 text-[13px]">
        <CircleAlert className="mt-0.5 size-3.5 shrink-0 text-warn" />
        <div>
          <div className="font-medium">
            Stock ledger and {accountLink} differ by <span className="num">{money(Math.abs(d))}</span>
          </div>
          <div className="mt-0.5 text-fg-muted">
            The account shows <span className="num">{money(check.ledger)}</span> and the stock ledger values stock at <span className="num">{money(check.stock)}</span>. A manual journal to
            the account is the usual cause.
          </div>
        </div>
      </div>
    </Card>
  );
}
