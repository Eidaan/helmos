"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { Amt, HEAD_LABEL } from "@/components/books";
import { PayGstSheet } from "@/components/books-actions";
import { Badge, Button, Card, ErrorState, LoadingRows, Skeleton, Stat } from "@/components/ui";
import { getGstSummary, listJournals } from "@/lib/api";
import { date, isoDay, money, monthEnd, monthLabel, rate, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import { GST_HEADS, type GstHead, type GstSummary } from "@/lib/types";

const sum = (r: Partial<Record<GstHead, string>> | undefined) => GST_HEADS.reduce((s, h) => s + (toNumber(r?.[h] ?? 0) || 0), 0);

export function GstTab({ month, setMonth, version, onChanged }: { month: string | null; setMonth: (m: string) => void; version: number; onChanged: () => void }) {
  const { can } = useSession();
  const [paying, setPaying] = useState(false);
  const summary = useApi(() => (month ? getGstSummary(`${month}-01`, monthEnd(`${month}-01`)) : getGstSummary()), [month, version]);
  const d = summary.data;
  const paidNumber = d?.paid?.number;
  const settlements = useApi(paidNumber ? () => listJournals({ source: "gst_settlement", limit: 1000 }) : null, [paidNumber, version]);
  const paidEntry = settlements.data?.find((j) => j.number === paidNumber);

  const owed = d ? sum(d.position_at_end.liability) : 0;
  const ended = d ? d.end < isoDay() : false;
  const canPay = can("gl.settle_gst");
  const payBlock = !d ? "Loading" : d.paid ? "Already paid" : !ended ? "A period can be paid only after it ends" : owed <= 0 ? "No GST is owed for this period" : null;

  return (
    <div className="space-y-6 px-5 py-6 md:px-8">
      <div className="flex flex-wrap items-center gap-2 text-[13px] text-fg-muted">
        <span>Return period</span>
        <div className="w-[168px]">
          <input
            className="input"
            type="month"
            aria-label="Return period"
            max={isoDay().slice(0, 7)}
            value={month ?? d?.start.slice(0, 7) ?? ""}
            onChange={(e) => e.target.value && setMonth(e.target.value)}
          />
        </div>
        {d ? (
          <span>
            {date(d.start)} to {date(d.end)}
          </span>
        ) : null}
        {canPay ? (
          <Button className="ml-auto" variant="primary" onClick={() => setPaying(true)} disabled={!!payBlock} title={payBlock ?? undefined}>
            Pay GST
          </Button>
        ) : null}
      </div>

      {summary.error ? (
        <Card>
          <ErrorState error={summary.error} onRetry={summary.reload} />
        </Card>
      ) : !d ? (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-[108px] rounded-xl" />
            ))}
          </div>
          <Card>
            <LoadingRows rows={6} />
          </Card>
        </>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Output tax" value={money(sum(d.output_tax))} hint={`On sales in ${monthLabel(d.start)}`} />
            <Stat label="Input credit" value={money(sum(d.input_credit))} hint="Claimed on purchases" />
            <Stat label="To pay from the bank" value={money(d.to_pay_from_bank)} tone={!d.paid && toNumber(d.to_pay_from_bank) > 0 ? "accent" : undefined} hint="After credit is set off" />
            <Stat
              label="Status"
              value={d.paid ? "Paid" : owed > 0 ? "Not paid" : "Nothing owed"}
              tone={d.paid ? "ok" : undefined}
              hint={
                d.paid ? (
                  <>
                    {paidEntry ? (
                      <Link href={`/books/journals/${paidEntry.id}`} className="hover:text-fg hover:underline">
                        {d.paid.number}
                      </Link>
                    ) : (
                      d.paid.number
                    )}{" "}
                    on {date(d.paid.date)}
                  </>
                ) : ended ? (
                  "Ready to pay"
                ) : (
                  "The period has not ended yet"
                )
              }
            />
          </div>
          <Supplies summary={d} />
          <div className="grid gap-6 xl:grid-cols-[1fr_1.4fr]">
            <TaxByHead summary={d} />
            <SetOff summary={d} />
          </div>
        </>
      )}

      {d ? <PayGstSheet open={paying} onClose={() => setPaying(false)} summary={d} onDone={onChanged} /> : null}
    </div>
  );
}

