"use client";

import clsx from "clsx";
import Link from "next/link";
import { getDocFlow, getDocJournals } from "@/lib/api";
import { date, money, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { DocKind, FlowKind, FlowNode } from "@/lib/types";
import { Card, ErrorState, LoadingRows, StatusBadge } from "./ui";

const NODE_LABEL: Record<FlowKind, string> = {
  quotes: "Quote",
  sales_orders: "Sales order",
  deliveries: "Delivery",
  invoices: "Invoice",
  credit_notes: "Credit note",
  payments: "Receipt",
};

const SOURCE_LABEL: Record<string, string> = {
  invoice: "Sale",
  credit_note: "Credit",
  credit_note_cost: "Stock back",
  delivery: "Cost of goods",
  invoice_cost: "Cost of goods",
  payment: "Receipt",
};

function href(n: FlowNode): string | null {
  if (n.kind === "deliveries" || n.kind === "payments") return null;
  return `/sales/${n.kind}/${n.id}`;
}

function label(n: FlowNode): string {
  if (n.kind === "invoices" && n.doc_kind === "debit_note") return "Debit note";
  return NODE_LABEL[n.kind];
}

/** Every linked document from the quote down to receipts, with the journal entries each one posted. */
export function DocFlowCard({ kind, id }: { kind: FlowKind; id: string }) {
  const flow = useApi(() => getDocFlow(kind, id), [kind, id]);
  const { can } = useSession();
  const journals = can("read:gl.journals");
  return (
    <Card title="Document flow">
      {flow.loading && !flow.data ? (
        <LoadingRows rows={3} />
      ) : flow.error ? (
        <ErrorState error={flow.error} onRetry={flow.reload} compact />
      ) : (
        <ol className="divide-y divide-line">
          {(flow.data?.nodes ?? []).map((n) => {
            const to = href(n);
            const title = (
              <>
                <span className="text-fg-subtle">{label(n)}</span> <span className="font-medium">{n.number}</span>
              </>
            );
            return (
              <li key={`${n.kind}-${n.id}`} className={clsx("flex flex-wrap items-center gap-x-3 gap-y-1 py-2.5 pr-4 text-[13px]", n.current && "bg-bg-muted")} style={{ paddingLeft: 16 + n.depth * 20 }}>
                {n.depth > 0 ? <span className="-ml-3 text-fg-subtle" aria-hidden>└</span> : null}
                {to && !n.current ? (
                  <Link href={to} className="hover:underline">
                    {title}
                  </Link>
                ) : (
                  <span>{title}</span>
                )}
                <span className="text-fg-subtle">{date(n.date)}</span>
                {n.status && n.kind !== "payments" ? <StatusBadge status={n.status} /> : null}
                {n.reason ? <span className="text-[12px] text-fg-muted">{n.reason.replace(/_/g, " ")}</span> : null}
                {journals && n.journals.length ? (
                  <span className="flex flex-wrap gap-1.5">
                    {n.journals.map((j) => (
                      <Link key={j.id} href={`/books/journals/${j.id}`} className={clsx("rounded border border-line px-1.5 font-mono text-[11px] text-fg-muted hover:text-fg", j.reversal && "line-through")} title={SOURCE_LABEL[j.source_type] ?? j.source_type}>
                        {j.number}
                      </Link>
                    ))}
                  </span>
                ) : null}
                <span className="ml-auto tabular-nums">
                  {n.applied !== undefined && n.applied !== null ? <span className="text-fg-muted">applied </span> : null}
                  {n.kind === "deliveries" && n.applied == null ? <span className="text-fg-muted">goods out</span> : money(n.applied ?? n.amount ?? 0)}
                </span>
              </li>
            );
          })}
        </ol>
      )}
    </Card>
  );
}

/** The journal entries one document posted, line by line, so the accounting is visible where the document is. */
export function DocJournalsCard({ kind, id }: { kind: DocKind; id: string }) {
  const { can } = useSession();
  const allowed = can("read:gl.journals");
  const js = useApi(allowed ? () => getDocJournals(kind, id) : null, [kind, id, allowed]);
  if (!allowed) return null;
  return (
    <Card title="Accounting entries">
      {js.loading && !js.data ? (
        <LoadingRows rows={3} />
      ) : js.error ? (
        <ErrorState error={js.error} onRetry={js.reload} compact />
      ) : !js.data?.length ? (
        <div className="px-4 py-6 text-center text-[13px] text-fg-muted">Nothing posted yet. Entries appear once the document is posted.</div>
      ) : (
        <div className="divide-y divide-line">
          {js.data.map((j) => {
            const dr = j.lines.reduce((s, l) => s + toNumber(l.debit), 0);
            return (
              <div key={j.id}>
                <div className="flex flex-wrap items-center gap-3 px-4 pt-3 text-[13px]">
                  <Link href={`/books/journals/${j.id}`} className="font-mono font-medium hover:underline">
                    {j.number}
                  </Link>
                  <span className="text-fg-subtle">{date(j.date)}</span>
                  <span className="truncate text-fg-muted">{j.memo}</span>
                  {j.reversed_by ? <span className="text-[12px] text-danger">reversed by {j.reversed_by}</span> : null}
                </div>
                <div className="overflow-x-auto">
                  <table className="table">
                    <thead>
                      <tr>
                        <th>Account</th>
                        <th className="num">Debit</th>
                        <th className="num">Credit</th>
                      </tr>
                    </thead>
                    <tbody>
                      {j.lines.map((l) => (
                        <tr key={l.line_no}>
                          <td>
                            <span className="font-mono text-[12px] text-fg-subtle">{l.account}</span> {l.name}
                          </td>
                          <td className="num">{toNumber(l.debit) ? money(l.debit) : ""}</td>
                          <td className="num">{toNumber(l.credit) ? money(l.credit) : ""}</td>
                        </tr>
                      ))}
                      <tr className="text-fg-muted">
                        <td>Balanced</td>
                        <td className="num">{money(dr)}</td>
                        <td className="num">{money(j.lines.reduce((s, l) => s + toNumber(l.credit), 0))}</td>
                      </tr>
                    </tbody>
                  </table>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </Card>
  );
}
