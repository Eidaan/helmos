"use client";

import { Plus, Search, Truck } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { BuyError, BuyOff, buyOff, BuyTabs, CAN_CREATE_SUPPLIER, MoneyOrDash, MsmeBadge, supplierHref, SUPPLIERS_READ } from "@/components/buy";
import { NewSupplierSheet } from "@/components/buy-actions";
import { Badge, Button, Card, EmptyState, LoadingRows, PageHeader, Tabs } from "@/components/ui";
import { listSuppliers } from "@/lib/api";
import { money, toNumber } from "@/lib/format";
import { useApi, useHotkeys } from "@/lib/hooks";
import { useSession } from "@/lib/session";

type Filter = "all" | "owed" | "msme" | "inactive";

export default function SuppliersPage() {
  return (
    <Suspense fallback={<LoadingRows rows={10} />}>
      <Suppliers />
    </Suspense>
  );
}

function Suppliers() {
  const router = useRouter();
  const params = useSearchParams();
  const { can } = useSession();
  const allowed = can(SUPPLIERS_READ);
  const canCreate = can(CAN_CREATE_SUPPLIER);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [creating, setCreating] = useState(params.get("new") === "1");

  useEffect(() => {
    if (params.get("new") === "1") setCreating(true);
  }, [params]);

  const suppliers = useApi(allowed ? () => listSuppliers() : null, [allowed]);
  const off = buyOff(suppliers.error);

  useHotkeys({
    n: (e) => {
      if (!canCreate || off) return;
      e.preventDefault();
      setCreating(true);
    },
  });

  const all = useMemo(() => suppliers.data ?? [], [suppliers.data]);
  const counts = useMemo(
    () => ({
      all: all.filter((s) => s.is_active).length,
      owed: all.filter((s) => toNumber(s.outstanding) > 0).length,
      msme: all.filter((s) => s.msme && s.is_active).length,
      inactive: all.filter((s) => !s.is_active).length,
    }),
    [all],
  );
  const rows = useMemo(() => {
    const q = query.trim().toLowerCase();
    return all
      .filter((s) => (filter === "inactive" ? !s.is_active : filter === "owed" ? toNumber(s.outstanding) > 0 : filter === "msme" ? s.msme && s.is_active : s.is_active))
      .filter((s) => !q || `${s.name} ${s.code} ${s.gstin ?? ""}`.toLowerCase().includes(q));
  }, [all, filter, query]);

  const closeSheet = () => {
    setCreating(false);
    if (params.get("new")) router.replace("/buy/suppliers", { scroll: false });
  };

  if (!allowed) {
    return (
      <div>
        <PageHeader title="Buy">
          <BuyTabs className="mt-4 -mb-1" />
        </PageHeader>
        <EmptyState title="You don't have access to suppliers" hint="Ask an admin for a role that can see them." />
      </div>
    );
  }

  return (
    <div>
      <PageHeader
        title="Buy"
        subtitle="The people and firms you buy from, and what you owe each of them."
        actions={
          off ? null : (
            <Button variant="primary" onClick={() => setCreating(true)} disabled={!canCreate} kbd="N" title={canCreate ? undefined : "Your role can't add suppliers"}>
              <Plus className="size-3.5" /> New supplier
            </Button>
          )
        }
      >
        {off ? null : <BuyTabs className="mt-4 -mb-1" />}
      </PageHeader>

      {off ? (
        <BuyOff />
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2 px-5 py-3 md:px-8">
            <Tabs
              value={filter}
              onChange={setFilter}
              tabs={[
                { value: "all", label: "Active", count: suppliers.data ? counts.all : undefined },
                { value: "owed", label: "Owed", count: suppliers.data ? counts.owed : undefined },
                { value: "msme", label: "MSME", count: suppliers.data ? counts.msme : undefined },
                ...(counts.inactive ? [{ value: "inactive" as const, label: "Inactive", count: counts.inactive }] : []),
              ]}
            />
            <div className="relative ml-auto w-full sm:w-64">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-fg-subtle" />
              <input className="input pl-8" placeholder="Filter by name, code or GSTIN" value={query} onChange={(e) => setQuery(e.target.value)} />
            </div>
          </div>

          {suppliers.loading && !suppliers.data ? (
            <LoadingRows rows={10} />
          ) : suppliers.error ? (
            <Card className="mx-5 md:mx-8">
              <BuyError error={suppliers.error} onRetry={suppliers.reload} />
            </Card>
          ) : !all.length ? (
            <EmptyState
              icon={<Truck className="size-4" />}
              title="No suppliers yet"
              hint="Add the firms you buy from to raise orders and book their bills."
              action={
                canCreate ? (
                  <Button variant="primary" onClick={() => setCreating(true)}>
                    <Plus className="size-3.5" /> New supplier
                  </Button>
                ) : undefined
              }
            />
          ) : (
            <div className="overflow-x-auto border-t border-line">
              <table className="table">
                <thead>
                  <tr>
                    <th className="pl-5 md:pl-8">Supplier</th>
                    <th>GSTIN</th>
                    <th className="num">Terms</th>
                    <th>Paid to</th>
                    <th className="num pr-5 md:pr-8">Outstanding</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((s) => (
                    <tr key={s.id} className="row-link" onClick={() => router.push(supplierHref(s.id))}>
                      <td className="max-w-[320px] pl-5 md:pl-8">
                        <div className="flex items-center gap-2">
                          <span className="truncate font-medium">{s.name}</span>
                          {s.msme ? <MsmeBadge /> : null}
                          {s.is_active ? null : <Badge>Inactive</Badge>}
                        </div>
                        <div className="font-mono text-[12px] text-fg-subtle">{s.code}</div>
                      </td>
                      <td className="font-mono text-[12px] whitespace-nowrap text-fg-muted">{s.gstin ?? "Unregistered"}</td>
                      <td className="num text-fg-muted">{s.payment_terms_days}d</td>
                      <td className="whitespace-nowrap">
                        {s.paid_to ? (
                          <span className="inline-flex items-center gap-2">
                            <span className="font-mono text-[12px] text-fg-muted">{s.paid_to}</span>
                            {s.bank_changed_recently ? (
                              <Badge tone="warn" title={`Changed ${s.bank_changed_days ?? 0} days ago. Payments need a second look.`}>
                                Changed recently
                              </Badge>
                            ) : null}
                          </span>
                        ) : (
                          <span className="text-fg-subtle">No bank details</span>
                        )}
                      </td>
                      <td className="num pr-5 md:pr-8">
                        <MoneyOrDash value={s.outstanding} />
                        {toNumber(s.unapplied_credit) > 0 ? (
                          <div className="text-[12px] text-fg-subtle" title="Advances and debit notes not yet set against a bill">
                            {money(s.unapplied_credit)} credit
                          </div>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {rows.length === 0 ? <div className="px-8 py-10 text-center text-[13px] text-fg-muted">Nothing matches this filter.</div> : null}
            </div>
          )}
        </>
      )}

      <NewSupplierSheet open={creating} onClose={closeSheet} onDone={suppliers.reload} />
    </div>
  );
}
