"use client";

import clsx from "clsx";
import { Landmark } from "lucide-react";
import { useState } from "react";
import { BuyError, BuyOff, buyOff, BuyTabs, CAN_DEPOSIT_TDS, TDS_READ } from "@/components/buy";
import { DepositTdsSheet } from "@/components/buy-actions";
import { Badge, Button, Card, EmptyState, LoadingRows, PageHeader, Section, Stat } from "@/components/ui";
import { getSupplierTds } from "@/lib/api";
import { date, money, moneyShort, monthLabel, rate, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { SupplierTdsMonth } from "@/lib/types";

function sections(by: Record<string, string>): string {
  return Object.entries(by)
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([k, v]) => `${k} ${money(v)}`)
    .join(" · ");
}

export default function TdsPage() {
  const { can } = useSession();
  const allowed = can(TDS_READ);
  const canDeposit = can(CAN_DEPOSIT_TDS);
  const [depositing, setDepositing] = useState<SupplierTdsMonth | null>(null);

  const tds = useApi(allowed ? () => getSupplierTds() : null, [allowed]);
  const off = buyOff(tds.error);
  const t = tds.data;

  if (!allowed) {
    return (
      <div>
        <PageHeader title="Buy">
          <BuyTabs className="mt-4 -mb-1" />
        </PageHeader>
        <EmptyState title="You don't have access to TDS" hint="Ask an admin for a role that can see tax deducted from suppliers." />
      </div>
    );
  }

  const unpaid = (t?.months ?? []).reduce((s, m) => s + toNumber(m.unpaid), 0);
  const late = (t?.months ?? []).filter((m) => m.late);
  const next = (t?.months ?? []).filter((m) => toNumber(m.unpaid) > 0 && !m.late).sort((a, b) => a.due.localeCompare(b.due))[0];

  return (
    <div>
      <PageHeader title="Buy" subtitle="Tax deducted at source from supplier bills, by month, and when it has to reach the government.">
        {off ? null : <BuyTabs className="mt-4 -mb-1" />}
      </PageHeader>

      {off ? (
        <BuyOff />
      ) : tds.loading && !t ? (
        <LoadingRows rows={10} />
      ) : tds.error || !t ? (
        <Card className="mx-5 my-6 md:mx-8">{tds.error ? <BuyError error={tds.error} onRetry={tds.reload} /> : null}</Card>
      ) : (
        <div className="px-5 pt-6 pb-10 md:px-8">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <Stat label="To deposit" value={unpaid ? moneyShort(unpaid) : "—"} hint={unpaid ? "Deducted and not yet paid" : "Everything deducted is paid"} />
            <Stat
              label="Late"
              value={late.length ? moneyShort(late.reduce((s, m) => s + toNumber(m.unpaid), 0)) : "—"}
              tone={late.length ? "danger" : undefined}
              hint={late.length ? `${late.length} ${late.length === 1 ? "month" : "months"} past the due date` : "Nothing past due"}
            />
            <Stat label="Next due" value={next ? date(next.due) : "—"} hint={next ? `${monthLabel(next.period)}, ${money(next.unpaid)}` : "Nothing waiting"} />
          </div>

          <Section title="By month">
            <Card>
              {!t.months.length ? (
                <EmptyState icon={<Landmark className="size-4" />} title="No TDS deducted yet" hint="Tax is deducted on supplier bills under the sections switched on for the company." />
              ) : (
                <div className="overflow-x-auto">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>Month</th>
                        <th className="num">Bills</th>
                        <th>By section</th>
                        <th className="num">Deducted</th>
                        <th className="num">To deposit</th>
                        <th>Due</th>
                        <th className="w-28" />
                      </tr>
                    </thead>
                    <tbody>
                      {t.months.map((m) => {
                        const owing = toNumber(m.unpaid) > 0;
                        return (
                          <tr key={m.period}>
                            <td className="font-medium whitespace-nowrap">{monthLabel(m.period)}</td>
                            <td className="num text-fg-muted">{m.bills}</td>
                            <td className="max-w-[280px] font-mono text-[12px] text-fg-muted">{sections(m.by_section)}</td>
                            <td className="num">{money(m.deducted)}</td>
                            <td className={clsx("num", owing ? (m.late ? "text-danger" : undefined) : "text-fg-subtle")}>{owing ? money(m.unpaid) : "—"}</td>
                            <td className="whitespace-nowrap">
                              {owing ? (
                                <span className="inline-flex items-center gap-1.5">
                                  <span className={m.late ? "text-danger" : "text-fg-muted"}>{date(m.due)}</span>
                                  {m.late ? <Badge tone="danger">Late</Badge> : null}
                                </span>
                              ) : (
                                <Badge tone="ok">Paid</Badge>
                              )}
                            </td>
                            <td className="text-right">
                              {owing && canDeposit ? (
                                <Button size="sm" variant={m.late ? "primary" : "secondary"} onClick={() => setDepositing(m)}>
                                  Deposit
                                </Button>
                              ) : null}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          </Section>

          <Section title="Deposits">
            <Card>
              {!t.deposits.length ? (
                <div className="px-4 py-6 text-center text-[13px] text-fg-muted">No deposits recorded yet.</div>
              ) : (
                <div className="overflow-x-auto">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>Number</th>
                        <th>For</th>
                        <th>Paid on</th>
                        <th>Challan</th>
                        <th>By section</th>
                        <th className="num">Amount</th>
                      </tr>
                    </thead>
                    <tbody>
                      {t.deposits.map((d) => (
                        <tr key={d.id}>
                          <td className="font-medium whitespace-nowrap">{d.number}</td>
                          <td className="whitespace-nowrap">{monthLabel(d.period)}</td>
                          <td className="whitespace-nowrap text-fg-muted">
                            {date(d.date)}
                            {d.late ? (
                              <Badge tone="warn" className="ml-2">
                                Late
                              </Badge>
                            ) : null}
                          </td>
                          <td className="font-mono text-[12px] text-fg-muted">{d.challan}</td>
                          <td className="max-w-[240px] font-mono text-[12px] text-fg-muted">{sections(d.by_section)}</td>
                          <td className="num">{money(d.amount)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Card>
          </Section>

          {Object.keys(t.sections).length ? (
            <Section title="Sections in use">
              <Card>
                <div className="overflow-x-auto">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>Section</th>
                        <th>What it covers</th>
                        <th className="num">Rate</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {Object.entries(t.sections)
                        .sort(([a], [b]) => a.localeCompare(b))
                        .map(([k, v]) => (
                          <tr key={k}>
                            <td className="font-mono text-[12px]">{k}</td>
                            <td className="text-fg-muted">{v.label}</td>
                            <td className="num">{rate(v.rate)}</td>
                            <td>{v.enabled ? null : <Badge>Off</Badge>}</td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                </div>
              </Card>
            </Section>
          ) : null}
        </div>
      )}

      <DepositTdsSheet open={!!depositing} onClose={() => setDepositing(null)} month={depositing} onDone={tds.reload} />
    </div>
  );
}
