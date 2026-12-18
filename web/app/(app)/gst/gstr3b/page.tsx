"use client";

import { Download } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState, type ReactNode } from "react";
import { Amt } from "@/components/books";
import { Note } from "@/components/books-actions";
import { GstTabs, lastPeriod, PeriodInput, periodLabel, saveBlob, sumMoney } from "@/components/gst";
import { MarkFiledSheet } from "@/components/gst-actions";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, ErrorState, LoadingRows, PageHeader, Skeleton, Stat } from "@/components/ui";
import { ApiError, downloadGstr3b, getGstr3b } from "@/lib/api";
import { date, money, moneyShort, stateName, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { Gstr3b, Gstr3bHeads, Gstr3bTax } from "@/lib/types";

export default function Gstr3bPage() {
  return (
    <Suspense fallback={<LoadingRows rows={10} />}>
      <Gstr3bView />
    </Suspense>
  );
}

function Gstr3bView() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const { can } = useSession();
  const toast = useToast();
  const p = params.get("period");
  const period = p && /^\d{4}-(0[1-9]|1[0-2])$/.test(p) ? p : lastPeriod();
  const [filing, setFiling] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const summary = useApi(() => getGstr3b(period), [period]);
  const d = summary.data;

  const setPeriod = (v: string) => router.replace(`${pathname}?period=${v}`, { scroll: false });

  const download = async () => {
    setDownloading(true);
    try {
      const { blob, filename } = await downloadGstr3b(period);
      saveBlob(blob, filename);
    } catch (err) {
      toast.error("Couldn't download the GSTR-3B file", err instanceof ApiError ? err.friendly : String(err));
    } finally {
      setDownloading(false);
    }
  };

  return (
    <div>
      <PageHeader
        title="GST"
        subtitle="GSTR-3B: the month's summary return and how its tax is paid, from the books."
        actions={
          <>
            <Button onClick={download} loading={downloading} disabled={!d}>
              <Download className="size-3.5" /> Download JSON
            </Button>
            {can("gst.mark_return_filed") ? (
              <Button variant="primary" onClick={() => setFiling(true)} disabled={!d || !!d.filed} title={d?.filed ? "Already marked as filed" : undefined}>
                Mark filed
              </Button>
            ) : null}
          </>
        }
      >
        <GstTabs className="mt-4 -mb-1" />
      </PageHeader>

      <div className="space-y-6 px-5 py-6 md:px-8">
        <div className="flex flex-wrap items-center gap-2 text-[13px] text-fg-muted">
          <span>Return period</span>
          <PeriodInput value={period} onChange={setPeriod} />
          {d ? (
            <span className="ml-1">
              {d.filed ? (
                <span className="inline-flex items-center gap-1.5">
                  <Badge tone="ok">Filed</Badge> on {date(d.filed.on)}
                  {d.filed.arn ? <span className="font-mono text-[12px]">ARN {d.filed.arn}</span> : null}
                </span>
              ) : (
                <>Due {date(d.due_on)}</>
              )}
            </span>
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
          <Body d={d} />
        )}
      </div>

      {d ? <MarkFiledSheet open={filing} onClose={() => setFiling(false)} kind="gstr3b" period={period} lockKind onDone={summary.reload} /> : null}
    </div>
  );
}

const tax = (h: Gstr3bHeads) => sumMoney(h.iamt, h.camt, h.samt, h.csamt);
const books = (t: Gstr3bTax) => sumMoney(t.igst, t.cgst, t.sgst);

