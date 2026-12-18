"use client";

import { Ban, Check, CheckCircle2, CircleAlert, FileMinus, Wallet } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState, type ReactNode } from "react";
import { ActivityTimeline } from "@/components/activity";
import { AccountLink, actorName, FigureRow, reportOutcome } from "@/components/books";
import { Note } from "@/components/books-actions";
import { BillStatusBadge, BuyError, BuyOff, buyOff, CAN_CANCEL_BILL, CAN_RAISE_DEBIT_NOTE, CAN_RECORD_PAYMENT, CAN_SUBMIT_BILL, debitNoteHref, exceptionLabel, MatchBadge, MsmeBadge, orderHref, SupplierLink } from "@/components/buy";
import { CancelBillSheet, RecordSupplierPaymentSheet } from "@/components/buy-actions";
import { noteReason, RaiseDebitNoteSheet } from "@/components/buy-notes";
import { DocFlowCard, DocJournalsCard } from "@/components/doc-flow";
import { AgentDraftedBy } from "@/components/stock";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, KV, LoadingRows, PageHeader, Section } from "@/components/ui";
import { ApiError, getPurchaseBill, submitPurchaseBill } from "@/lib/api";
import { date, money, qty, rate, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { MatchException, PurchaseBillDetail } from "@/lib/types";

const BACK = { href: "/buy/bills", label: "Bills" };

export default function PurchaseBillPage() {
  const { id } = useParams<{ id: string }>();
  const { can } = useSession();
  const toast = useToast();
  const bill = useApi(() => getPurchaseBill(id), [id]);
  const [busy, setBusy] = useState(false);
  const [sheet, setSheet] = useState<"cancel" | "pay" | "note" | null>(null);
  const b = bill.data;

  if (bill.loading && !b) return <LoadingRows rows={12} />;
  if (buyOff(bill.error)) {
    return (
      <div>
        <PageHeader title="Bill" back={BACK} />
        <BuyOff />
      </div>
    );
  }
  if (bill.error || !b) {
    return (
      <div>
        <PageHeader title="Bill" back={BACK} />
        {bill.error ? <BuyError error={bill.error} onRetry={bill.reload} /> : null}
      </div>
    );
  }

  const open = b.status === "unpaid" || b.status === "partly_paid";
  const canSubmit = b.status === "draft" && can(CAN_SUBMIT_BILL);
  const canPay = open && can(CAN_RECORD_PAYMENT);
  const canCancel = (b.status === "draft" || (b.status === "unpaid" && !b.tds_paid)) && !b.debit_notes.length && can(CAN_CANCEL_BILL);
  const booked = b.status === "unpaid" || b.status === "partly_paid" || b.status === "paid";
  const canNote = booked && b.lines.some((l) => toNumber(l.left_to_reduce) > 0) && can(CAN_RAISE_DEBIT_NOTE);
  const exceptions = b.match_detail.exceptions ?? [];

  const submit = async () => {
    setBusy(true);
    try {
      const out = await submitPurchaseBill(b.id);
      const r = out.result;
      reportOutcome(toast, out, {
        title: `${b.number} submitted`,
        body: r ? `Posted as ${r.journal_entry ?? "a journal entry"}. ${money(r.payable)} payable by ${date(r.due_date)}.` : undefined,
      });
      bill.reload();
    } catch (err) {
      toast.error(`Couldn't submit ${b.number}`, err instanceof ApiError ? err.friendly : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            {b.number}
            <BillStatusBadge status={b.status} overdueDays={b.overdue_days} />
          </span>
        }
        subtitle={
          b.created_by.startsWith("agent:") ? (
            <AgentDraftedBy createdBy={b.created_by} />
          ) : (
            <>
              {b.supplier?.name ?? "Supplier"}&apos;s invoice <span className="font-mono text-[13px]">{b.supplier_invoice_no}</span> of {date(b.supplier_invoice_date)}
            </>
          )
        }
        actions={
          <>
            {canCancel ? (
              <Button variant="danger" onClick={() => setSheet("cancel")}>
                <Ban className="size-3.5" /> Cancel
              </Button>
            ) : null}
            {canNote ? (
              <Button onClick={() => setSheet("note")}>
                <FileMinus className="size-3.5" /> Debit note
              </Button>
            ) : null}
            {canPay ? (
              <Button variant="primary" onClick={() => setSheet("pay")}>
                <Wallet className="size-3.5" /> Record payment
              </Button>
            ) : null}
            {canSubmit ? (
              <Button variant="primary" loading={busy} onClick={submit} title={exceptions.length ? "With exceptions, it goes to a finance head" : undefined}>
                <Check className="size-3.5" /> Submit
              </Button>
            ) : null}
          </>
        }
        back={BACK}
      />

      <div className="grid gap-6 px-5 py-6 md:px-8 xl:grid-cols-[1fr_320px]">
        <div className="min-w-0 space-y-6">
          {b.status === "draft" ? (
            <Note tone="neutral">
              This is a draft. Nothing has posted. Submit it to book it in the books{exceptions.length ? "; with exceptions it goes to a finance head first" : ""}.
            </Note>
          ) : null}

          <MatchCard bill={b} exceptions={exceptions} />

          <Card>
            <div className="p-4">
              <KV rows={facts(b)} />
            </div>
          </Card>

          <LinesCard bill={b} />
          {b.lines.some((l) => l.landed) ? <LandedCard bill={b} /> : null}
          {b.status !== "draft" ? <DocFlowCard area="buy" kind="purchase_bills" id={b.id} /> : null}
          <DocJournalsCard area="buy" kind="purchase_bills" id={b.id} />
        </div>

        <aside className="min-w-0 space-y-6">
          <AmountsCard bill={b} />
          {b.applied.length || b.debit_notes.length ? <SettledCard bill={b} /> : null}
          <Section title="Activity" className="mt-0">
            <ActivityTimeline events={[...(b.activity ?? [])].sort((x, y) => y.seq - x.seq)} />
          </Section>
        </aside>
      </div>

      <CancelBillSheet open={sheet === "cancel"} onClose={() => setSheet(null)} bill={b} onDone={bill.reload} />
      {canNote ? <RaiseDebitNoteSheet open={sheet === "note"} onClose={() => setSheet(null)} bill={b} onDone={bill.reload} /> : null}
      {canPay ? <RecordSupplierPaymentSheet open={sheet === "pay"} onClose={() => setSheet(null)} bill={b} onDone={bill.reload} /> : null}
    </div>
  );
}

/* ------------------------------------------------------------------ three-way match */

function ExceptionFigures({ e }: { e: MatchException }) {
  if (e.kind === "qty" && e.billed !== undefined && e.billable !== undefined) {
    return (
      <span className="num text-[12px] text-fg-muted">
        billed {qty(e.billed)} · can bill {qty(e.billable)}
      </span>
    );
  }
  if (e.kind === "price" && e.order_rate !== undefined && e.bill_rate !== undefined) {
    return (
      <span className="num text-[12px] text-fg-muted">
        {money(e.bill_rate)} against {money(e.order_rate)}
        {e.pct ? <span className="text-warn"> · +{e.pct}%</span> : null}
      </span>
    );
  }
  return null;
}

function MatchCard({ bill: b, exceptions }: { bill: PurchaseBillDetail; exceptions: MatchException[] }) {
  const status = b.match_detail.status ?? b.match;
  return (
    <Card
      title={
        <span className="flex items-center gap-2">
          Three-way match <MatchBadge match={status} exceptions={exceptions.length} />
        </span>
      }
      actions={b.match_detail.checked_on ? <span className="text-[12px] text-fg-subtle">Checked {date(b.match_detail.checked_on)}</span> : null}
    >
      {exceptions.length ? (
        <ul className="divide-y divide-line">
          {exceptions.map((e, i) => (
            <li key={i} className="flex items-start gap-3 px-4 py-3">
              <CircleAlert className="mt-0.5 size-4 shrink-0 text-warn" />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-baseline gap-x-2 text-[13px]">
                  <span className="font-medium">{exceptionLabel(e.kind)}</span>
                  <span className="text-fg-subtle">{e.line ? `Line ${e.line}` : "Whole bill"}</span>
                </div>
                <div className="mt-0.5 text-[13px] text-fg-muted first-letter:uppercase">{e.text}</div>
              </div>
              <ExceptionFigures e={e} />
            </li>
          ))}
        </ul>
      ) : status === "matched" ? (
        <div className="flex items-center gap-2 px-4 py-4 text-[13px] text-fg-muted">
          <CheckCircle2 className="size-4 text-ok" />
          Quantities, rates and GST agree with {b.order ? b.order.number : "the order"} and what was received.
        </div>
      ) : status === "no_order" ? (
        <div className="px-4 py-4 text-[13px] text-fg-muted">Booked without a purchase order, so there is nothing to match it against. Larger bills without an order go to a finance head.</div>
      ) : (
        <div className="px-4 py-4 text-[13px] text-fg-muted">Not checked yet.</div>
      )}
      {b.match_detail.stated_total ? (
        <div className="flex items-baseline justify-between gap-4 border-t border-line px-4 py-2.5 text-[13px]">
          <span className="text-fg-muted">Total on the supplier&apos;s invoice</span>
          <span className="num">{money(b.match_detail.stated_total)}</span>
        </div>
      ) : null}
    </Card>
  );
}

/* ------------------------------------------------------------------ facts */

function facts(b: PurchaseBillDetail): [ReactNode, ReactNode][] {
  const rows: [ReactNode, ReactNode][] = [
    [
      "Supplier",
      <span key="s" className="inline-flex items-center gap-2">
        <SupplierLink supplier={b.supplier} showCode />
        {b.supplier?.msme ? <MsmeBadge /> : null}
      </span>,
    ],
    ["Invoice", <span key="i"><span className="font-mono text-[12px]">{b.supplier_invoice_no}</span> of {date(b.supplier_invoice_date)}</span>],
    ["Booked on", date(b.date)],
    [
      "Due",
      <span key="d" className={b.overdue_days > 0 ? "text-danger" : undefined}>
        {date(b.due_date)}
        {b.overdue_days > 0 ? ` · ${b.overdue_days} ${b.overdue_days === 1 ? "day" : "days"} past` : ""}
      </span>,
    ],
  ];
  if (b.msme_deadline) rows.push(["MSME pay by", <span key="m">{date(b.msme_deadline)} <span className="text-fg-subtle">(45-day limit)</span></span>]);
  rows.push([
    "Order",
    b.order ? (
      <Link key="o" href={orderHref(b.order.id)} className="hover:underline">
        {b.order.number}
      </Link>
    ) : (
      <span key="o" className="text-fg-subtle">None</span>
    ),
  ]);
  rows.push(["GST", <span key="g">{b.reverse_charge ? "Reverse charge" : "Charged by the supplier"} · input credit {b.itc_eligible ? "claimable" : "not claimable"}</span>]);
  if (b.notes) rows.push(["Notes", <span key="n" className="whitespace-pre-line">{b.notes}</span>]);
  const agent = b.created_by.startsWith("agent:") ? b.created_by.slice(6) : null;
  rows.push([
    agent ? "Drafted by" : "Created by",
    agent ? (
      <Link key="by" href={`/agents/${agent}`} className="hover:underline">
        {actorName(b.created_by)}
      </Link>
    ) : (
      actorName(b.created_by)
    ),
  ]);
  return rows;
}

/* ------------------------------------------------------------------ lines */

function LinesCard({ bill: b }: { bill: PurchaseBillDetail }) {
  const flagged = new Set((b.match_detail.exceptions ?? []).map((e) => e.line).filter((l): l is number => l !== null));
  return (
    <Card title={`Lines (${b.lines.length})`}>
      <div className="overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th>What</th>
              <th>Booked to</th>
              <th className="num">Qty</th>
              <th className="num">Rate</th>
              <th className="num">GST</th>
              <th className="num">Taxable</th>
              <th className="num">Tax</th>
            </tr>
          </thead>
          <tbody>
            {b.lines.map((l) => (
              <tr key={l.line_no}>
                <td className="max-w-[280px]">
                  <div className="flex items-center gap-1.5">
                    {flagged.has(l.line_no) ? <CircleAlert className="size-3.5 shrink-0 text-warn" aria-label="Has an exception" /> : null}
                    <span className="truncate">{l.description}</span>
                  </div>
                  <div className="text-[12px] text-fg-subtle">
                    Line {l.line_no}
                    {l.hsn ? <span className="font-mono"> · HSN {l.hsn}</span> : null}
                  </div>
                </td>
                <td className="whitespace-nowrap">
                  {l.landed ? <span className="text-fg-muted">Cost of {l.landed.receipt}</span> : l.account ? (
                    <>
                      <AccountLink code={l.account} />
                      {l.cost_centre ? <span className="ml-2 font-mono text-[11px] text-fg-subtle">{l.cost_centre}</span> : null}
                    </>
                  ) : <span className="text-fg-muted">{l.on_order ? "Against the order" : "Stock"}</span>}
                </td>
                <td className="num">
                  {qty(l.qty)}
                  {toNumber(l.debited_value) ? <div className="text-[11px] text-fg-subtle">{money(l.debited_value)} debited</div> : null}
                </td>
                <td className="num text-fg-muted">{money(l.rate)}</td>
                <td className="num text-fg-muted">{rate(l.gst_rate)}</td>
                <td className="num">{money(l.taxable)}</td>
                <td className="num text-fg-muted">{money(l.tax)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

/* ------------------------------------------------------------------ amounts, TDS, what is payable */

function AmountsCard({ bill: b }: { bill: PurchaseBillDetail }) {
  const paid = toNumber(b.payable) - toNumber(b.outstanding);
  const settled = b.status !== "draft" && b.status !== "cancelled";
  return (
    <Card title="Amounts">
      <div className="space-y-1 px-4 py-3 text-[13px]">
        <FigureRow label="Taxable" value={money(b.subtotal)} />
        {toNumber(b.igst) ? <FigureRow label="IGST" value={money(b.igst)} muted /> : null}
        {toNumber(b.cgst) ? <FigureRow label="CGST" value={money(b.cgst)} muted /> : null}
        {toNumber(b.sgst) ? <FigureRow label="SGST" value={money(b.sgst)} muted /> : null}
        {toNumber(b.round_off) ? <FigureRow label="Round off" value={money(b.round_off)} muted /> : null}
        <FigureRow label="Bill total" value={money(b.grand_total)} strong />
      </div>
      <div className="space-y-1 border-t border-line px-4 py-3 text-[13px]">
        <FigureRow label="Less TDS" hint={b.tds ? `${b.tds.section} at ${rate(b.tds.rate)}` : undefined} value={toNumber(b.tds_amount) ? `−${money(b.tds_amount)}` : <span className="text-fg-subtle">—</span>} muted />
        <FigureRow label="Payable to supplier" value={money(b.payable)} strong />
        {settled && paid > 0 ? <FigureRow label="Paid" value={money(paid)} muted /> : null}
        {settled ? <FigureRow label="Outstanding" value={<span className={b.overdue_days > 0 && toNumber(b.outstanding) ? "text-danger" : undefined}>{money(b.outstanding)}</span>} strong /> : null}
      </div>
      {b.tds ? (
        <div className="border-t border-line px-4 py-3 text-[12px] text-fg-muted">
          <div className="flex items-center justify-between gap-2">
            <span>
              TDS on {money(b.tds.base)} under {b.tds.section}
            </span>
            {b.tds_paid ? <Badge tone="ok">Paid to government</Badge> : settled ? <Badge tone="neutral">Not yet deposited</Badge> : null}
          </div>
          {b.tds.note ? <div className="mt-1 text-fg-subtle first-letter:uppercase">{b.tds.note}</div> : null}
        </div>
      ) : null}
    </Card>
  );
}

/* ------------------------------------------------------------------ landed cost */

function LandedCard({ bill: b }: { bill: PurchaseBillDetail }) {
  return (
    <Card title="Added to the cost of goods">
      <div className="px-4 pt-3 text-[13px] text-fg-muted">The charge is spread over the receipt by value. What is still in stock carries it; what was already sold or sent back goes to cost of goods sold.</div>
      <div className="overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th>Receipt</th>
              <th>Item</th>
              <th className="num">Share</th>
              <th className="num">Into stock</th>
              <th className="num">To cost of sales</th>
            </tr>
          </thead>
          <tbody>
            {b.lines.flatMap((l) =>
              (l.landed?.lines ?? []).map((x, i) => (
                <tr key={`${l.id}-${i}`}>
                  <td className="text-fg-muted">{l.landed?.receipt}</td>
                  <td className="font-mono text-[12px]">{x.item}</td>
                  <td className="num">{money(x.share)}</td>
                  <td className="num">{money(x.on_hand)}</td>
                  <td className="num text-fg-muted">{toNumber(x.sold) ? money(x.sold) : "—"}</td>
                </tr>
              )),
            )}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

/* ------------------------------------------------------------------ what settled the bill */

function SettledCard({ bill: b }: { bill: PurchaseBillDetail }) {
  return (
    <Card title="Settled by">
      <ul className="divide-y divide-line text-[13px]">
        {b.applied.map((a) => (
          <li key={`${a.kind}-${a.id}-${a.date}`} className="flex items-baseline gap-3 px-4 py-2.5">
            <span className="text-fg-subtle">{a.kind === "payment" ? "Payment" : "Debit note"}</span>
            {a.kind === "debit_note" ? (
              <Link href={debitNoteHref(a.id)} className="font-medium hover:underline">
                {a.number}
              </Link>
            ) : (
              <span className="font-medium">{a.number}</span>
            )}
            <span className="text-fg-subtle">{date(a.date)}</span>
            <span className="num ml-auto">{money(a.amount)}</span>
          </li>
        ))}
        {b.debit_notes
          .filter((n) => toNumber(n.unapplied) > 0)
          .map((n) => (
            <li key={n.id} className="flex items-baseline gap-3 px-4 py-2.5">
              <Link href={debitNoteHref(n.id)} className="font-medium hover:underline">
                {n.number}
              </Link>
              <span className="text-fg-muted">{noteReason(n.reason)}</span>
              <span className="num ml-auto text-fg-muted">{money(n.unapplied)} free</span>
            </li>
          ))}
      </ul>
    </Card>
  );
}
