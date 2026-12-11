"use client";

import { CheckCircle2, CircleAlert, Download } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useMemo, useState } from "react";
import { Amt, FigureRow } from "@/components/books";
import { GstTabs, lastPeriod, PeriodInput, periodLabel, saveBlob, sumMoney } from "@/components/gst";
import { MarkFiledSheet } from "@/components/gst-actions";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, ErrorState, LoadingRows, PageHeader, Skeleton, Stat } from "@/components/ui";
import { ApiError, downloadGstr1, getGstr1 } from "@/lib/api";
import { date, money, moneyShort, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import { GSTR1_SECTIONS, type Gstr1Section, type Gstr1Summary } from "@/lib/types";

const SECTION: Record<Gstr1Section, { label: string; hint: string }> = {
  b2b: { label: "B2B", hint: "Invoices to registered buyers, one by one" },
  b2cl: { label: "B2CL", hint: "Large inter-state invoices to unregistered buyers" },
  b2cs: { label: "B2CS", hint: "Other sales to unregistered buyers, by state and rate" },
};

export default function Gstr1Page() {
  return (
    <Suspense fallback={<LoadingRows rows={10} />}>
      <Gstr1 />
    </Suspense>
  );
}

function Gstr1() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const { can } = useSession();
  const toast = useToast();
  const p = params.get("period");
  const period = p && /^\d{4}-(0[1-9]|1[0-2])$/.test(p) ? p : lastPeriod();
  const [filing, setFiling] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const summary = useApi(() => getGstr1(period), [period]);
  const d = summary.data;
  const canFile = can("gst.mark_return_filed");

  const setPeriod = (v: string) => router.replace(`${pathname}?period=${v}`, { scroll: false });

  const download = async () => {
    setDownloading(true);
    try {
      const { blob, filename } = await downloadGstr1(period);
      saveBlob(blob, filename);
    } catch (err) {
      toast.error("Couldn't download the GSTR-1 file", err instanceof ApiError ? err.friendly : String(err));
    } finally {
      setDownloading(false);
    }
  };

  return (
    <div>
      <PageHeader
        title="GST"
        subtitle="GSTR-1: sales of the month in the portal's layout, checked against the books."
        actions={
          <>
            <Button onClick={download} loading={downloading} disabled={!d}>
              <Download className="size-3.5" /> Download JSON
            </Button>
            {canFile ? (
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
              <LoadingRows rows={5} />
            </Card>
          </>
        ) : (
          <Body d={d} />
        )}
      </div>

      {d ? <MarkFiledSheet open={filing} onClose={() => setFiling(false)} kind="gstr1" period={period} lockKind onDone={summary.reload} /> : null}
    </div>
  );
}

function Body({ d }: { d: Gstr1Summary }) {
  const { can } = useSession();
  const totals = useMemo(() => {
    const t = { count: 0, taxable: 0, igst: 0, cgst: 0, sgst: 0 };
    for (const k of GSTR1_SECTIONS) {
      const s = d.sections[k];
      t.count += s.count;
      t.taxable += toNumber(s.taxable);
      t.igst += toNumber(s.igst);
      t.cgst += toNumber(s.cgst);
      t.sgst += toNumber(s.sgst);
    }
    return t;
  }, [d]);
  const tax = totals.igst + totals.cgst + totals.sgst;
  const diff = toNumber(d.check.difference);
  const agrees = Number.isFinite(diff) && Math.abs(diff) < 0.005;

  return (
    <>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Invoices" value={totals.count} hint={`Posted in ${periodLabel(d.period)}`} />
        <Stat label="Taxable value" value={moneyShort(totals.taxable)} hint="Before tax" />
        <Stat label="Tax on sales" value={moneyShort(tax)} hint="IGST, CGST and SGST" />
        <Stat
          label="B2B without an IRN"
          value={d.einvoice_missing.length}
          tone={d.einvoice_missing.length ? "danger" : undefined}
          hint={d.einvoice_missing.length ? "Report these before filing" : "Every B2B invoice is reported"}
        />
      </div>

      <Card title="Sections" actions={<span className="text-[12px] text-fg-subtle">From posted invoices</span>}>
        {!totals.count ? (
          <div className="px-4 py-10 text-center text-[13px] text-fg-muted">No posted invoices in {periodLabel(d.period)}. The return would be nil.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="table">
              <thead>
                <tr>
                  <th>Section</th>
                  <th className="num">Invoices</th>
                  <th className="num">Taxable value</th>
                  <th className="num">IGST</th>
                  <th className="num">CGST</th>
                  <th className="num">SGST</th>
                  <th className="num">Total tax</th>
                </tr>
              </thead>
              <tbody>
                {GSTR1_SECTIONS.map((k) => {
                  const s = d.sections[k];
                  return (
                    <tr key={k}>
                      <td>
                        <span className="font-medium">{SECTION[k].label}</span>
                        <span className="ml-2 text-[12px] text-fg-subtle">{SECTION[k].hint}</span>
                      </td>
                      <td className="num">{s.count || <span className="text-fg-subtle">—</span>}</td>
                      <td className="num">
                        <Amt value={s.taxable} />
                      </td>
                      <td className="num">
                        <Amt value={s.igst} />
                      </td>
                      <td className="num">
                        <Amt value={s.cgst} />
                      </td>
                      <td className="num">
                        <Amt value={s.sgst} />
                      </td>
                      <td className="num">
                        <Amt value={sumMoney(s.igst, s.cgst, s.sgst)} />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
              <tfoot>
                <tr>
                  <td className="border-t border-line-strong px-3 py-2.5 font-medium">Total</td>
                  <td className="num border-t border-line-strong px-3 py-2.5">{totals.count}</td>
                  <td className="num border-t border-line-strong px-3 py-2.5 font-medium">{money(totals.taxable)}</td>
                  <td className="num border-t border-line-strong px-3 py-2.5">{money(totals.igst)}</td>
                  <td className="num border-t border-line-strong px-3 py-2.5">{money(totals.cgst)}</td>
                  <td className="num border-t border-line-strong px-3 py-2.5">{money(totals.sgst)}</td>
                  <td className="num border-t border-line-strong px-3 py-2.5 font-medium">{money(tax)}</td>
                </tr>
              </tfoot>
            </table>
          </div>
        )}
      </Card>

      <div className="grid gap-6 xl:grid-cols-3">
        <Card
          title="Check against the ledger"
          actions={
            agrees ? (
              <Badge tone="ok">
                <CheckCircle2 className="size-3" /> Agrees
              </Badge>
            ) : (
              <Badge tone="danger">
                <CircleAlert className="size-3" /> Does not agree
              </Badge>
            )
          }
        >
          <div className="space-y-2 px-4 py-3 text-[13px]">
            <FigureRow label="Tax in the return" value={money(d.check.return_tax)} />
            <FigureRow label="Output tax in the ledger" value={money(d.check.ledger_tax)} hint="posted from invoices" />
            <div className="border-t border-line pt-2">
              <FigureRow label="Difference" value={<span className={agrees ? "text-fg-muted" : "font-medium text-danger"}>{money(diff)}</span>} strong={!agrees} />
            </div>
            {!agrees ? <p className="pt-1 text-[12px] text-fg-muted">A manual journal to an output GST account, or an invoice posted to another month, is the usual cause.</p> : null}
          </div>
        </Card>

        <Card title="Documents issued">
          {d.documents ? (
            <div className="space-y-2 px-4 py-3 text-[13px]">
              <FigureRow label="Numbers" value={<span className="font-sans">{d.documents.from} to {d.documents.to}</span>} />
              <FigureRow label="Total" value={d.documents.totnum} />
              <FigureRow label="Cancelled" value={d.documents.cancel} muted />
              <div className="border-t border-line pt-2">
                <FigureRow label="Net issued" value={d.documents.net_issue} strong />
              </div>
            </div>
          ) : (
            <div className="px-4 py-6 text-[13px] text-fg-muted">No numbered invoices in this period.</div>
          )}
          <div className="border-t border-line px-4 py-2.5 text-[12px] text-fg-subtle">
            HSN summary: {d.hsn_rows.toLocaleString("en-IN")} row{d.hsn_rows === 1 ? "" : "s"} in the file
          </div>
        </Card>

        <Card title="B2B invoices without an IRN">
          {!d.einvoice_missing.length ? (
            <div className="flex items-center gap-1.5 px-4 py-3 text-[13px] text-fg-muted">
              <CheckCircle2 className="size-3.5 text-ok" /> None. Every B2B invoice has an IRN, or e-invoicing is off.
            </div>
          ) : (
            <>
              <ul className="scroll-thin max-h-56 divide-y divide-line overflow-y-auto">
                {d.einvoice_missing.map((n) => (
                  <li key={n} className="px-4 py-2 text-[13px] font-medium">
                    {n}
                  </li>
                ))}
              </ul>
              {can("read:gst.einvoices") ? (
                <div className="border-t border-line px-4 py-2.5 text-[12px]">
                  <Link href="/gst/einvoices" className="text-fg-muted hover:text-fg hover:underline">
                    Report them from E-invoices
                  </Link>
                </div>
              ) : null}
            </>
          )}
        </Card>
      </div>
    </>
  );
}
