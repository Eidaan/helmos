"use client";

import clsx from "clsx";
import { CheckCircle2, Plus, ShoppingCart, Wallet } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  billHref,
  BillStatusBadge,
  BILLS_READ,
  BUCKET_LABEL,
  BuyError,
  BuyOff,
  buyOff,
  BuyTabs,
  CAN_CREATE_BILL,
  CAN_PAY_BILLS,
  MatchBadge,
  MsmeBadge,
  orderHref,
  OPEN_BILL,
  SupplierLink,
  useBuySections,
} from "@/components/buy";
import { NewBillSheet, PayBillsSheet } from "@/components/buy-actions";
import { Badge, Button, Card, EmptyState, LoadingRows, PageHeader, Section, Skeleton } from "@/components/ui";
import { getPayables } from "@/lib/api";
import { date, money, moneyShort, qty, toNumber } from "@/lib/format";
import { useApi, useHotkeys } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import { PAYABLES_BUCKETS, type Payables, type PayablesBucket } from "@/lib/types";

const BUCKET_TONE: Record<PayablesBucket, string> = {
  not_due: "bg-fg-subtle/35",
  "1_30": "bg-fg-subtle/70",
  "31_60": "bg-warn/70",
  "61_90": "bg-warn",
  over_90: "bg-danger",
};

const WITHIN_DAYS = 7;