function Body({ d }: { d: Gstr3b }) {
  const pay = d.payment;
  const empty = !d.documents && !toNumber(d.reverse_charge_inward.txval) && !toNumber(d.itc.other.txval) && !tax(d.itc.net);
  return (
    <>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Tax on sales" value={moneyShort(tax(d.outward))} hint={`${d.documents} document${d.documents === 1 ? "" : "s"} in ${periodLabel(d.period)}`} />
        <Stat label="Reverse charge" value={moneyShort(tax(d.reverse_charge_inward))} hint="Tax you pay for the supplier" />
        <Stat label="Net input credit" value={moneyShort(tax(d.itc.net))} hint="Table 4(C)" />
        <Stat
          label={pay.status === "paid" ? "Paid in cash" : "To pay in cash"}
          value={moneyShort(pay.cash)}
          tone={pay.status === "due" && toNumber(pay.cash) > 0 ? "danger" : undefined}
          hint={pay.status === "paid" ? "From the settlement entry" : "After using credit"}
        />
      </div>

      {empty ? <Note tone="neutral">Nothing was posted in {periodLabel(d.period)}. The return would be nil.</Note> : null}

      <Card title="3.1 Outward supplies and inward supplies on reverse charge">
        <HeadsTable
          rows={[
            ["(a) Outward taxable supplies", "Invoices and debit notes, less credit notes", d.outward],
            ["(c) Nil rated and exempted", "Lines at 0%", { txval: d.nil_rated, iamt: "0", camt: "0", samt: "0", csamt: "0" }],
            ["(d) Inward supplies liable to reverse charge", "Bills from suppliers under reverse charge", d.reverse_charge_inward],
          ]}
        />
      </Card>

      <Card title="3.2 Inter-state supplies to unregistered persons" actions={<span className="text-[12px] text-fg-subtle">Included in 3.1(a)</span>}>
        {d.unregistered_inter_state.length === 0 ? (
          <div className="px-4 py-6 text-[13px] text-fg-muted">No inter-state sales to unregistered buyers this month.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="table">
              <thead>
                <tr>
                  <th>Place of supply</th>
                  <th className="num">Taxable value</th>
                  <th className="num">IGST</th>
                </tr>
              </thead>
              <tbody>
                {d.unregistered_inter_state.map((u) => (
                  <tr key={u.pos}>
                    <td>{stateName(u.pos)}</td>
                    <td className="num">
                      <Amt value={u.txval} />
                    </td>
                    <td className="num">
                      <Amt value={u.iamt} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <Card title="4 Eligible input tax credit">
        <HeadsTable
          noValue
          rows={[
            ["A(3) Inward supplies on reverse charge", "Credit of the tax paid in 3.1(d)", d.itc.reverse_charge],
            ["A(5) All other credit", "From the purchase register", d.itc.other],
            ["B(1) Reversed", "Blocked by section 17(5)", d.itc.reversed],
          ]}
          total={["C Net credit available", d.itc.net]}
        />
      </Card>

      <Card
        title="6.1 Payment of tax"
        actions={
          pay.status === "paid" && pay.entry ? (
            <span className="text-[12px] text-fg-muted">
              Paid by{" "}
              <Link href={`/books/journals/${pay.entry.id}`} className="font-mono hover:underline">
                {pay.entry.number}
              </Link>{" "}
              on {date(pay.entry.date)}
            </span>
          ) : (
            <Badge tone="warn">Not paid yet</Badge>
          )
        }
      >
        <PaymentTable pay={pay} />
        <div className="border-t border-line px-4 py-2.5 text-[12px] text-fg-subtle">
          Credit is used in the order section 49 sets. Reverse-charge tax is paid in cash only, never from credit.
          {pay.credit_in_books && Math.abs(books(pay.credit_in_books) - tax(d.itc.net)) >= 1
            ? ` The ledger holds ${money(books(pay.credit_in_books))} of credit at month end against ${money(tax(d.itc.net))} in table 4, because some bills for this month are booked in a later one; the payment follows the ledger.`
            : null}
        </div>
      </Card>
    </>
  );
}

function HeadsTable({ rows, total, noValue }: { rows: [string, string, Gstr3bHeads][]; total?: [string, Gstr3bHeads]; noValue?: boolean }) {
  return (
    <div className="overflow-x-auto">
      <table className="table">
        <thead>
          <tr>
            <th>Nature</th>
            {noValue ? null : <th className="num">Taxable value</th>}
            <th className="num">IGST</th>
            <th className="num">CGST</th>
            <th className="num">SGST</th>
            <th className="num">Cess</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([label, hint, h]) => (
            <tr key={label}>
              <td>
                <div className="font-medium">{label}</div>
                <div className="text-[12px] text-fg-subtle">{hint}</div>
              </td>
              {noValue ? null : (
                <td className="num">
                  <Amt value={h.txval} />
                </td>
              )}
              <td className="num">
                <Amt value={h.iamt} />
              </td>
              <td className="num">
                <Amt value={h.camt} />
              </td>
              <td className="num">
                <Amt value={h.samt} />
              </td>
              <td className="num">
                <Amt value={h.csamt} />
              </td>
            </tr>
          ))}
        </tbody>
        {total ? (
          <tfoot>
            <tr>
              <Foot className="font-medium">{total[0]}</Foot>
              <Foot>{money(total[1].iamt)}</Foot>
              <Foot>{money(total[1].camt)}</Foot>
              <Foot>{money(total[1].samt)}</Foot>
              <Foot>{money(total[1].csamt)}</Foot>
            </tr>
          </tfoot>
        ) : null}
      </table>
    </div>
  );
}

function Foot({ children, className }: { children: ReactNode; className?: string }) {
  return <td className={`border-t border-line-strong px-3 py-2.5 ${className ?? "num"}`}>{children}</td>;
}

const HEADS: { key: keyof Gstr3bTax; label: string }[] = [
  { key: "igst", label: "Integrated tax" },
  { key: "cgst", label: "Central tax" },
  { key: "sgst", label: "State tax" },
];

function PaymentTable({ pay }: { pay: Gstr3b["payment"] }) {
  // The form's table 6.1: each tax head, the credit heads that paid it, then cash.
  const rows = HEADS.map((h) => {
    const row = pay.rows?.find((r) => r.head === h.key);
    const by = Object.fromEntries(HEADS.map((c) => [c.key, toNumber(row?.by[c.key] ?? 0)])) as Record<
      keyof Gstr3bTax,
      number
    >;
    return { ...h, payable: toNumber(row?.payable ?? pay.tax[h.key] ?? 0), by, cash: toNumber(row?.cash ?? 0) };
  });
  const rcm = toNumber(pay.reverse_charge_cash);
  const total = (f: (r: (typeof rows)[number]) => number) => rows.reduce((a, r) => a + f(r), 0);
  return (
    <div className="overflow-x-auto">
      <table className="table">
        <thead>
          <tr>
            <th rowSpan={2}>Description</th>
            <th rowSpan={2} className="num">
              Tax payable
            </th>
            <th colSpan={3} className="num">
              Paid through input credit
            </th>
            <th rowSpan={2} className="num">
              Paid in cash
            </th>
          </tr>
          <tr>
            {HEADS.map((c) => (
              <th key={c.key} className="num">
                {c.label.replace(" tax", "")}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key}>
              <td>{r.label}</td>
              <td className="num">
                <Amt value={r.payable} />
              </td>
              {HEADS.map((c) => (
                <td key={c.key} className="num">
                  {r.by[c.key] ? <Amt value={r.by[c.key]} /> : <span className="text-fg-subtle">—</span>}
                </td>
              ))}
              <td className="num">
                <Amt value={r.cash} />
              </td>
            </tr>
          ))}
          <tr>
            <td>
              Reverse charge
              <div className="text-[12px] text-fg-subtle">Cash only, section 49(4)</div>
            </td>
            <td className="num">
              <Amt value={rcm} />
            </td>
            {HEADS.map((c) => (
              <td key={c.key} className="num text-fg-subtle">
                —
              </td>
            ))}
            <td className="num">
              <Amt value={rcm} />
            </td>
          </tr>
        </tbody>
        <tfoot>
          <tr>
            <Foot className="font-medium">Total</Foot>
            <Foot>{money(total((r) => r.payable) + rcm)}</Foot>
            {HEADS.map((c) => (
              <Foot key={c.key}>{money(total((r) => r.by[c.key]))}</Foot>
            ))}
            <Foot className="num font-medium">{money(pay.cash)}</Foot>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}
