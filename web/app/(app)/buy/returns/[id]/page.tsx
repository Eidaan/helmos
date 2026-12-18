"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import type { ReactNode } from "react";
import { ActivityTimeline } from "@/components/activity";
import { actorName } from "@/components/books";
import { billHref, BuyError, BuyOff, buyOff, debitNoteHref, orderHref, SupplierLink } from "@/components/buy";
import { RETURN_REASON } from "@/components/buy-notes";
import { DocFlowCard, DocJournalsCard } from "@/components/doc-flow";
import { Card, KV, LoadingRows, PageHeader, Section } from "@/components/ui";
import { getPurchaseReturn } from "@/lib/api";
import { date, money, qty, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { PurchaseReturnDetail, PurchaseReturnReason } from "@/lib/types";

const BACK = { href: "/buy/orders", label: "Purchase orders" };

export default function PurchaseReturnPage() {
  const { id } = useParams<{ id: string }>();
  const ret = useApi(() => getPurchaseReturn(id), [id]);
  const r = ret.data;

  if (ret.loading && !r) return <LoadingRows rows={10} />;
  if (buyOff(ret.error)) {
    return (
      <div>
        <PageHeader title="Return to supplier" back={BACK} />
        <BuyOff />
      </div>
    );
  }
  if (ret.error || !r) {
    return (
      <div>
        <PageHeader title="Return to supplier" back={BACK} />
        {ret.error ? <BuyError error={ret.error} onRetry={ret.reload} /> : null}
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title={r.number}
        subtitle={
          <>
            Goods back to {r.supplier?.name ?? "the supplier"} · {money(r.value)}
          </>
        }
        back={r.order ? { href: orderHref(r.order.id), label: r.order.number } : BACK}
      />

      <div className="grid gap-6 px-5 py-6 md:px-8 xl:grid-cols-[1fr_320px]">
        <div className="min-w-0 space-y-6">
          <Card>
            <div className="p-4">
              <KV rows={facts(r)} />
            </div>
          </Card>

          <Card title={`Lines (${r.lines.length})`}>
            <div className="overflow-x-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th>Item</th>
                    <th className="num">Returned</th>
                    <th className="num">Not yet billed</th>
                    <th className="num">Already billed</th>
                    <th className="num">At cost</th>
                  </tr>
                </thead>
                <tbody>
                  {r.lines.map((l) => (
                    <tr key={l.line_no}>
                      <td className="max-w-[280px]">
                        <div className="truncate">{l.description}</div>
                        {l.sku ? <div className="font-mono text-[12px] text-fg-subtle">{l.sku}</div> : null}
                      </td>
                      <td className="num">{qty(l.qty)}</td>
                      <td className="num text-fg-muted">{toNumber(l.unbilled_qty) ? qty(l.unbilled_qty) : "—"}</td>
                      <td className="num text-fg-muted">{toNumber(l.billed_qty) ? qty(l.billed_qty) : "—"}</td>
                      <td className="num">{money(l.cost)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="border-t border-line px-4 py-3 text-[12px] text-fg-muted">
              Goods not yet billed came off the received-not-billed balance. Goods already billed raised a debit note on their bill.
            </div>
          </Card>

          <DocFlowCard area="buy" kind="purchase_returns" id={r.id} />
          <DocJournalsCard area="buy" kind="purchase_returns" id={r.id} />
        </div>

        <aside className="min-w-0 space-y-6">
          {r.debit_notes.length ? (
            <Card title="Debit notes raised">
              <ul className="divide-y divide-line text-[13px]">
                {r.debit_notes.map((n) => (
                  <li key={n.id} className="flex flex-wrap items-baseline gap-3 px-4 py-2.5">
                    <Link href={debitNoteHref(n.id)} className="font-medium hover:underline">
                      {n.number}
                    </Link>
                    {n.bill ? (
                      <Link href={billHref(n.bill.id)} className="text-fg-muted hover:underline">
                        on {n.bill.number}
                      </Link>
                    ) : null}
                    <span className="num ml-auto">{money(n.amount)}</span>
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}
          <Section title="Activity" className="mt-0">
            <ActivityTimeline events={[...(r.activity ?? [])].sort((x, y) => y.seq - x.seq)} />
          </Section>
        </aside>
      </div>
    </div>
  );
}

function facts(r: PurchaseReturnDetail): [ReactNode, ReactNode][] {
  const rows: [ReactNode, ReactNode][] = [
    ["Supplier", <SupplierLink key="s" supplier={r.supplier} showCode />],
    ["Returned on", date(r.date)],
    ["Why", RETURN_REASON[r.reason as PurchaseReturnReason] ?? r.reason],
    [
      "Order",
      r.order ? (
        <Link key="o" href={orderHref(r.order.id)} className="hover:underline">
          {r.order.number}
        </Link>
      ) : (
        "—"
      ),
    ],
    ["Goods receipt", r.receipt?.number ?? "—"],
  ];
  if (r.transporter || r.vehicle_no) rows.push(["Sent with", [r.transporter, r.vehicle_no].filter(Boolean).join(", ")]);
  if (r.notes) rows.push(["Notes", <span key="n" className="whitespace-pre-line">{r.notes}</span>]);
  rows.push(["Recorded by", actorName(r.created_by)]);
  return rows;
}