export default function BuyPage() {
  const router = useRouter();
  const { can } = useSession();
  const sections = useBuySections();
  const allowed = can(BILLS_READ);
  const canPay = can(CAN_PAY_BILLS);
  const canBill = can(CAN_CREATE_BILL);
  const [paying, setPaying] = useState(false);
  const [billing, setBilling] = useState(false);

  // Without bill access the overview can't load: open the first section this person may see.
  useEffect(() => {
    if (!allowed && sections.length) router.replace(sections[0].value);
  }, [allowed, sections, router]);

  const payables = useApi(allowed ? () => getPayables(WITHIN_DAYS) : null, [allowed]);
  const p = payables.data;
  const off = buyOff(payables.error);
  const payable = (p?.due_soon ?? []).filter((b) => OPEN_BILL(b.status));

  useHotkeys({
    n: (e) => {
      if (!canBill || off || !allowed) return;
      e.preventDefault();
      setBilling(true);
    },
  });

  if (!allowed) {
    return sections.length ? (
      <LoadingRows rows={8} />
    ) : (
      <div>
        <PageHeader title="Buy" />
        <EmptyState title="You don't have access to purchasing" hint="Ask an admin for a role that can see supplier bills or orders." />
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title="Buy"
        subtitle="What you owe suppliers, what falls due, and what arrived without a bill."
        actions={
          off ? null : (
            <>
              {canBill ? (
                <Button onClick={() => setBilling(true)} kbd="N">
                  <Plus className="size-3.5" /> New bill
                </Button>
              ) : null}
              {canPay ? (
                <Button variant="primary" onClick={() => setPaying(true)} disabled={!payable.length} title={payable.length ? undefined : "Nothing falls due in the next 7 days"}>
                  <Wallet className="size-3.5" /> Pay due bills
                </Button>
              ) : null}
            </>
          )
        }
      >
        {off ? null : <BuyTabs className="mt-4 -mb-1" />}
      </PageHeader>

      {off ? (
        <BuyOff />
      ) : payables.error && !p ? (
        <Card className="mx-5 my-6 md:mx-8">
          <BuyError error={payables.error} onRetry={payables.reload} />
        </Card>
      ) : !p ? (
        <div className="space-y-4 px-5 py-6 md:px-8">
          <Skeleton className="h-[184px] rounded-xl" />
          <LoadingRows rows={6} />
        </div>
      ) : (
        <div className="px-5 pt-6 pb-10 md:px-8">
          <Aging p={p} />
          <DueSoon p={p} />
          <MsmeAtRisk p={p} />
          <ReceivedNotBilled p={p} />
        </div>
      )}

      {canPay ? <PayBillsSheet open={paying} onClose={() => setPaying(false)} bills={payable} onDone={payables.reload} /> : null}
      {canBill ? <NewBillSheet open={billing} onClose={() => setBilling(false)} /> : null}
    </div>
  );
}

/* ------------------------------------------------------------------ payables aging */

function Aging({ p }: { p: Payables }) {
  const total = toNumber(p.total);
  const overdue = total - toNumber(p.buckets.not_due);
  return (
    <Card>
      <div className="grid gap-6 px-5 py-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
        <div>
          <div className="text-[13px] text-fg-muted">Owed to suppliers</div>
          <div className="mt-2 font-mono text-[30px] leading-9 tabular-nums">{moneyShort(p.total)}</div>
          <div className="mt-1 text-[13px] text-fg-subtle">
            {total ? (
              overdue > 0 ? (
                <>
                  <span className="text-danger tabular-nums">{moneyShort(overdue)}</span> past due · as of {date(p.as_of)}
                </>
              ) : (
                `Nothing past due · as of ${date(p.as_of)}`
              )
            ) : (
              "Nothing owed"
            )}
          </div>
        </div>
        <div className="min-w-0 self-end">
          <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-bg-muted" role="img" aria-label="Payables by age">
            {total
              ? PAYABLES_BUCKETS.map((b) => {
                  const v = toNumber(p.buckets[b]);
                  return v > 0 ? <span key={b} className={clsx("h-full transition-[width] duration-500", BUCKET_TONE[b])} style={{ width: `${(v / total) * 100}%` }} title={`${BUCKET_LABEL[b]}: ${money(v)}`} /> : null;
                })
              : null}
          </div>
          <dl className="mt-3 grid grid-cols-2 gap-x-6 gap-y-2 sm:grid-cols-5">
            {PAYABLES_BUCKETS.map((b) => (
              <div key={b} className="min-w-0">
                <dt className="flex items-center gap-1.5 text-[12px] text-fg-subtle">
                  <span className={clsx("size-2 shrink-0 rounded-full", BUCKET_TONE[b])} aria-hidden />
                  <span className="truncate">{b === "not_due" ? BUCKET_LABEL[b] : `${BUCKET_LABEL[b]} late`}</span>
                </dt>
                <dd className={clsx("mt-0.5 font-mono text-[13px] tabular-nums", !toNumber(p.buckets[b]) && "text-fg-subtle")}>{toNumber(p.buckets[b]) ? moneyShort(p.buckets[b]) : "—"}</dd>
              </div>
            ))}
          </dl>
        </div>
      </div>
      {p.suppliers.length ? (
        <div className="overflow-x-auto border-t border-line">
          <table className="table">
            <thead>
              <tr>
                <th className="pl-5">Supplier</th>
                <th className="num">Bills</th>
                <th className="num">Past due</th>
                <th className="num pr-5">Outstanding</th>
              </tr>
            </thead>
            <tbody>
              {p.suppliers.slice(0, 8).map((r) => (
                <tr key={r.supplier.id}>
                  <td className="pl-5">
                    <span className="inline-flex items-center gap-2">
                      <SupplierLink supplier={r.supplier} />
                      {r.supplier.msme ? <MsmeBadge /> : null}
                    </span>
                  </td>
                  <td className="num text-fg-muted">{r.bills}</td>
                  <td className={clsx("num", toNumber(r.overdue) ? "text-danger" : "text-fg-subtle")}>{toNumber(r.overdue) ? money(r.overdue) : "—"}</td>
                  <td className="num pr-5">{money(r.outstanding)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {p.suppliers.length > 8 ? (
            <div className="border-t border-line px-5 py-2.5 text-[12px] text-fg-subtle">
              And {p.suppliers.length - 8} more. <Link href="/buy/suppliers" className="hover:text-fg hover:underline">See all suppliers</Link>
            </div>
          ) : null}
        </div>
      ) : null}
    </Card>
  );
}

/* ------------------------------------------------------------------ due soon */

function DueSoon({ p }: { p: Payables }) {
  const router = useRouter();
  return (
    <Section title={`Due in the next ${WITHIN_DAYS} days, or past due`} aside={<Link href="/buy/bills" className="text-[13px] text-fg-muted hover:text-fg hover:underline">All bills</Link>}>
      <Card>
        {!p.due_soon.length ? (
          <div className="flex items-center justify-center gap-2 px-4 py-6 text-[13px] text-fg-muted">
            <CheckCircle2 className="size-4 text-ok" /> Nothing falls due this week.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="table">
              <thead>
                <tr>
                  <th>Bill</th>
                  <th>Supplier</th>
                  <th>Due</th>
                  <th>Match</th>
                  <th>Status</th>
                  <th className="num">Outstanding</th>
                </tr>
              </thead>
              <tbody>
                {p.due_soon.map((b) => (
                  <tr key={b.id} className="row-link" onClick={() => router.push(billHref(b.id))}>
                    <td className="whitespace-nowrap">
                      <div className="font-medium">{b.number}</div>
                      <div className="font-mono text-[12px] text-fg-subtle">{b.supplier_invoice_no}</div>
                    </td>
                    <td className="max-w-[240px]">
                      <SupplierLink supplier={b.supplier} />
                    </td>
                    <td className={clsx("whitespace-nowrap", b.overdue_days > 0 ? "text-danger" : "text-fg-muted")}>{date(b.due_date)}</td>
                    <td>
                      <MatchBadge match={b.match} exceptions={b.exceptions} />
                    </td>
                    <td>
                      <BillStatusBadge status={b.status} overdueDays={b.overdue_days} />
                    </td>
                    <td className="num">{money(b.outstanding)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </Section>
  );
}

/* ------------------------------------------------------------------ MSME 45-day limit */

function MsmeAtRisk({ p }: { p: Payables }) {
  const router = useRouter();
  if (!p.msme_at_risk.length) return null;
  return (
    <Section title="MSME bills near the 45-day limit">
      <Card>
        <div className="border-b border-line px-4 py-2.5 text-[13px] text-fg-muted">
          Registered micro and small suppliers must be paid within 45 days of accepting the goods. Late payment carries compound interest and the expense is not deductible until paid.
        </div>
        <div className="overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th>Bill</th>
                <th>Supplier</th>
                <th>Pay by</th>
                <th className="num">Days left</th>
                <th className="num">Outstanding</th>
              </tr>
            </thead>
            <tbody>
              {p.msme_at_risk.map((b) => (
                <tr key={b.id} className="row-link" onClick={() => router.push(billHref(b.id))}>
                  <td className="font-medium whitespace-nowrap">{b.number}</td>
                  <td className="max-w-[240px]">
                    <SupplierLink supplier={b.supplier} />
                  </td>
                  <td className="whitespace-nowrap text-fg-muted">{date(b.due_date)}</td>
                  <td className="num">
                    {b.days_left < 0 ? (
                      <Badge tone="danger">{-b.days_left}d past</Badge>
                    ) : b.days_left === 0 ? (
                      <Badge tone="danger">Today</Badge>
                    ) : (
                      <span className={b.days_left <= 3 ? "text-warn" : undefined}>{b.days_left}</span>
                    )}
                  </td>
                  <td className="num">{money(b.outstanding)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </Section>
  );
}

/* ------------------------------------------------------------------ received, not billed */

function ReceivedNotBilled({ p }: { p: Payables }) {
  const router = useRouter();
  const total = p.received_not_billed.reduce((t, r) => t + toNumber(r.value), 0);
  return (
    <Section title="Received, not billed" aside={p.received_not_billed.length ? <span className="num text-[13px] text-fg-muted">{money(total)}</span> : null}>
      <Card>
        {!p.received_not_billed.length ? (
          <EmptyState icon={<ShoppingCart className="size-4" />} title="Every receipt is billed" hint="Goods received against an order wait here until the supplier's bill covers them." />
        ) : (
          <div className="overflow-x-auto">
            <table className="table">
              <thead>
                <tr>
                  <th>Order</th>
                  <th>What</th>
                  <th>Received</th>
                  <th className="num">Qty</th>
                  <th className="num">Value</th>
                </tr>
              </thead>
              <tbody>
                {p.received_not_billed.map((r) => (
                  <tr key={r.po_line_id} className="row-link" onClick={() => router.push(orderHref(r.po_id))}>
                    <td className="font-medium whitespace-nowrap">{r.po}</td>
                    <td className="max-w-[280px] truncate">{r.description}</td>
                    <td className="whitespace-nowrap text-fg-muted">
                      {date(r.received_on)}
                      {r.days >= 30 ? (
                        <Badge tone="warn" className="ml-2">
                          {r.days}d
                        </Badge>
                      ) : null}
                    </td>
                    <td className="num text-fg-muted">{qty(r.qty)}</td>
                    <td className="num">{money(r.value)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </Section>
  );
}
