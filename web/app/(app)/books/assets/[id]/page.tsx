"use client";

import { Archive, CheckCircle2 } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { ActivityTimeline } from "@/components/activity";
import { CapitaliseSheet, DisposeAssetSheet, methodText } from "@/components/assets";
import { actorName, sourceLabel } from "@/components/books";
import { Note } from "@/components/books-actions";
import { Button, Card, ErrorState, KV, LoadingRows, PageHeader, Section, Stat } from "@/components/ui";
import { getAsset } from "@/lib/api";
import { date, money, monthLabel, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import { AssetStatusBadge } from "../../_components/assets";

const KIND = { sale: "Sold", scrap: "Scrapped", lost: "Lost or stolen" } as const;

export default function AssetPage() {
  const { id } = useParams<{ id: string }>();
  const { can } = useSession();
  const asset = useApi(() => getAsset(id), [id]);
  const [capitalising, setCapitalising] = useState(false);
  const [disposing, setDisposing] = useState(false);
  const a = asset.data;

  if (asset.loading && !a) return <LoadingRows rows={12} />;
  if (asset.error || !a) return <ErrorState error={asset.error} onRetry={asset.reload} />;

  const depreciable = toNumber(a.cost) - toNumber(a.residual);
  const done = depreciable > 0 ? Math.min(1, toNumber(a.accumulated) / depreciable) : 0;

  return (
    <div>
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            {a.name}
            <AssetStatusBadge status={a.status} />
          </span>
        }
        subtitle={`${a.number} · ${a.class_label} · ${methodText(a)}`}
        actions={
          <>
            {a.status === "draft" ? (
              <Button variant="primary" onClick={() => setCapitalising(true)} disabled={!can("gl.capitalise_asset")} title={can("gl.capitalise_asset") ? undefined : "Your role can't capitalise assets"}>
                <CheckCircle2 className="size-3.5" /> Capitalise
              </Button>
            ) : null}
            {a.status === "active" ? (
              <Button variant="danger" onClick={() => setDisposing(true)} disabled={!can("gl.dispose_asset")} title={can("gl.dispose_asset") ? undefined : "Your role can't dispose of assets"}>
                <Archive className="size-3.5" /> Sell or scrap
              </Button>
            ) : null}
          </>
        }
        back={{ href: "/books?tab=assets", label: "Fixed assets" }}
      />

      <div className="grid gap-6 px-5 py-6 md:px-8 xl:grid-cols-[1fr_320px]">
        <div className="min-w-0 space-y-6">
          <div className="grid gap-3 sm:grid-cols-3">
            <Stat label="Cost" value={money(a.cost)} hint={`Residual ${money(a.residual)}`} />
            <Stat label="Depreciated" value={money(a.accumulated)} hint={a.depreciated_to ? `Up to ${date(a.depreciated_to)}, ${Math.round(done * 100)}% of the depreciable amount` : "Not started"} />
            <Stat label="Book value" value={a.status === "disposed" ? "—" : money(a.book_value)} hint={a.status === "disposed" ? "Off the books" : undefined} />
          </div>

          {a.status === "draft" ? (
            <Note>This asset is a draft. Nothing has posted and it doesn&apos;t depreciate until it is capitalised.</Note>
          ) : null}

          {a.disposal ? (
            <Card title={`${KIND[a.disposal.kind]} on ${date(a.disposal.date)}`}>
              <div className="p-4">
                <KV
                  rows={[
                    ["Document", <span key="n" className="font-mono text-[12px]">{a.disposal.number}</span>],
                    ["Proceeds", <span key="p" className="num">{money(a.disposal.proceeds)}</span>],
                    [
                      toNumber(a.disposal.gain) >= 0 ? "Gain" : "Loss",
                      <span key="g" className={toNumber(a.disposal.gain) >= 0 ? "num text-ok" : "num text-danger"}>
                        {money(Math.abs(toNumber(a.disposal.gain)))}
                      </span>,
                    ],
                    ["Reason", a.disposal.reason],
                  ]}
                />
              </div>
            </Card>
          ) : null}

          <Card>
            <div className="p-4">
              <KV
                rows={[
                  ["Class", a.class_label],
                  ["Method", methodText(a)],
                  ["In use from", date(a.put_to_use)],
                  ["Capitalised on", a.capitalised_on ? date(a.capitalised_on) : "Not yet"],
                  ["Location", a.location || "—"],
                  ["Custodian", a.custodian || "—"],
                  ["Cost centre", a.cost_centre || "—"],
                  ["Serial number", a.serial_no || "—"],
                  [
                    "Supplier",
                    a.bill_id ? (
                      <Link key="bill" href={`/buy/bills/${a.bill_id}`} className="hover:underline">
                        {a.supplier || "Supplier bill"}
                      </Link>
                    ) : (
                      a.supplier || "—"
                    ),
                  ],
                  ["Added by", actorName(a.created_by)],
                  ...(a.notes ? ([["Notes", a.notes]] as [string, string][]) : []),
                ]}
              />
            </div>
          </Card>

          <Card title="Depreciation history">
            {!a.history.length ? (
              <div className="px-4 py-10 text-center text-[13px] text-fg-muted">No depreciation charged yet.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Period</th>
                      <th>From</th>
                      <th className="num">Opening</th>
                      <th className="num">Charge</th>
                      <th className="num">Closing</th>
                    </tr>
                  </thead>
                  <tbody>
                    {a.history.map((h, i) => (
                      <tr key={i}>
                        <td className="whitespace-nowrap">
                          <span className="font-medium">
                            {date(h.from_date)} to {date(h.to_date)}
                          </span>
                        </td>
                        <td className="text-fg-muted">{h.source === "disposal" ? "Catch-up on disposal" : h.run ?? "Run"}</td>
                        <td className="num">{money(h.opening)}</td>
                        <td className="num font-medium">{money(h.amount)}</td>
                        <td className="num text-fg-muted">{money(h.closing)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>

          {a.status !== "disposed" && a.forecast.length ? (
            <Card title="Next 12 months">
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Month</th>
                      <th className="num">Charge</th>
                      <th className="num">Book value after</th>
                    </tr>
                  </thead>
                  <tbody>
                    {a.forecast.map((f) => (
                      <tr key={f.month}>
                        <td>{monthLabel(f.month)}</td>
                        <td className="num">{money(f.amount)}</td>
                        <td className="num text-fg-muted">{money(f.book_value)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          ) : null}

          <Card title="Journals">
            {!a.journals.length ? (
              <div className="px-4 py-10 text-center text-[13px] text-fg-muted">Nothing posted yet.</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Date</th>
                      <th>Journal</th>
                      <th>What</th>
                      <th className="num">Amount</th>
                    </tr>
                  </thead>
                  <tbody>
                    {a.journals.map((j) => (
                      <tr key={j.id}>
                        <td className="whitespace-nowrap">{date(j.date)}</td>
                        <td>
                          <Link href={`/books/journals/${j.id}`} className="font-mono text-[12px] hover:underline">
                            {j.number}
                          </Link>
                        </td>
                        <td className="text-fg-muted">{sourceLabel(j.source_type)}</td>
                        <td className="num">{money(j.total)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>

        <aside className="min-w-0">
          <Section title="Activity" className="mt-0">
            <ActivityTimeline events={[...(a.activity ?? [])].sort((x, y) => y.seq - x.seq)} />
          </Section>
        </aside>
      </div>

      <CapitaliseSheet open={capitalising} onClose={() => setCapitalising(false)} asset={a} clearingAccount={null} onDone={asset.reload} />
      <DisposeAssetSheet open={disposing} onClose={() => setDisposing(false)} asset={a} onDone={asset.reload} />
    </div>
  );
}
