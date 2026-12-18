"use client";

import clsx from "clsx";
import { FileText, Landmark, Plus, ShieldAlert, Wallet } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState, type ReactNode } from "react";
import { ActivityTimeline } from "@/components/activity";
import {
  billHref,
  BillStatusBadge,
  BuyError,
  BuyOff,
  buyOff,
  CAN_APPLY_CREDIT,
  CAN_CREATE_BILL,
  CAN_CREATE_PO,
  debitNoteHref,
  returnHref,
  CAN_RECORD_PAYMENT,
  CAN_SET_BANK,
  MatchBadge,
  MsmeBadge,
  OPEN_BILL,
  orderHref,
  PoStatusBadge,
  ReceivedBar,
} from "@/components/buy";
import { NewBillSheet, NewPurchaseOrderSheet, RecordSupplierPaymentSheet, SupplierBankSheet } from "@/components/buy-actions";
import { ApplySupplierCreditSheet, noteReason, RETURN_REASON } from "@/components/buy-notes";
import { RefundSheet, RefundsCard, type RefundSource } from "@/components/refund-actions";
import { Badge, Button, Card, KV, LoadingRows, PageHeader, Section, Stat } from "@/components/ui";
import { getSupplier } from "@/lib/api";
import { date, money, moneyShort, stateName, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { SupplierCredit, SupplierDetail } from "@/lib/types";

const BACK = { href: "/buy/suppliers", label: "Suppliers" };

export default function SupplierPage() {
  const { id } = useParams<{ id: string }>();
  const { can } = useSession();
  const supplier = useApi(() => getSupplier(id), [id]);
  const [sheet, setSheet] = useState<"bank" | "order" | "bill" | "pay" | null>(null);
  const [credit, setCredit] = useState<SupplierCredit | null>(null);
  const [refund, setRefund] = useState<RefundSource | null>(null);
  const s = supplier.data;

  if (supplier.loading && !s) return <LoadingRows rows={12} />;
  if (buyOff(supplier.error)) {
    return (
      <div>
        <PageHeader title="Supplier" back={BACK} />
        <BuyOff />
      </div>
    );
  }
  if (supplier.error || !s) {
    return (
      <div>
        <PageHeader title="Supplier" back={BACK} />
        {supplier.error ? <BuyError error={supplier.error} onRetry={supplier.reload} /> : null}
      </div>
    );
  }

  const openBills = s.bills.filter((b) => OPEN_BILL(b.status));
  const owed = openBills.reduce((t, b) => t + toNumber(b.outstanding), 0);
  const overdue = openBills.filter((b) => b.overdue_days > 0).reduce((t, b) => t + toNumber(b.outstanding), 0);
  const openOrders = s.orders.filter((o) => o.status === "open" || o.status === "partly_received" || o.status === "received");
  const canBank = can(CAN_SET_BANK);

  return (
    <div>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            {s.name}
            {s.msme ? <MsmeBadge /> : null}
            {s.is_active ? null : <Badge>Inactive</Badge>}
          </span>
        }
        subtitle={
          <>
            <span className="font-mono text-[13px]">{s.code}</span> · {s.gstin ? <span className="font-mono text-[13px]">{s.gstin}</span> : "Not registered for GST"}
          </>
        }
        actions={
          <>
            {can(CAN_RECORD_PAYMENT) ? (
              <Button onClick={() => setSheet("pay")}>
                <Wallet className="size-3.5" /> Record payment
              </Button>
            ) : null}
            {can(CAN_CREATE_BILL) ? (
              <Button onClick={() => setSheet("bill")}>
                <FileText className="size-3.5" /> New bill
              </Button>
            ) : null}
            {can(CAN_CREATE_PO) && s.is_active ? (
              <Button variant="primary" onClick={() => setSheet("order")}>
                <Plus className="size-3.5" /> New order
              </Button>
            ) : null}
          </>
        }
        back={BACK}
      />

      <div className="grid gap-6 px-5 py-6 md:px-8 xl:grid-cols-[1fr_320px]">
        <div className="min-w-0 space-y-6">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <Stat
              label="Owed"
              value={moneyShort(owed)}
              hint={toNumber(s.unapplied_credit) ? `${moneyShort(s.unapplied_credit)} in advances and notes to set off` : `${openBills.length} open ${openBills.length === 1 ? "bill" : "bills"}`}
            />
            <Stat label="Past due" value={overdue ? moneyShort(overdue) : "—"} tone={overdue ? "danger" : undefined} hint={`Terms ${s.payment_terms_days} days`} />
            <Stat label="Open orders" value={openOrders.length} hint={openOrders.length ? moneyShort(openOrders.reduce((t, o) => t + toNumber(o.grand_total), 0)) : "None waiting"} />
          </div>

          <BankCard supplier={s} canChange={canBank} onChange={() => setSheet("bank")} />

          <Card>
            <div className="p-4">
              <KV rows={facts(s)} />
            </div>
          </Card>

          {s.open_credits.length ? <CreditsCard supplier={s} canApply={can(CAN_APPLY_CREDIT)} onApply={setCredit} canRefund={can("p2p.record_supplier_refund")} onRefund={setRefund} /> : null}
          <BillsCard supplier={s} />
          <OrdersCard supplier={s} />
          {s.debit_notes.length || s.returns.length ? <NotesCard supplier={s} /> : null}
          <RefundsCard rows={s.refunds} party="supplier" />
        </div>

        <aside className="min-w-0">
          <Section title="Activity" className="mt-0">
            <ActivityTimeline events={[...(s.activity ?? [])].sort((a, b) => b.seq - a.seq)} />
          </Section>
        </aside>
      </div>

      {canBank ? <SupplierBankSheet open={sheet === "bank"} onClose={() => setSheet(null)} supplier={s} onDone={supplier.reload} /> : null}
      <NewPurchaseOrderSheet open={sheet === "order"} onClose={() => setSheet(null)} supplierId={s.id} />
      <NewBillSheet open={sheet === "bill"} onClose={() => setSheet(null)} supplierId={s.id} />
      <RecordSupplierPaymentSheet open={sheet === "pay"} onClose={() => setSheet(null)} supplierId={s.id} onDone={supplier.reload} />
      <ApplySupplierCreditSheet open={!!credit} onClose={() => setCredit(null)} supplier={s} credit={credit} onDone={supplier.reload} />
      <RefundSheet open={!!refund} onClose={() => setRefund(null)} party="supplier" partyId={s.id} partyName={s.name} source={refund} onDone={supplier.reload} />
    </div>
  );
}

