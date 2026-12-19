"use client";

import { Check, Minus } from "lucide-react";
import { SetupTabs } from "@/components/config";
import { Badge, Card, EmptyState, ErrorState, KV, LoadingRows, PageHeader, TextLink } from "@/components/ui";
import { getOrgStructure } from "@/lib/api";
import { date, stateName } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { OrgStructure } from "@/lib/types";

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

export default function OrganisationPage() {
  const { can } = useSession();
  const allowed = can("read:settings.config");
  const org = useApi(allowed ? getOrgStructure : null, [allowed]);
  const d = org.data;

  return (
    <div>
      <PageHeader title="Setup" subtitle="How the company is set up: its registration, places, cost centres, departments and document numbering.">
        <SetupTabs className="mt-4 -mb-1" />
      </PageHeader>
      {!allowed ? (
        <EmptyState title="You don't have access to settings" hint="Ask an admin for a role that can read the company settings." />
      ) : org.error && !d ? (
        <div className="px-5 py-6 md:px-8">
          <ErrorState error={org.error} onRetry={org.reload} />
        </div>
      ) : !d ? (
        <LoadingRows rows={10} />
      ) : (
        <Body d={d} />
      )}
    </div>
  );
}

function Body({ d }: { d: OrgStructure }) {
  const c = d.company;
  return (
    <div className="grid gap-6 px-5 py-6 md:px-8 xl:grid-cols-[1fr_340px]">
      <div className="min-w-0 space-y-6">
        <Card title="Company">
          <div className="p-4">
            <KV
              rows={[
                ["Legal name", c.legal_name],
                ["GSTIN", <span key="g" className="font-mono text-[12px]">{c.gstin ?? "Not registered"}</span>],
                ["PAN", <span key="p" className="font-mono text-[12px]">{c.pan ?? "—"}</span>],
                ["State", stateName(c.state_code)],
                ["Address", c.address || "—"],
                ["Currency", c.currency],
                ["Financial year", `${c.fiscal_year}, starting in ${MONTHS[c.fiscal_year_start_month - 1]}`],
                ["Books closed through", d.books.locked_through ? date(d.books.locked_through) : "Nothing closed yet"],
                ["Chart of accounts", `${d.books.accounts} accounts`],
                ["Industry pack", `${c.industry} (${c.pack})`],
              ]}
            />
          </div>
        </Card>

        {d.cost_centres.length ? (
          <Card title="Cost and profit centres" actions={<TextLink href="/books?tab=centres">Manage</TextLink>}>
            <div className="overflow-x-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th>Code</th>
                    <th>Name</th>
                    <th>Kind</th>
                    <th>Rolls up to</th>
                  </tr>
                </thead>
                <tbody>
                  {d.cost_centres.map((cc) => (
                    <tr key={cc.code} className={cc.active ? undefined : "text-fg-subtle"}>
                      <td className="font-mono text-[12px]">{cc.code}</td>
                      <td>
                        {cc.name}
                        {cc.active ? null : <Badge className="ml-1.5">off</Badge>}
                      </td>
                      <td className="text-fg-muted">{cc.kind === "profit" ? "Profit centre" : "Cost centre"}</td>
                      <td className="font-mono text-[12px] text-fg-muted">{cc.parent ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        ) : null}

        <Card title="Document numbering">
          <div className="overflow-x-auto">
            <table className="table">
              <thead>
                <tr>
                  <th>Document</th>
                  <th>Pattern</th>
                  <th className="num">Issued this year</th>
                  <th>Last</th>
                  <th>Next</th>
                </tr>
              </thead>
              <tbody>
                {d.number_series.map((n) => (
                  <tr key={n.key}>
                    <td>{n.label}</td>
                    <td className="font-mono text-[12px] text-fg-muted">{n.pattern}</td>
                    <td className="num">{n.issued ? n.issued : <span className="text-fg-subtle">—</span>}</td>
                    <td className="font-mono text-[12px] text-fg-muted">{n.last ?? "—"}</td>
                    <td className="font-mono text-[12px]">{n.next}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="border-t border-line px-4 py-2.5 text-[12px] text-fg-subtle">Numbers are issued without gaps; yearly series start again each financial year.</div>
        </Card>
      </div>

      <aside className="min-w-0 space-y-6">
        <Card title="Modules">
          <ul className="divide-y divide-line text-[13px]">
            {d.modules.map((m) => (
              <li key={m.name} className="flex items-center justify-between px-4 py-2">
                <span className={m.on ? undefined : "text-fg-subtle"}>{m.name}</span>
                {m.on ? <Check className="size-4 text-ok" aria-label="on" /> : <Minus className="size-4 text-fg-subtle" aria-label="off" />}
              </li>
            ))}
          </ul>
        </Card>
        {d.warehouses.length ? (
          <Card title="Warehouses">
            <ul className="divide-y divide-line text-[13px]">
              {d.warehouses.map((w) => (
                <li key={w.code} className="px-4 py-2">
                  <span className="mr-1.5 font-mono text-[12px]">{w.code}</span>
                  {w.name}
                  {w.address ? <div className="text-[12px] text-fg-subtle">{w.address}</div> : null}
                </li>
              ))}
            </ul>
          </Card>
        ) : null}
        {d.departments.length ? (
          <Card title="Departments">
            <ul className="divide-y divide-line text-[13px]">
              {d.departments.map((dep) => (
                <li key={dep.name} className="flex items-baseline justify-between px-4 py-2">
                  <span>
                    {dep.name}
                    <span className="ml-1.5 text-[12px] text-fg-subtle">
                      {dep.people} {dep.people === 1 ? "person" : "people"}
                    </span>
                  </span>
                  <span className="font-mono text-[12px] text-fg-muted">{dep.cost_centre}</span>
                </li>
              ))}
            </ul>
          </Card>
        ) : null}
        <Card title="Roles and rules">
          <div className="space-y-2 px-4 py-3 text-[13px]">
            <p className="text-fg-muted">
              {d.roles.length} roles, {d.approval_rules} approval rules.
            </p>
            <div className="flex flex-wrap gap-x-4 gap-y-1">
              <TextLink href="/setup/access">Users and access</TextLink>
              <TextLink href="/setup/rules">Approval rules</TextLink>
            </div>
          </div>
        </Card>
      </aside>
    </div>
  );
}
