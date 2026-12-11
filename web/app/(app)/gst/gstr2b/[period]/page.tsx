"use client";

import { CheckCircle2, FileCheck2, Upload } from "lucide-react";
import { useParams } from "next/navigation";
import { useMemo, useState } from "react";
import { actorName } from "@/components/books";
import { DiffList, Gstin, periodLabel, TWOB_LABEL, TWOB_ORDER } from "@/components/gst";
import { ImportGstr2bSheet, Resolve2bSheet, type ResolveAction } from "@/components/gst-actions";
import { Badge, Button, Card, EmptyState, ErrorState, LoadingRows, PageHeader, Skeleton, Stat } from "@/components/ui";
import { getGstr2b } from "@/lib/api";
import { date, dateTime, money, moneyShort, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { Gstr2bLine, Gstr2bStatus, Gstr2bView } from "@/lib/types";

const BACK = { href: "/gst/gstr2b", label: "GSTR-2B" };

export default function Gstr2bPeriodPage() {
  const { period } = useParams<{ period: string }>();
  const { can } = useSession();
  const view = useApi(() => getGstr2b(period), [period]);
  const [importing, setImporting] = useState(false);
  const d = view.data;
  const canImport = can("gst.import_gstr2b");

  return (
    <div>
      <PageHeader
        title={`GSTR-2B for ${periodLabel(period)}`}
        subtitle={
          d?.imported
            ? `${d.generated_on ? `Generated on the portal on ${date(d.generated_on)}. ` : ""}Imported ${dateTime(d.imported_at ?? null)}.`
            : "Supplier invoices reported on the portal, matched against the purchase register."
        }
        back={BACK}
        actions={
          canImport ? (
            <Button onClick={() => setImporting(true)}>
              <Upload className="size-3.5" /> {d?.imported ? "Import again" : "Import 2B file"}
            </Button>
          ) : null
        }
      />

      <div className="space-y-6 px-5 py-6 md:px-8">
        {view.error ? (
          <Card>
            <ErrorState error={view.error} onRetry={view.reload} />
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
        ) : !d.imported ? (
          <Card>
            <EmptyState
              icon={<FileCheck2 className="size-4" />}
              title={`No GSTR-2B imported for ${periodLabel(period)}`}
              hint="Download it as JSON from the GST portal and import it to match it against the purchase register."
              action={
                canImport ? (
                  <Button variant="primary" onClick={() => setImporting(true)}>
                    <Upload className="size-3.5" /> Import 2B file
                  </Button>
                ) : undefined
              }
            />
          </Card>
        ) : (
          <Body d={d} reload={view.reload} />
        )}
      </div>

      <ImportGstr2bSheet open={importing} onClose={() => setImporting(false)} onDone={view.reload} />
    </div>
  );
}

function Body({ d, reload }: { d: Gstr2bView; reload: () => void }) {
  const { can } = useSession();
  const canResolve = can("gst.resolve_2b_line");
  const [resolving, setResolving] = useState<{ line: Gstr2bLine; action: ResolveAction } | null>(null);
  const groups = useMemo(() => {
    const by = new Map<Gstr2bStatus, Gstr2bLine[]>();
    for (const ln of d.lines) by.set(ln.status, [...(by.get(ln.status) ?? []), ln]);
    const known = TWOB_ORDER.map((s) => ({ status: s as string, rows: by.get(s) ?? [] }));
    const other = [...by.keys()].filter((s) => !TWOB_ORDER.includes(s)).map((s) => ({ status: s as string, rows: by.get(s) ?? [] }));
    return [...known, ...other].filter((g) => g.rows.length);
  }, [d.lines]);
  const itc = d.itc;
  const atRisk = toNumber(itc?.at_risk);

  return (
    <>
      {itc ? (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label="Credit in 2B" value={moneyShort(itc.gstr2b)} hint="Available on the portal, excluding reverse charge" />
          <Stat label="Credit in the books" value={moneyShort(itc.books)} hint="Eligible register invoices of the month" />
          <Stat label="Matched credit" value={moneyShort(itc.matched)} tone={toNumber(itc.matched) > 0 ? "ok" : undefined} hint="Safe to claim in GSTR-3B" />
          <Stat
            label="Credit at risk"
            value={moneyShort(atRisk)}
            tone={atRisk > 0 ? "danger" : undefined}
            hint={d.missing_in_2b.length ? `${d.missing_in_2b.length} register invoice${d.missing_in_2b.length === 1 ? "" : "s"} not in 2B` : "Every register invoice is in 2B"}
          />
        </div>
      ) : null}

      {groups.map((g) => {
        const info = TWOB_LABEL[g.status as Gstr2bStatus];
        const showDiff = g.rows.some((r) => Object.keys(r.diff ?? {}).length);
        const showBooks = g.rows.some((r) => r.books);
        const showNote = g.rows.some((r) => r.note || r.resolved_by || r.itc_reason);
        const actionable = canResolve && ["probable", "mismatch", "missing_in_books", "itc_not_available"].includes(g.status);
        return (
          <Card
            key={g.status}
            title={
              <span className="inline-flex items-center gap-2">
                {info?.label ?? g.status.replace(/_/g, " ")}
                <span className="font-mono text-[12px] font-normal text-fg-subtle tabular-nums">{g.rows.length}</span>
              </span>
            }
            actions={info ? <span className="hidden truncate text-[12px] text-fg-subtle sm:inline">{info.hint}</span> : null}
          >
            <div className="overflow-x-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th>Supplier</th>
                    <th>Invoice</th>
                    <th className="num">Taxable value</th>
                    <th className="num">Credit</th>
                    <th className="num">Total</th>
                    {showBooks ? <th>In books</th> : null}
                    {showDiff ? <th>Differences</th> : null}
                    {showNote ? <th>Note</th> : null}
                    {actionable ? <th /> : null}
                  </tr>
                </thead>
                <tbody>
                  {g.rows.map((ln) => (
                    <tr key={ln.id}>
                      <td className="max-w-[260px] align-top">
                        <div className="truncate">{ln.supplier_name || "—"}</div>
                        <Gstin value={ln.supplier_gstin} className="text-fg-subtle" />
                      </td>
                      <td className="align-top whitespace-nowrap">
                        <div className="font-medium">{ln.number}</div>
                        <div className="text-[12px] text-fg-subtle">{date(ln.date)}</div>
                        {ln.reverse_charge ? (
                          <Badge tone="info" className="mt-1">
                            Reverse charge
                          </Badge>
                        ) : null}
                      </td>
                      <td className="num align-top">{money(ln.taxable)}</td>
                      <td className="num align-top">{money(ln.itc)}</td>
                      <td className="num align-top">{money(ln.total)}</td>
                      {showBooks ? (
                        <td className="align-top whitespace-nowrap">
                          {ln.books ? (
                            <>
                              <div>{ln.books.number}</div>
                              <div className="text-[12px] text-fg-subtle">
                                {date(ln.books.date)} · <span className="font-mono tabular-nums">{money(ln.books.total)}</span>
                              </div>
                            </>
                          ) : (
                            <span className="text-fg-subtle">—</span>
                          )}
                        </td>
                      ) : null}
                      {showDiff ? (
                        <td className="align-top">
                          <DiffList diff={ln.diff} />
                        </td>
                      ) : null}
                      {showNote ? (
                        <td className="max-w-[260px] align-top text-[12px] whitespace-normal text-fg-muted">
                          {ln.itc_reason ? <div>Portal: {ln.itc_reason}</div> : null}
                          {ln.note ? <div className="text-fg">{ln.note}</div> : null}
                          {ln.resolved_by ? <div className="text-fg-subtle">{actorName(ln.resolved_by)}</div> : null}
                        </td>
                      ) : null}
                      {actionable ? (
                        <td className="text-right align-top whitespace-nowrap">
                          <LineActions line={ln} onPick={(action) => setResolving({ line: ln, action })} />
                        </td>
                      ) : null}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        );
      })}

      <Card
        title={
          <span className="inline-flex items-center gap-2">
            In the books, not in 2B
            <span className="font-mono text-[12px] font-normal text-fg-subtle tabular-nums">{d.missing_in_2b.length}</span>
          </span>
        }
        actions={<span className="hidden truncate text-[12px] text-fg-subtle sm:inline">Suppliers have not reported these yet. The credit is at risk until they do.</span>}
      >
        {!d.missing_in_2b.length ? (
          <div className="flex items-center gap-1.5 px-4 py-3 text-[13px] text-fg-muted">
            <CheckCircle2 className="size-3.5 text-ok" /> Every eligible register invoice of {periodLabel(d.period)} is in this 2B.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="table">
              <thead>
                <tr>
                  <th>Supplier</th>
                  <th>Invoice</th>
                  <th>Date</th>
                  <th className="num">Taxable value</th>
                  <th className="num">Credit at risk</th>
                  <th className="num">Total</th>
                </tr>
              </thead>
              <tbody>
                {d.missing_in_2b.map((r) => (
                  <tr key={r.id}>
                    <td className="max-w-[300px]">
                      <div className="truncate">{r.supplier_name}</div>
                      <Gstin value={r.supplier_gstin} className="text-fg-subtle" />
                    </td>
                    <td className="font-medium whitespace-nowrap">{r.number}</td>
                    <td className="whitespace-nowrap text-fg-muted">{date(r.date)}</td>
                    <td className="num">{money(r.taxable)}</td>
                    <td className="num text-danger">{money(r.itc)}</td>
                    <td className="num">{money(r.total)}</td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr>
                  <td colSpan={4} className="border-t border-line-strong px-3 py-2.5 font-medium">
                    Total at risk
                  </td>
                  <td className="num border-t border-line-strong px-3 py-2.5 font-medium text-danger">{money(atRisk)}</td>
                  <td className="border-t border-line-strong" />
                </tr>
              </tfoot>
            </table>
          </div>
        )}
      </Card>

      <Resolve2bSheet open={!!resolving} onClose={() => setResolving(null)} line={resolving?.line ?? null} action={resolving?.action ?? "link"} onDone={reload} />
    </>
  );
}

function LineActions({ line, onPick }: { line: Gstr2bLine; onPick: (a: ResolveAction) => void }) {
  return (
    <span className="inline-flex items-center gap-1">
      {line.status === "probable" ? (
        <Button size="sm" variant="primary" onClick={() => onPick("link")}>
          Link
        </Button>
      ) : null}
      {line.status === "missing_in_books" ? (
        <Button size="sm" onClick={() => onPick("link")}>
          Link
        </Button>
      ) : null}
      {line.status === "mismatch" ? (
        <Button size="sm" onClick={() => onPick("accept_difference")}>
          Accept difference
        </Button>
      ) : null}
      <Button size="sm" variant="ghost" onClick={() => onPick("ignore")}>
        Set aside
      </Button>
    </span>
  );
}
