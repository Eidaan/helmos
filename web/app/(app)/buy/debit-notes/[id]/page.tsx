"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import type { ReactNode } from "react";
import { ActivityTimeline } from "@/components/activity";
import { actorName, FigureRow } from "@/components/books";
import { billHref, BuyError, BuyOff, buyOff, returnHref, SupplierLink } from "@/components/buy";
import { noteReason } from "@/components/buy-notes";
import { DocFlowCard, DocJournalsCard } from "@/components/doc-flow";
import { Badge, Card, KV, LoadingRows, PageHeader, Section, StatusBadge } from "@/components/ui";
import { getSupplierDebitNote } from "@/lib/api";
import { date, money, qty, rate, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { SupplierDebitNoteDetail } from "@/lib/types";

const BACK = { href: "/buy/debit-notes", label: "Debit notes" };

export default function SupplierDebitNotePage() {
  const { id } = useParams<{ id: string }>();
  const note = useApi(() => getSupplierDebitNote(id), [id]);
  const n = note.data;

  if (note.loading && !n) return <LoadingRows rows={10} />;
  if (buyOff(note.error)) {
    return (
      <div>
        <PageHeader title="Debit note" back={BACK} />
        <BuyOff />
      </div>
    );
  }
  if (note.error || !n) {
    return (
      <div>
        <PageHeader title="Debit note" back={BACK} />
        {note.error ? <BuyError error={note.error} onRetry={note.reload} /> : null}
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            {n.number}
            <StatusBadge status={n.status} />
          </span>
        }
        subtitle={
          <>
            {noteReason(n.reason)} · {n.supplier?.name ?? "Supplier"} · {money(n.amount)}
          </>
        }
        back={BACK}
      />

      <div className="grid gap-6 px-5 py-6 md:px-8 xl:grid-cols-[1fr_320px]">
        <div className="min-w-0 space-y-6">
          <Card>
            <div className="p-4">
              <KV rows={facts(n)} />
            </div>
          </Card>

          <Card title={`Lines (${n.lines.length})`}>
            <div className="overflow-x-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th>What</th>
                    <th className="num">Qty</th>
                    <th className="num">Rate</th>
                    <th className="num">GST</th>
                    <th className="num">Taxable</th>
                    <th className="num">Tax</th>
                  </tr>
                </thead>
                <tbody>
                  {n.lines.map((l) => (
                    <tr key={l.line_no}>
                      <td className="max-w-[300px]">
                        <div className="truncate">{l.description}</div>
                        <div className="text-[12px] text-fg-subtle">
                          {l.hsn ? <span className="font-mono">HSN {l.hsn}</span> : null}
                          {toNumber(l.cost) ? <span> · stock out at {money(l.cost)}</span> : null}
                        </div>
                      </td>
                      <td className="num">{qty(l.qty)}</td>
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

          <DocFlowCard area="buy" kind="supplier_debit_notes" id={n.id} />
          <DocJournalsCard area="buy" kind="supplier_debit_notes" id={n.id} />
        </div>

        <aside className="min-w-0 space-y-6">
          <Card title="Amounts">
            <div className="space-y-1 px-4 py-3 text-[13px]">
              <FigureRow label="Taxable" value={money(n.subtotal)} />
              {toNumber(n.igst) ? <FigureRow label="IGST" value={money(n.igst)} muted /> : null}
              {toNumber(n.cgst) ? <FigureRow label="CGST" value={money(n.cgst)} muted /> : null}
              {toNumber(n.sgst) ? <FigureRow label="SGST" value={money(n.sgst)} muted /> : null}
              <FigureRow label="Owed less by" value={money(n.amount)} strong />
              {toNumber(n.unapplied) ? <FigureRow label="Not yet set off" value={money(n.unapplied)} muted /> : null}
            </div>
            {n.reverse_charge ? <div className="border-t border-line px-4 py-3 text-[12px] text-fg-muted">The bill was under reverse charge, so the self-assessed GST comes off what is due to the government instead.</div> : null}
          </Card>
          {n.allocations.length ? (
            <Card title="Set against">
              <ul className="divide-y divide-line text-[13px]">
                {n.allocations.map((a, i) => (
                  <li key={i} className="flex items-baseline gap-3 px-4 py-2.5">
                    {a.bill ? (
                      <Link href={billHref(a.bill.id)} className="font-medium hover:underline">
                        {a.bill.number}
                      </Link>
                    ) : (
                      <span>Bill</span>
                    )}
                    <span className="text-fg-subtle">{date(a.date)}</span>
                    <span className="num ml-auto">{money(a.amount)}</span>
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}
          <Section title="Activity" className="mt-0">
            <ActivityTimeline events={[...(n.activity ?? [])].sort((x, y) => y.seq - x.seq)} />
          </Section>
        </aside>
      </div>
    </div>
  );
}

function facts(n: SupplierDebitNoteDetail): [ReactNode, ReactNode][] {
  const rows: [ReactNode, ReactNode][] = [
    ["Supplier", <SupplierLink key="s" supplier={n.supplier} showCode />],
    ["Dated", date(n.date)],
    [
      "Against bill",
      n.bill ? (
        <span key="b">
          <Link href={billHref(n.bill.id)} className="hover:underline">
            {n.bill.number}
          </Link>{" "}
          <span className="font-mono text-[12px] text-fg-subtle">{n.bill.invoice}</span>
        </span>
      ) : (
        "—"
      ),
    ],
    ["Why", noteReason(n.reason)],
  ];
  if (n.return) {
    rows.push([
      "Goods returned",
      <Link key="r" href={returnHref(n.return.id)} className="hover:underline">
        {n.return.number}
      </Link>,
    ]);
  }
  rows.push(["Supplier's note", n.supplier_note_no ? <span key="sn" className="font-mono text-[12px]">{n.supplier_note_no}</span> : <span key="sn" className="text-fg-subtle">Not given</span>]);
  rows.push(["Purchase register", n.in_purchase_register ? <Badge key="pr" tone="ok">Listed as a credit note</Badge> : <span key="pr" className="text-fg-subtle">Supplier has no GSTIN</span>]);
  if (n.notes) rows.push(["Notes", <span key="n" className="whitespace-pre-line">{n.notes}</span>]);
  rows.push(["Raised by", actorName(n.created_by)]);
  return rows;
}