function facts(s: SupplierDetail): [ReactNode, ReactNode][] {
  const rows: [ReactNode, ReactNode][] = [
    ["State", stateName(s.state_code)],
    ["PAN", s.pan ? <span key="p" className="font-mono text-[12px]">{s.pan}</span> : <span key="p" className="text-fg-subtle">Not on record</span>],
    ["Payment terms", `${s.payment_terms_days} days`],
    ["TDS section", s.tds_section ? <span key="t" className="font-mono text-[12px]">{s.tds_section}</span> : <span key="t" className="text-fg-subtle">Worked out bill by bill</span>],
  ];
  if (s.msme) rows.push(["Udyam number", s.udyam_no ? <span key="u" className="font-mono text-[12px]">{s.udyam_no}</span> : <span key="u" className="text-fg-subtle">Not on record</span>]);
  if (s.email) rows.push(["Email", s.email]);
  if (s.phone) rows.push(["Phone", s.phone]);
  if (s.address) rows.push(["Address", <span key="a" className="whitespace-pre-line">{s.address}</span>]);
  if (s.aliases.length) rows.push(["Also known as", s.aliases.join(", ")]);
  return rows;
}

function BankCard({ supplier: s, canChange, onChange }: { supplier: SupplierDetail; canChange: boolean; onChange: () => void }) {
  const history = [...s.bank_history].reverse();
  return (
    <Card
      title="Bank details"
      actions={
        canChange ? (
          <Button size="sm" onClick={onChange}>
            <Landmark className="size-3.5" /> {s.paid_to ? "Change" : "Add"}
          </Button>
        ) : null
      }
    >
      <div className="space-y-3 px-4 py-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          {s.paid_to ? <span className="font-mono text-[13px]">{s.paid_to}</span> : <span className="text-[13px] text-fg-subtle">No bank details on record. Payments can&apos;t be made until they are added.</span>}
          {s.bank_changed_on ? (
            <span className={clsx("text-[12px]", s.bank_changed_recently ? "text-warn" : "text-fg-subtle")}>
              Changed {date(s.bank_changed_on)}
              {s.bank_changed_days !== null ? ` · ${s.bank_changed_days === 0 ? "today" : `${s.bank_changed_days} ${s.bank_changed_days === 1 ? "day" : "days"} ago`}` : ""}
            </span>
          ) : null}
        </div>
        {s.bank_changed_recently ? (
          <div className="flex items-start gap-2 rounded-md border border-warn/30 bg-warn-soft px-3 py-2 text-[13px]">
            <ShieldAlert className="mt-0.5 size-3.5 shrink-0 text-warn" />
            <span>These details changed recently. Payments to this supplier need a finance head&apos;s second look until the cooling period ends.</span>
          </div>
        ) : null}
        <p className="text-[12px] text-fg-subtle">Account numbers are only shown by their last four digits. Any change always needs a finance head&apos;s approval.</p>
      </div>
      {history.length ? (
        <div className="border-t border-line px-4 py-3">
          <div className="mb-2 text-[12px] font-medium text-fg-muted">History</div>
          <ol className="space-y-1.5">
            {history.map((h, i) => (
              <li key={i} className="text-[12px] text-fg-muted">
                {h}
              </li>
            ))}
          </ol>
        </div>
      ) : null}
    </Card>
  );
}

