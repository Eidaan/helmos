"use client";

import { Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { NewAssetSheet, RunDepreciationSheet, methodText } from "@/components/assets";
import { AccountLink, actorName, AgreeBadge } from "@/components/books";
import { Note } from "@/components/books-actions";
import { Badge, Button, Card, EmptyState, ErrorState, LoadingRows, Skeleton, Stat, Tabs, type Tone } from "@/components/ui";
import { getAssetRegister } from "@/lib/api";
import { date, money, monthLabel, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { AssetStatus } from "@/lib/types";

const STATUS_TONE: Record<AssetStatus, Tone> = { draft: "warn", active: "ok", disposed: "neutral" };
type Filter = "all" | AssetStatus;

export function AssetStatusBadge({ status }: { status: AssetStatus }) {
  return <Badge tone={STATUS_TONE[status]}>{status === "active" ? "in use" : status}</Badge>;
}

export function AssetsTab({ version, onChanged }: { version: number; onChanged: () => void }) {
  const router = useRouter();
  const { can } = useSession();
  const [filter, setFilter] = useState<Filter>("all");
  const [adding, setAdding] = useState(false);
  const [running, setRunning] = useState(false);
  const reg = useApi(() => getAssetRegister(), [version]);
  const d = reg.data;

  if (reg.error) {
    return (
      <div className="px-5 py-6 md:px-8">
        <Card>
          <ErrorState error={reg.error} onRetry={reg.reload} />
        </Card>
      </div>
    );
  }
  if (!d) {
    return (
      <div className="space-y-6 px-5 py-6 md:px-8">
        <div className="grid gap-3 sm:grid-cols-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} className="h-[108px] rounded-xl" />
          ))}
        </div>
        <Card>
          <LoadingRows rows={6} />
        </Card>
      </div>
    );
  }

  const live = d.rows.filter((r) => r.status === "active");
  const cost = live.reduce((t, r) => t + toNumber(r.cost), 0);
  const book = live.reduce((t, r) => t + toNumber(r.book_value), 0);
  const rows = filter === "all" ? d.rows : d.rows.filter((r) => r.status === filter);
  const diff = d.classes.reduce((t, c) => t + Math.abs(toNumber(c.difference)), 0);
  const clearing = toNumber(d.clearing.balance);

  return (
    <div className="space-y-6 px-5 py-6 md:px-8">
      <div className="grid gap-3 sm:grid-cols-4">
        <Stat label="Assets in use" value={live.length} hint={`${money(cost)} at cost`} />
        <Stat label="Book value" value={money(book)} hint={`${money(cost - book)} depreciated`} />
        <Stat
          label="Depreciated through"
          value={d.last_run ? monthLabel(d.last_run) : "Never run"}
          hint={`Next: ${monthLabel(d.next_run)}`}
        />
        <Stat
          label="Register vs ledger"
          value={diff === 0 ? "Agrees" : money(diff)}
          tone={diff === 0 ? "ok" : "danger"}
          hint={diff === 0 ? "Cost and depreciation match the accounts" : "Someone posted to an asset account by hand"}
        />
      </div>

      {clearing !== 0 || d.drafts ? (
        <Note>
          {clearing !== 0 ? (
            <>
              {money(clearing)} is waiting in the asset clearing account {d.clearing.account}.{" "}
            </>
          ) : null}
          {d.drafts ? `${d.drafts} draft ${d.drafts === 1 ? "asset is" : "assets are"} waiting to be capitalised.` : "Add the asset and capitalise it to move it into the register."}
        </Note>
      ) : null}

      <Card
        title="Register"
        actions={
          <div className="flex items-center gap-2">
            <Button onClick={() => setRunning(true)} disabled={!can("gl.run_depreciation")} title={can("gl.run_depreciation") ? undefined : "Your role can't run depreciation"}>
              Run depreciation for {monthLabel(d.next_run)}
            </Button>
            <Button variant="primary" onClick={() => setAdding(true)} disabled={!can("gl.create_asset")} title={can("gl.create_asset") ? undefined : "Your role can't add assets"}>
              <Plus className="size-3.5" /> New asset
            </Button>
          </div>
        }
      >
        <div className="border-b border-line px-4 py-2">
          <Tabs
            value={filter}
            onChange={setFilter}
            tabs={[
              { value: "all", label: `All (${d.rows.length})` },
              { value: "active", label: "In use" },
              { value: "draft", label: "Draft" },
              { value: "disposed", label: "Disposed" },
            ]}
          />
        </div>
        {!rows.length ? (
          <EmptyState title="No assets here" hint="Bill a purchase to the asset clearing account, then add the asset and capitalise it." />
        ) : (
          <div className="overflow-x-auto">
            <table className="table">
              <thead>
                <tr>
                  <th>Asset</th>
                  <th>Class</th>
                  <th>With</th>
                  <th>In use from</th>
                  <th className="num">Cost</th>
                  <th className="num">Depreciated</th>
                  <th className="num">Book value</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id} className="cursor-pointer hover:bg-bg-hover" onClick={() => router.push(`/books/assets/${r.id}`)}>
                    <td>
                      <Link href={`/books/assets/${r.id}`} className="font-medium hover:underline" onClick={(e) => e.stopPropagation()}>
                        {r.name}
                      </Link>
                      <div className="text-[12px] text-fg-subtle">{r.number}</div>
                    </td>
                    <td className="whitespace-nowrap text-fg-muted">
                      {r.class_label}
                      <div className="text-[12px] text-fg-subtle">{r.method === "slm" ? "Straight line" : "Written down value"}</div>
                    </td>
                    <td className="text-fg-muted">
                      {r.custodian || "—"}
                      {r.location ? <div className="text-[12px] text-fg-subtle">{r.location}</div> : null}
                    </td>
                    <td className="whitespace-nowrap text-fg-muted">{date(r.put_to_use)}</td>
                    <td className="num">{money(r.cost)}</td>
                    <td className="num text-fg-muted">{money(r.accumulated)}</td>
                    <td className="num font-medium">{r.status === "disposed" ? "—" : money(r.book_value)}</td>
                    <td>
                      <AssetStatusBadge status={r.status} />
                      {r.status === "disposed" && r.disposed_on ? <div className="text-[12px] text-fg-subtle">{date(r.disposed_on)}</div> : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <div className="grid gap-6 xl:grid-cols-[3fr_2fr]">
        <Card title="Classes against the ledger" actions={<AgreeBadge difference={diff} />}>
          <div className="overflow-x-auto">
            <table className="table">
              <thead>
                <tr>
                  <th>Class</th>
                  <th className="num">Cost</th>
                  <th className="num">Ledger</th>
                  <th className="num">Depreciated</th>
                  <th className="num">Ledger</th>
                </tr>
              </thead>
              <tbody>
                {d.classes.map((c) => (
                  <tr key={c.class_code}>
                    <td>
                      <div className="font-medium">{c.label}</div>
                      <div className="text-[12px] text-fg-subtle">{methodText(c)}</div>
                    </td>
                    <td className="num">{money(c.cost)}</td>
                    <td className="num text-fg-muted">
                      <AccountLink code={c.asset_account} name={money(c.ledger_cost)} />
                    </td>
                    <td className="num">{money(c.accumulated)}</td>
                    <td className="num text-fg-muted">
                      <AccountLink code={c.depreciation_account} name={money(c.ledger_accumulated)} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>

        <Card title="Depreciation runs">
          {!d.runs.length ? (
            <div className="px-4 py-10 text-center text-[13px] text-fg-muted">Depreciation has never been run.</div>
          ) : (
            <div className="overflow-x-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th>Month</th>
                    <th className="num">Assets</th>
                    <th className="num">Charge</th>
                    <th>Journal</th>
                  </tr>
                </thead>
                <tbody>
                  {d.runs.map((r) => (
                    <tr key={r.id}>
                      <td className="whitespace-nowrap">
                        <span className="font-medium">{monthLabel(r.period_end)}</span>
                        <div className="text-[12px] text-fg-subtle">
                          {r.number} · {actorName(r.created_by)}
                        </div>
                      </td>
                      <td className="num text-fg-muted">{r.assets}</td>
                      <td className="num">{money(r.total)}</td>
                      <td>
                        {r.entry_id ? (
                          <Link href={`/books/journals/${r.entry_id}`} className="font-mono text-[12px] hover:underline">
                            {r.journal}
                          </Link>
                        ) : (
                          <span className="text-fg-subtle">nothing to post</span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>

      <NewAssetSheet open={adding} onClose={() => setAdding(false)} classes={d.classes} capitaliseAbove={d.capitalise_above} onDone={(id) => router.push(`/books/assets/${id}`)} />
      <RunDepreciationSheet open={running} onClose={() => setRunning(false)} periodEnd={d.next_run} onDone={onChanged} />
    </div>
  );
}
