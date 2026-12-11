"use client";

import { Layers, Plus, Search } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { bomHref, MakeError, MakeTabs, MfgOff, mfgOff } from "@/components/make";
import { NewBomSheet } from "@/components/make-actions";
import { ItemLink } from "@/components/stock";
import { Badge, Button, Card, EmptyState, LoadingRows, PageHeader } from "@/components/ui";
import { listBoms } from "@/lib/api";
import { money, qty } from "@/lib/format";
import { useApi, useHotkeys } from "@/lib/hooks";
import { useSession } from "@/lib/session";

export default function BomsPage() {
  return (
    <Suspense fallback={<LoadingRows rows={10} />}>
      <Boms />
    </Suspense>
  );
}

function Boms() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const { can } = useSession();
  const [retired, setRetired] = useState(false);
  const [query, setQuery] = useState("");
  const [creating, setCreating] = useState(params.get("new") === "1");
  const canCreate = can("mfg.create_bom");

  useEffect(() => {
    if (params.get("new") === "1") setCreating(true);
  }, [params]);

  const boms = useApi(() => listBoms({ include_inactive: retired }), [retired]);
  const off = mfgOff(boms.error);

  useHotkeys({
    n: (e) => {
      if (!canCreate || off) return;
      e.preventDefault();
      setCreating(true);
    },
  });

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (boms.data ?? []).filter((b) => !q || `${b.code} ${b.item.sku} ${b.item.name}`.toLowerCase().includes(q));
  }, [boms.data, query]);

  const closeSheet = () => {
    setCreating(false);
    if (params.get("new")) router.replace(pathname, { scroll: false });
  };

  return (
    <div>
      <PageHeader
        title="Make"
        subtitle="Bills of materials: what goes into each item you make, and what one unit costs today."
        actions={
          off ? null : (
            <Button variant="primary" onClick={() => setCreating(true)} disabled={!canCreate} kbd="N" title={canCreate ? undefined : "Your role can't create bills of materials"}>
              <Plus className="size-3.5" /> New BOM
            </Button>
          )
        }
      >
        {off ? null : <MakeTabs className="mt-4 -mb-1" />}
      </PageHeader>

      {off ? (
        <MfgOff />
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2 px-5 py-3 md:px-8">
            <label className="inline-flex items-center gap-1.5 text-[13px] text-fg-muted">
              <input type="checkbox" className="accent-[var(--accent)]" checked={retired} onChange={(e) => setRetired(e.target.checked)} />
              Show retired
            </label>
            <div className="relative ml-auto w-full sm:w-64">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-subtle" />
              <input className="input pl-8" placeholder="Filter by code or item" value={query} onChange={(e) => setQuery(e.target.value)} />
            </div>
          </div>

          {boms.loading && !boms.data ? (
            <LoadingRows rows={10} />
          ) : boms.error ? (
            <Card className="mx-5 md:mx-8">
              <MakeError error={boms.error} onRetry={boms.reload} />
            </Card>
          ) : !boms.data?.length ? (
            <EmptyState
              icon={<Layers className="size-4" />}
              title="No bills of materials yet"
              hint="A bill of materials lists the components and the labour that make an item. Work orders are planned from it."
              action={
                canCreate ? (
                  <Button variant="primary" onClick={() => setCreating(true)}>
                    <Plus className="size-3.5" /> New BOM
                  </Button>
                ) : undefined
              }
            />
          ) : (
            <div className="overflow-x-auto border-t border-line">
              <table className="table">
                <thead>
                  <tr>
                    <th className="pl-5 md:pl-8">Code</th>
                    <th>Makes</th>
                    <th className="num">Batch</th>
                    <th className="num">Components</th>
                    <th className="num">Unit cost</th>
                    <th />
                    <th className="num pr-5 md:pr-8">Work orders</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((b) => (
                    <tr key={b.code} className="row-link" onClick={() => router.push(bomHref(b.code))}>
                      <td className="pl-5 font-mono text-[13px] whitespace-nowrap md:pl-8">{b.code}</td>
                      <td className="max-w-[320px]">
                        <ItemLink sku={b.item.sku} name={b.item.name} />
                      </td>
                      <td className="num text-fg-muted">
                        {qty(b.output_qty)}
                        <span className="ml-1 font-sans text-[12px] text-fg-subtle">{b.item.uom}</span>
                      </td>
                      <td className="num text-fg-muted">{b.components}</td>
                      <td className="num">
                        <span className="inline-flex items-center justify-end gap-1.5">
                          {b.missing_costs.length ? (
                            <Badge tone="warn" title={`No cost yet for ${b.missing_costs.join(", ")}`}>
                              {b.missing_costs.length} missing
                            </Badge>
                          ) : null}
                          {b.unit_cost !== null ? money(b.unit_cost) : <span className="text-fg-subtle">—</span>}
                        </span>
                      </td>
                      <td>
                        <span className="inline-flex gap-1">
                          {b.is_default ? <Badge tone="accent">Default</Badge> : null}
                          {b.is_active ? null : <Badge>Retired</Badge>}
                        </span>
                      </td>
                      <td className="num pr-5 text-fg-muted md:pr-8">{b.work_orders || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {rows.length === 0 ? <div className="px-8 py-10 text-center text-[13px] text-fg-muted">Nothing matches this filter.</div> : null}
            </div>
          )}
        </>
      )}

      <NewBomSheet open={creating} onClose={closeSheet} />
    </div>
  );
}
