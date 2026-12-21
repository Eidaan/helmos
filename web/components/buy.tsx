"use client";

import clsx from "clsx";
import { CheckCircle2, CircleAlert, ShoppingCart } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useMemo } from "react";
import type { ApiError } from "@/lib/api";
import { humanize, money, toNumber } from "@/lib/format";
import { useSession } from "@/lib/session";
import type { BillMatchStatus, MatchExceptionKind, PayablesBucket, PurchaseBillStatus, PurchaseOrderStatus, SupplierRef } from "@/lib/types";
import { Badge, Button, EmptyState, ErrorState, Tabs, type Tone } from "./ui";

/* ------------------------------------------------------------------ permissions */

export const ORDERS_READ = "read:p2p.orders";
export const BILLS_READ = "read:p2p.bills";
export const SUPPLIERS_READ = "read:p2p.suppliers";
export const PAYMENTS_READ = "read:p2p.payments";
export const TDS_READ = "read:p2p.tds";

export const CAN_CREATE_SUPPLIER = "p2p.create_supplier";
export const CAN_SET_BANK = "p2p.set_supplier_bank";
export const CAN_CREATE_PO = "p2p.create_purchase_order";
export const CAN_SUBMIT_PO = "p2p.submit_purchase_order";
export const CAN_CLOSE_PO = "p2p.close_purchase_order";
export const CAN_CANCEL_PO = "p2p.cancel_purchase_order";
export const CAN_RECEIVE = "p2p.receive_goods";
export const CAN_CREATE_BILL = "p2p.create_bill";
export const CAN_SUBMIT_BILL = "p2p.submit_bill";
export const CAN_CANCEL_BILL = "p2p.cancel_bill";
export const CAN_RECORD_PAYMENT = "p2p.record_payment";
export const CAN_PAY_BILLS = "p2p.pay_bills";
export const CAN_DEPOSIT_TDS = "p2p.deposit_tds";
export const CAN_RETURN_GOODS = "p2p.return_goods";
export const CAN_RAISE_DEBIT_NOTE = "p2p.raise_debit_note";
export const CAN_APPLY_CREDIT = "p2p.apply_supplier_credit";

/* ------------------------------------------------------------------ sections */

type BuyTab = "/buy" | "/buy/orders" | "/buy/bills" | "/buy/debit-notes" | "/buy/suppliers" | "/buy/payments" | "/buy/tds";
const SECTIONS: { value: BuyTab; label: string; perm: string; group?: string }[] = [
  { value: "/buy", label: "Overview", perm: BILLS_READ },
  { value: "/buy/orders", label: "Orders", perm: ORDERS_READ },
  { value: "/buy/bills", label: "Bills", perm: BILLS_READ, group: "Bills" },
  { value: "/buy/debit-notes", label: "Debit notes", perm: BILLS_READ, group: "Bills" },
  { value: "/buy/payments", label: "Payments", perm: PAYMENTS_READ, group: "Payments" },
  { value: "/buy/tds", label: "TDS", perm: TDS_READ, group: "Payments" },
  { value: "/buy/suppliers", label: "Suppliers", perm: SUPPLIERS_READ },
];

export function useBuySections() {
  const { can } = useSession();
  return useMemo(() => SECTIONS.filter((s) => can(s.perm)), [can]);
}

/** The tabs under the Buy header; each is its own page. */
export function BuyTabs({ className }: { className?: string }) {
  const pathname = usePathname();
  const router = useRouter();
  const sections = useBuySections();
  if (sections.length < 2) return null;
  const value = ([...SECTIONS].reverse().find((s) => s.value !== "/buy" && pathname.startsWith(s.value))?.value ?? "/buy") as BuyTab;
  return <Tabs variant="line" className={className} value={value} onChange={(v) => router.push(v)} tabs={sections.map(({ value: v, label, group }) => ({ value: v, label, group }))} />;
}

/* ------------------------------------------------------------------ purchasing off */

/** Purchasing is not switched on for the company: the API answers 409 saying so. */
export function buyOff(e: ApiError | null | undefined): boolean {
  return !!e && (e.status === 400 || e.status === 409) && /purchasing is switched off/i.test(e.message);
}

export function BuyOff() {
  const { can } = useSession();
  const router = useRouter();
  return (
    <EmptyState
      icon={<ShoppingCart className="size-4" />}
      title="Purchasing is off for this company"
      hint="Turn it on to keep suppliers, raise purchase orders, match supplier bills to what was ordered and received, and track what you owe."
      action={
        can("read:settings.config") ? (
          <Button size="sm" onClick={() => router.push("/setup")}>
            Open Setup
          </Button>
        ) : (
          <span className="text-[13px] text-fg-subtle">Ask an admin to switch it on in Setup.</span>
        )
      }
    />
  );
}

/** An error from a purchasing read: the calm empty state when the module is off, the usual error otherwise. */
export function BuyError({ error, onRetry, compact }: { error: ApiError; onRetry?: () => void; compact?: boolean }) {
  return buyOff(error) ? <BuyOff /> : <ErrorState error={error} onRetry={onRetry} compact={compact} />;
}

/* ------------------------------------------------------------------ labels */

const PO_STATUS: Record<PurchaseOrderStatus, { label: string; tone: Tone }> = {
  draft: { label: "Draft", tone: "neutral" },
  open: { label: "Open", tone: "info" },
  partly_received: { label: "Partly received", tone: "warn" },
  received: { label: "Received", tone: "ok" },
  closed: { label: "Closed", tone: "neutral" },
  cancelled: { label: "Cancelled", tone: "danger" },
};

