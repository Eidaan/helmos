"use client";

import { FileCheck2, Upload } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { GstTabs, periodLabel, twoBOpen } from "@/components/gst";
import { ImportGstr2bSheet } from "@/components/gst-actions";
import { Button, Card, EmptyState, ErrorState, LoadingRows, PageHeader } from "@/components/ui";
import { listGstr2bPeriods } from "@/lib/api";
import { date, dateTime, money } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";

export default function Gstr2bListPage() {
  const router = useRouter();
  const { can } = useSession();
  const [importing, setImporting] = useState(false);
  const periods = useApi(listGstr2bPeriods, []);
  const canImport = can("gst.import_gstr2b");

  return (
    <div>
      <PageHeader
        title="GST"
        subtitle="GSTR-2B: what suppliers reported on the portal, matched against the purchase register."
        actions={
          <Button variant="primary" onClick={() => setImporting(true)} disabled={!canImport} title={canImport ? undefined : "Your role can't import GSTR-2B"}>
            <Upload className="size-3.5" /> Import 2B file
          </Button>
        }
      >
        <GstTabs className="mt-4 -mb-1" />
      </PageHeader>

      <div className="px-5 py-6 md:px-8">
        <Card>
          {periods.loading && !periods.data ? (
            <LoadingRows rows={6} />
          ) : periods.error ? (
            <ErrorState error={periods.error} onRetry={periods.reload} />
          ) : !periods.data?.length ? (
            <EmptyState
              icon={<FileCheck2 className="size-4" />}
              title="No GSTR-2B imported yet"
              hint="Download GSTR-2B as JSON from the GST portal each month and import it here. Helmos matches it against the purchase register and shows the credit at risk."
              action={
                canImport ? (
                  <Button variant="primary" onClick={() => setImporting(true)}>
                    <Upload className="size-3.5" /> Import 2B file
                  </Button>
                ) : undefined
              }
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th>Period</th>
                    <th>Generated on</th>
                    <th>Imported</th>
                    <th className="num">Invoices</th>
                    <th className="num">Matched</th>
                    <th className="num">To settle</th>
                    <th className="num">Credit available</th>
                    <th>File</th>
                  </tr>
                </thead>
                <tbody>
                  {periods.data.map((p) => {
                    const open = twoBOpen(p.counts);
                    const matched = (p.counts.matched ?? 0) + (p.counts.accepted ?? 0);
                    return (
                      <tr key={p.id} className="row-link" onClick={() => router.push(`/gst/gstr2b/${p.period}`)}>
                        <td className="font-medium whitespace-nowrap">{periodLabel(p.period)}</td>
                        <td className="whitespace-nowrap text-fg-muted">{date(p.generated_on)}</td>
                        <td className="whitespace-nowrap text-fg-muted">{dateTime(p.imported_at)}</td>
                        <td className="num">{p.lines}</td>
                        <td className="num text-fg-muted">{matched}</td>
                        <td className={open ? "num text-warn" : "num text-fg-subtle"}>{open || "—"}</td>
                        <td className="num">{money(p.itc_available)}</td>
                        <td className="max-w-[220px] truncate text-[12px] text-fg-subtle">{p.file_name || "—"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>

      <ImportGstr2bSheet open={importing} onClose={() => setImporting(false)} onDone={periods.reload} />
    </div>
  );
}
