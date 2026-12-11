"use client";

import { ArrowRight, FileCheck2, Upload } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { EINVOICE_LABEL, GstTabs, periodLabel, RETURN_HINT, RETURN_LABEL, ReturnStatusBadge, returnTiming, TWOB_LABEL, TWOB_ORDER, twoBOpen, useGstSections } from "@/components/gst";
import { ImportGstr2bSheet, MarkFiledSheet } from "@/components/gst-actions";
import { Note } from "@/components/books-actions";
import { Button, Card, EmptyState, ErrorState, LoadingRows, PageHeader, Skeleton, Stat } from "@/components/ui";
import { getGstOverview } from "@/lib/api";
import { date, money, moneyShort, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import { EINVOICE_STATUSES, type GstOverview, type GstReturnRow } from "@/lib/types";

export default function GstOverviewPage() {
  const router = useRouter();
  const { can } = useSession();
  const sections = useGstSections();
  const allowed = can("read:gst.returns");
  const overview = useApi(allowed ? getGstOverview : null, [allowed]);
  const d = overview.data;

  // Without the returns permission the overview can't load: open the first tab this person may see.
  useEffect(() => {
    if (!allowed && sections.length) router.replace(sections[0].value);
  }, [allowed, sections, router]);

  if (!allowed) {
    return sections.length ? (
      <LoadingRows rows={8} />
    ) : (
      <div>
        <PageHeader title="GST" />
        <EmptyState title="You don't have access to GST" hint="Ask an admin for a role that can see GST returns, e-invoices or purchases." />
      </div>
    );
  }

  return (
    <div>
      <PageHeader title="GST" subtitle="What needs doing for GST now: returns, e-invoices, purchase credit and TDS.">
        <GstTabs className="mt-4 -mb-1" />
      </PageHeader>

      <div className="space-y-6 px-5 py-6 md:px-8">
        {overview.error && !d ? (
          <Card>
            <ErrorState error={overview.error} onRetry={overview.reload} />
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
          <Body d={d} reload={overview.reload} />
        )}
      </div>
    </div>
  );
}

function Body({ d, reload }: { d: GstOverview; reload: () => void }) {
  const router = useRouter();
  const { can } = useSession();
  const [filing, setFiling] = useState<GstReturnRow | null>(null);
  const [importing, setImporting] = useState(false);
  const canEinv = can("read:gst.einvoices");
  const canPurch = can("read:gst.purchases");
  const canFile = can("gst.mark_return_filed");
  const canImport = can("gst.import_gstr2b") && canPurch;

  const overdue = d.returns.filter((r) => r.status === "overdue");
  const next = [...d.returns].sort((a, b) => a.due_on.localeCompare(b.due_on))[0];
  const c = d.einvoice.counts;
  const toReport = (c.not_prepared ?? 0) + (c.ready ?? 0) + (c.invalid ?? 0);
  const atRisk = toNumber(d.gstr2b.at_risk_itc);

  return (
    <>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat
          label="Returns to file"
          value={d.returns.length}
          tone={overdue.length ? "danger" : undefined}
          hint={next ? `${RETURN_LABEL[next.kind]} for ${periodLabel(next.period)}, ${next.status === "overdue" ? "was due" : "due"} ${date(next.due_on)}` : "Everything is filed"}
        />
        <Stat
          label="E-invoices to report"
          value={d.einvoice.enabled ? toReport : "Off"}
          tone={d.einvoice.enabled && (c.invalid ?? 0) > 0 ? "danger" : undefined}
          hint={!d.einvoice.enabled ? "E-invoicing is turned off" : (c.invalid ?? 0) > 0 ? `${c.invalid} with problems to fix` : toReport ? "Posted B2B invoices without an IRN" : "Every B2B invoice is reported"}
        />
        <Stat
          label="Credit at risk"
          value={d.gstr2b.latest_period ? moneyShort(atRisk) : "—"}
          tone={atRisk > 0 ? "danger" : undefined}
          hint={
            d.gstr2b.latest_period
              ? d.gstr2b.at_risk_count
                ? `${d.gstr2b.at_risk_count} invoice${d.gstr2b.at_risk_count === 1 ? "" : "s"} missing from 2B for ${periodLabel(d.gstr2b.latest_period)}`
                : `Nothing missing from 2B for ${periodLabel(d.gstr2b.latest_period)}`
              : "No GSTR-2B imported yet"
          }
        />
        <Stat label="TDS this financial year" value={moneyShort(d.tds.fy_total)} hint="Deducted by customers from what they paid" />
      </div>

      <div className="grid gap-6 xl:grid-cols-[1.3fr_1fr]">
        <Card
          title="Returns to file"
          actions={
            <Link href="/gst/returns" className="inline-flex items-center gap-1 text-[13px] text-fg-muted hover:text-fg">
              All returns <ArrowRight className="size-3.5" />
            </Link>
          }
        >
          {!d.returns.length ? (
            <div className="px-4 py-10 text-center text-[13px] text-fg-muted">GSTR-1 and GSTR-3B for the last two months are filed.</div>
          ) : (
            <ul className="divide-y divide-line">
              {d.returns.map((r) => (
                <li key={`${r.kind}-${r.period}`} className="flex flex-wrap items-center gap-3 px-4 py-3 text-[13px]">
                  <div className="min-w-0 flex-1">
                    <div className="font-medium">
                      {RETURN_LABEL[r.kind]} for {periodLabel(r.period)}
                    </div>
                    <div className="text-[12px] text-fg-subtle">{RETURN_HINT[r.kind]}</div>
                  </div>
                  <div className="text-right">
                    <div className="tabular-nums">{date(r.due_on)}</div>
                    <div className={r.status === "overdue" ? "text-[12px] text-danger" : "text-[12px] text-fg-subtle"}>{returnTiming(r)}</div>
                  </div>
                  <ReturnStatusBadge row={r} />
                  {r.kind === "gstr1" ? (
                    <Button size="sm" variant="ghost" onClick={() => router.push(`/gst/gstr1?period=${r.period}`)}>
                      Review
                    </Button>
                  ) : null}
                  {canFile ? (
                    <Button size="sm" onClick={() => setFiling(r)}>
                      Mark filed
                    </Button>
                  ) : null}
                </li>
              ))}
            </ul>
          )}
        </Card>

        <div className="space-y-6">
          <Card
            title="E-invoices, last 45 days"
            actions={
              canEinv ? (
                <Link href="/gst/einvoices" className="inline-flex items-center gap-1 text-[13px] text-fg-muted hover:text-fg">
                  Open <ArrowRight className="size-3.5" />
                </Link>
              ) : null
            }
          >
            {!d.einvoice.enabled ? (
              <div className="p-4">
                <Note tone="neutral">E-invoicing is turned off for this company. Turn it on in the company settings once turnover crosses the e-invoicing limit.</Note>
              </div>
            ) : (
              <ul className="divide-y divide-line">
                {EINVOICE_STATUSES.map((s) => {
                  const n = c[s] ?? 0;
                  const row = (
                    <>
                      <span className={n ? "" : "text-fg-muted"}>{EINVOICE_LABEL[s].label}</span>
                      <span className={s === "invalid" && n ? "num text-danger" : n ? "num" : "num text-fg-subtle"}>{n}</span>
                    </>
                  );
                  return (
                    <li key={s}>
                      {canEinv && n ? (
                        <Link href={`/gst/einvoices?status=${s}`} className="flex items-center justify-between px-4 py-2.5 text-[13px] hover:bg-bg-hover">
                          {row}
                        </Link>
                      ) : (
                        <div className="flex items-center justify-between px-4 py-2.5 text-[13px]">{row}</div>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
            {d.einvoice.enabled && d.einvoice.mode === "sandbox" ? <div className="border-t border-line px-4 py-2.5 text-[12px] text-fg-subtle">Sandbox mode. IRNs are simulated.</div> : null}
          </Card>

          <Card
            title={d.gstr2b.latest_period ? `GSTR-2B for ${periodLabel(d.gstr2b.latest_period)}` : "GSTR-2B"}
            actions={
              canPurch && d.gstr2b.latest_period ? (
                <Link href={`/gst/gstr2b/${d.gstr2b.latest_period}`} className="inline-flex items-center gap-1 text-[13px] text-fg-muted hover:text-fg">
                  Open <ArrowRight className="size-3.5" />
                </Link>
              ) : null
            }
          >
            {!d.gstr2b.latest_period ? (
              <div className="flex flex-col items-center px-4 py-8 text-center">
                <FileCheck2 className="mb-2 size-4 text-fg-subtle" />
                <div className="text-[13px] text-fg-muted">Import the GSTR-2B statement from the portal to check purchase credit against the books.</div>
                {canImport ? (
                  <Button className="mt-3" size="sm" onClick={() => setImporting(true)}>
                    <Upload className="size-3.5" /> Import 2B file
                  </Button>
                ) : null}
              </div>
            ) : (
              <>
                <ul className="divide-y divide-line">
                  {TWOB_ORDER.filter((s) => d.gstr2b.counts[s]).map((s) => (
                    <li key={s} className="flex items-center justify-between px-4 py-2.5 text-[13px]">
                      <span>{TWOB_LABEL[s].label}</span>
                      <span className="num">{d.gstr2b.counts[s]}</span>
                    </li>
                  ))}
                  <li className="flex items-center justify-between px-4 py-2.5 text-[13px]">
                    <span>
                      In books, not in 2B
                      <span className="ml-1.5 text-[12px] text-fg-subtle">credit at risk</span>
                    </span>
                    <span className={atRisk > 0 ? "num text-danger" : "num text-fg-subtle"}>
                      {d.gstr2b.at_risk_count ? `${d.gstr2b.at_risk_count} · ${money(atRisk)}` : "0"}
                    </span>
                  </li>
                </ul>
                {twoBOpen(d.gstr2b.counts) ? (
                  <div className="border-t border-line px-4 py-2.5 text-[12px] text-fg-subtle">
                    {twoBOpen(d.gstr2b.counts)} line{twoBOpen(d.gstr2b.counts) === 1 ? "" : "s"} wait for a decision.
                  </div>
                ) : null}
              </>
            )}
          </Card>
        </div>
      </div>

      {filing ? (
        <MarkFiledSheet
          open={!!filing}
          onClose={() => setFiling(null)}
          kind={filing.kind}
          period={filing.period}
          lockKind
          onDone={reload}
        />
      ) : null}
      <ImportGstr2bSheet open={importing} onClose={() => setImporting(false)} onDone={reload} />
    </>
  );
}