export function PoStatusBadge({ status }: { status: string }) {
  const s = PO_STATUS[status as PurchaseOrderStatus] ?? { label: humanize(status), tone: "neutral" as Tone };
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

const BILL_STATUS: Record<PurchaseBillStatus, { label: string; tone: Tone }> = {
  draft: { label: "Draft", tone: "neutral" },
  unpaid: { label: "Unpaid", tone: "info" },
  partly_paid: { label: "Partly paid", tone: "warn" },
  paid: { label: "Paid", tone: "ok" },
  cancelled: { label: "Cancelled", tone: "danger" },
};

export function BillStatusBadge({ status, overdueDays }: { status: string; overdueDays?: number }) {
  const s = BILL_STATUS[status as PurchaseBillStatus] ?? { label: humanize(status), tone: "neutral" as Tone };
  if (overdueDays && overdueDays > 0 && (status === "unpaid" || status === "partly_paid")) {
    return (
      <Badge tone="danger" title={`${s.label}, ${overdueDays} ${overdueDays === 1 ? "day" : "days"} past due`}>
        {overdueDays}d overdue
      </Badge>
    );
  }
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

const MATCH: Record<BillMatchStatus, { label: string; tone: Tone; title: string }> = {
  matched: { label: "Matched", tone: "ok", title: "Agrees with the order and what was received" },
  exceptions: { label: "Exceptions", tone: "warn", title: "Differs from the order or what was received" },
  no_order: { label: "No order", tone: "neutral", title: "Billed without a purchase order" },
};

export function MatchBadge({ match, exceptions }: { match: string | null | undefined; exceptions?: number }) {
  if (!match) return <span className="text-fg-subtle">—</span>;
  const m = MATCH[match as BillMatchStatus] ?? { label: humanize(match), tone: "neutral" as Tone, title: "" };
  return (
    <Badge tone={m.tone} title={m.title}>
      {match === "matched" ? <CheckCircle2 className="size-3" /> : match === "exceptions" ? <CircleAlert className="size-3" /> : null}
      {m.label}
      {match === "exceptions" && exceptions ? <span className="tabular-nums">{exceptions}</span> : null}
    </Badge>
  );
}

export const EXCEPTION_LABEL: Record<MatchExceptionKind, string> = {
  not_on_order: "Not on the order",
  no_receipt: "No goods receipt",
  qty: "Quantity",
  price: "Price",
  gst_rate: "GST rate",
  total: "Total",
};

export const exceptionLabel = (kind: string) => EXCEPTION_LABEL[kind as MatchExceptionKind] ?? humanize(kind);

export const BUCKET_LABEL: Record<PayablesBucket, string> = {
  not_due: "Not yet due",
  "1_30": "1 to 30 days",
  "31_60": "31 to 60 days",
  "61_90": "61 to 90 days",
  over_90: "Over 90 days",
};

export const PAYMENT_MODE_LABEL: Record<string, string> = {
  bank: "Bank transfer",
  neft: "NEFT",
  rtgs: "RTGS",
  imps: "IMPS",
  upi: "UPI",
  cheque: "Cheque",
  cash: "Cash",
};
export const modeLabel = (m: string) => PAYMENT_MODE_LABEL[m] ?? humanize(m);

export function MsmeBadge() {
  return (
    <Badge tone="neutral" title="A registered micro or small enterprise: bills must be paid within 45 days of acceptance">
      MSME
    </Badge>
  );
}

/* ------------------------------------------------------------------ links */

export const supplierHref = (id: string) => `/buy/suppliers/${encodeURIComponent(id)}`;
export const orderHref = (id: string) => `/buy/orders/${encodeURIComponent(id)}`;
export const billHref = (id: string) => `/buy/bills/${encodeURIComponent(id)}`;
export const debitNoteHref = (id: string) => `/buy/debit-notes/${encodeURIComponent(id)}`;
export const returnHref = (id: string) => `/buy/returns/${encodeURIComponent(id)}`;

export function SupplierLink({ supplier, className, showCode }: { supplier: SupplierRef | null | undefined; className?: string; showCode?: boolean }) {
  if (!supplier) return <span className="text-fg-subtle">—</span>;
  return (
    <Link href={supplierHref(supplier.id)} onClick={(e) => e.stopPropagation()} className={clsx("inline-flex min-w-0 items-baseline gap-2 hover:underline", className)}>
      {showCode ? <span className="font-mono text-[12px] text-fg-subtle">{supplier.code}</span> : null}
      <span className="truncate">{supplier.name}</span>
    </Link>
  );
}

/** "₹1,200.00" or a quiet dash for zero. */
export function MoneyOrDash({ value, className }: { value: unknown; className?: string }) {
  const n = toNumber(value);
  if (!Number.isFinite(n) || n === 0) return <span className={clsx("text-fg-subtle", className)}>—</span>;
  return <span className={className}>{money(n)}</span>;
}

/** Received share of an order as a quiet bar. */
export function ReceivedBar({ pct }: { pct: unknown }) {
  const v = Math.max(0, Math.min(100, toNumber(pct) || 0));
  return (
    <span className="inline-flex items-center gap-2">
      <span className="relative h-1.5 w-14 overflow-hidden rounded-full bg-bg-muted">
        <span className={clsx("absolute inset-y-0 left-0 rounded-full", v >= 100 ? "bg-ok" : "bg-fg-subtle")} style={{ width: `${v}%` }} />
      </span>
      <span className="text-[12px] text-fg-muted tabular-nums">{Math.round(v)}%</span>
    </span>
  );
}

export const OPEN_BILL = (status: string) => status === "unpaid" || status === "partly_paid";