function Supplies({ summary }: { summary: GstSummary }) {
  const totals = useMemo(() => {
    const t = { invoices: 0, taxable: 0, cgst: 0, sgst: 0, igst: 0 };
    for (const s of summary.supplies) {
      t.invoices += s.invoices;
      t.taxable += toNumber(s.taxable);
      t.cgst += toNumber(s.cgst);
      t.sgst += toNumber(s.sgst);
      t.igst += toNumber(s.igst);
    }
    return t;
  }, [summary.supplies]);

  return (
    <Card title="Outward supplies by rate" actions={<span className="text-[12px] text-fg-subtle">From submitted invoices</span>}>
      {!summary.supplies.length ? (
        <div className="px-4 py-10 text-center text-[13px] text-fg-muted">No invoices in this period.</div>
      ) : (
        <div className="overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th>Rate</th>
                <th>Supply</th>
                <th className="num">Invoices</th>
                <th className="num">Taxable value</th>
                <th className="num">CGST</th>
                <th className="num">SGST</th>
                <th className="num">IGST</th>
                <th className="num">Total tax</th>
              </tr>
            </thead>
            <tbody>
              {summary.supplies.map((s) => (
                <tr key={`${s.rate}-${s.supply}`}>
                  <td className="font-mono text-[13px] tabular-nums">{rate(s.rate)}</td>
                  <td>{s.supply === "intra_state" ? "Intra-state" : "Inter-state"}</td>
                  <td className="num">{s.invoices}</td>
                  <td className="num">{money(s.taxable)}</td>
                  <td className="num">
                    <Amt value={s.cgst} />
                  </td>
                  <td className="num">
                    <Amt value={s.sgst} />
                  </td>
                  <td className="num">
                    <Amt value={s.igst} />
                  </td>
                  <td className="num">{money(toNumber(s.cgst) + toNumber(s.sgst) + toNumber(s.igst))}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <td colSpan={2} className="border-t border-line-strong px-3 py-2.5 font-medium">
                  Total
                </td>
                <td className="num border-t border-line-strong px-3 py-2.5">{totals.invoices}</td>
                <td className="num border-t border-line-strong px-3 py-2.5 font-medium">{money(totals.taxable)}</td>
                <td className="num border-t border-line-strong px-3 py-2.5">{money(totals.cgst)}</td>
                <td className="num border-t border-line-strong px-3 py-2.5">{money(totals.sgst)}</td>
                <td className="num border-t border-line-strong px-3 py-2.5">{money(totals.igst)}</td>
                <td className="num border-t border-line-strong px-3 py-2.5 font-medium">{money(totals.cgst + totals.sgst + totals.igst)}</td>
              </tr>
            </tfoot>
          </table>
        </div>
      )}
    </Card>
  );
}

function TaxByHead({ summary }: { summary: GstSummary }) {
  return (
    <Card title="Tax in the period">
      <div className="overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th>Head</th>
              <th className="num">Output tax</th>
              <th className="num">Input credit</th>
            </tr>
          </thead>
          <tbody>
            {GST_HEADS.map((h) => (
              <tr key={h}>
                <td>{HEAD_LABEL[h]}</td>
                <td className="num">
                  <Amt value={summary.output_tax[h]} />
                </td>
                <td className="num">
                  <Amt value={summary.input_credit[h]} />
                </td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <td className="border-t border-line-strong px-3 py-2.5 font-medium">Total</td>
              <td className="num border-t border-line-strong px-3 py-2.5 font-medium">{money(sum(summary.output_tax))}</td>
              <td className="num border-t border-line-strong px-3 py-2.5 font-medium">{money(sum(summary.input_credit))}</td>
            </tr>
          </tfoot>
        </table>
      </div>
    </Card>
  );
}

function SetOff({ summary }: { summary: GstSummary }) {
  const p = summary.position_at_end;
  const used = p.used.filter((u) => toNumber(u.amount) > 0);
  const paidByCredit = (h: GstHead) => used.filter((u) => u.against === h).reduce((s, u) => s + toNumber(u.amount), 0);

  return (
    <Card title="Set-off" actions={<span className="text-[12px] text-fg-subtle">Position on {date(summary.end)}</span>}>
      <div className="overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th>Head</th>
              <th className="num">Tax owed</th>
              <th className="num">Paid by credit</th>
              <th className="num">Paid from bank</th>
              <th className="num">Credit carried forward</th>
            </tr>
          </thead>
          <tbody>
            {GST_HEADS.map((h) => (
              <tr key={h}>
                <td>{HEAD_LABEL[h]}</td>
                <td className="num">
                  <Amt value={p.liability[h]} />
                </td>
                <td className="num">
                  <Amt value={paidByCredit(h)} />
                </td>
                <td className="num">
                  <Amt value={p.cash[h]} />
                </td>
                <td className="num text-fg-muted">
                  <Amt value={p.carry_forward[h]} />
                </td>
              </tr>
            ))}
            {toNumber(summary.reverse_charge) > 0 ? (
              <tr>
                <td>
                  Reverse charge
                  <div className="text-[12px] text-fg-subtle">Cash only, never from credit</div>
                </td>
                <td className="num">
                  <Amt value={summary.reverse_charge} />
                </td>
                <td className="num text-fg-subtle">—</td>
                <td className="num">
                  <Amt value={summary.reverse_charge} />
                </td>
                <td className="num text-fg-subtle">—</td>
              </tr>
            ) : null}
          </tbody>
          <tfoot>
            <tr>
              <td className="border-t border-line-strong px-3 py-2.5 font-medium">Total</td>
              <td className="num border-t border-line-strong px-3 py-2.5 font-medium">{money(sum(p.liability) + toNumber(summary.reverse_charge ?? 0))}</td>
              <td className="num border-t border-line-strong px-3 py-2.5">{money(used.reduce((s, u) => s + toNumber(u.amount), 0))}</td>
              <td className="num border-t border-line-strong px-3 py-2.5 font-medium">{money(summary.to_pay_from_bank)}</td>
              <td className="num border-t border-line-strong px-3 py-2.5 text-fg-muted">{money(sum(p.carry_forward))}</td>
            </tr>
          </tfoot>
        </table>
      </div>
      {used.length ? (
        <ul className="space-y-1 border-t border-line px-4 py-3 text-[13px]">
          {used.map((u, i) => (
            <li key={i} className="flex items-baseline justify-between gap-4">
              <span className="text-fg-muted">
                {HEAD_LABEL[u.credit]} credit used against {HEAD_LABEL[u.against]}
              </span>
              <span className="num">{money(u.amount)}</span>
            </li>
          ))}
        </ul>
      ) : null}
      {summary.paid ? (
        <div className="border-t border-line px-4 py-3 text-[13px] text-fg-muted">
          <Badge tone="ok">paid</Badge> <span className="ml-1">This period was settled on {date(summary.paid.date)}. The figures above are net of that payment.</span>
        </div>
      ) : null}
    </Card>
  );
}