function BillsCard({ supplier: s }: { supplier: SupplierDetail }) {
  const router = useRouter();
  return (
    <Card title={`Bills (${s.bills.length})`}>
      {!s.bills.length ? (
        <div className="px-4 py-6 text-center text-[13px] text-fg-muted">No bills booked yet.</div>
      ) : (
        <div className="overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th>Bill</th>
                <th>Due</th>
                <th>Match</th>
                <th>Status</th>
                <th className="num">Total</th>
                <th className="num">Outstanding</th>
              </tr>
            </thead>
            <tbody>
              {s.bills.map((b) => (
                <tr key={b.id} className="row-link" onClick={() => router.push(billHref(b.id))}>
                  <td className="whitespace-nowrap">
                    <div className="font-medium">{b.number}</div>
                    <div className="font-mono text-[12px] text-fg-subtle">{b.supplier_invoice_no}</div>
                  </td>
                  <td className={clsx("whitespace-nowrap", b.overdue_days > 0 ? "text-danger" : "text-fg-muted")}>{date(b.due_date)}</td>
                  <td>
                    <MatchBadge match={b.match} exceptions={b.exceptions} />
                  </td>
                  <td>
                    <BillStatusBadge status={b.status} overdueDays={b.overdue_days} />
                  </td>
                  <td className="num text-fg-muted">{money(b.grand_total)}</td>
                  <td className="num">{OPEN_BILL(b.status) ? money(b.outstanding) : <span className="text-fg-subtle">—</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function OrdersCard({ supplier: s }: { supplier: SupplierDetail }) {
  const router = useRouter();
  return (
    <Card title={`Purchase orders (${s.orders.length})`}>
      {!s.orders.length ? (
        <div className="px-4 py-6 text-center text-[13px] text-fg-muted">No orders placed yet.</div>
      ) : (
        <div className="overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th>Number</th>
                <th>Date</th>
                <th>Received</th>
                <th>Status</th>
                <th className="num">Total</th>
              </tr>
            </thead>
            <tbody>
              {s.orders.map((o) => (
                <tr key={o.id} className="row-link" onClick={() => router.push(orderHref(o.id))}>
                  <td className="font-medium whitespace-nowrap">{o.number}</td>
                  <td className="whitespace-nowrap text-fg-muted">{date(o.date)}</td>
                  <td className="whitespace-nowrap">{o.status === "draft" || o.status === "cancelled" ? <span className="text-fg-subtle">—</span> : <ReceivedBar pct={o.received_pct} />}</td>
                  <td>
                    <PoStatusBadge status={o.status} />
                  </td>
                  <td className="num">{money(o.grand_total)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function CreditsCard({
  supplier: s,
  canApply,
  onApply,
  canRefund,
  onRefund,
}: {
  supplier: SupplierDetail;
  canApply: boolean;
  onApply: (c: SupplierCredit) => void;
  canRefund: boolean;
  onRefund: (c: SupplierCredit) => void;
}) {
  return (
    <Card title="Advances and open debit notes" actions={<span className="num text-[13px] text-fg-muted">{money(s.unapplied_credit)} free</span>}>
      <ul className="divide-y divide-line text-[13px]">
        {s.open_credits.map((c) => (
          <li key={`${c.kind}-${c.id}`} className="flex flex-wrap items-center gap-3 px-4 py-2.5">
            <span className="text-fg-subtle">{c.kind === "payment" ? "Advance" : "Debit note"}</span>
            {c.kind === "debit_note" ? (
              <Link href={debitNoteHref(c.id)} className="font-medium hover:underline">
                {c.number}
              </Link>
            ) : (
              <span className="font-medium">{c.number}</span>
            )}
            <span className="text-fg-subtle">{date(c.date)}</span>
            <span className="num ml-auto">{money(c.amount)}</span>
            {canApply && s.open_bills.length ? (
              <Button size="sm" onClick={() => onApply(c)}>
                Set against bills
              </Button>
            ) : null}
            {canRefund ? (
              <Button size="sm" variant="ghost" onClick={() => onRefund(c)}>
                Refund received
              </Button>
            ) : null}
          </li>
        ))}
      </ul>
    </Card>
  );
}

function NotesCard({ supplier: s }: { supplier: SupplierDetail }) {
  return (
    <Card title="Returns and debit notes">
      <ul className="divide-y divide-line text-[13px]">
        {s.returns.map((r) => (
          <li key={r.id} className="flex flex-wrap items-baseline gap-3 px-4 py-2.5">
            <span className="text-fg-subtle">Return</span>
            <Link href={returnHref(r.id)} className="font-medium hover:underline">
              {r.number}
            </Link>
            <span className="text-fg-subtle">{date(r.date)}</span>
            <span className="text-fg-muted">{RETURN_REASON[r.reason as keyof typeof RETURN_REASON] ?? r.reason}</span>
            <span className="num ml-auto">{money(r.value)}</span>
          </li>
        ))}
        {s.debit_notes.map((n) => (
          <li key={n.id} className="flex flex-wrap items-baseline gap-3 px-4 py-2.5">
            <span className="text-fg-subtle">Debit note</span>
            <Link href={debitNoteHref(n.id)} className="font-medium hover:underline">
              {n.number}
            </Link>
            <span className="text-fg-subtle">{date(n.date)}</span>
            <span className="text-fg-muted">
              {noteReason(n.reason)}
              {n.bill ? ` on ${n.bill.number}` : ""}
            </span>
            <span className="num ml-auto">{money(n.amount)}</span>
          </li>
        ))}
      </ul>
    </Card>
  );
}
