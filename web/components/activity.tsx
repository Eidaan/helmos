"use client";

import clsx from "clsx";
import { Bot, Cog, UserRound } from "lucide-react";
import Link from "next/link";
import { dateTime, humanize } from "@/lib/format";
import type { AuditEvent } from "@/lib/types";

const DOC_HREF: Record<string, string> = {
  quote: "quotes",
  sales_order: "sales_orders",
  invoice: "invoices",
  customer: "customers",
};

export function docHref(docType: string | null, docId: string | null): string | null {
  if (!docType || !docId) return null;
  if (docType === "agent_run") return `/agents/runs/${docId}`;
  if (docType === "inbox_item") return `/?item=${docId}`;
  if (docType === "journal") return `/books/journals/${docId}`;
  if (docType === "stock_entry") return `/stock/entries/${docId}`;
  if (docType === "work_order") return `/make/work-orders/${docId}`;
  if (docType === "payroll_run") return `/people/payroll/${docId}`;
  if (docType === "leave") return "/people/leave";
  // Project pages are keyed by code, which an audit event does not carry.
  if (docType === "project") return "/projects";
  if (docType === "time_entry") return "/projects/time";
  if (docType === "bank_statement") return `/banking/${docId}`;
  if (docType === "supplier") return `/buy/suppliers/${docId}`;
  if (docType === "purchase_order") return `/buy/orders/${docId}`;
  if (docType === "purchase_bill") return `/buy/bills/${docId}`;
  if (docType === "supplier_payment") return "/buy/payments";
  if (docType === "tds_deposit") return "/buy/tds";
  const k = DOC_HREF[docType];
  return k ? `/sales/${k}/${docId}` : null;
}

export function actorIcon(type: string) {
  return type === "agent" ? Bot : type === "user" ? UserRound : Cog;
}

/** Verbs for commands whose own name reads poorly. */
const COMMAND_LABEL: Record<string, string> = {
  "hr.create_employee": "Added an employee",
  "hr.update_employee": "Updated an employee",
  "hr.set_salary": "Set a salary",
  "hr.exit_employee": "Recorded an exit",
  "hr.request_leave": "Requested leave",
  "hr.decide_leave": "Decided leave",
  "hr.cancel_leave": "Withdrew leave",
  "hr.create_payroll_run": "Prepared payroll",
  "hr.submit_payroll_run": "Submitted payroll",
  "hr.pay_payroll_run": "Recorded payroll paid",
  "hr.cancel_payroll_run": "Cancelled payroll",
  "hr.pay_statutory": "Recorded a statutory payment",
  "proj.create_project": "Opened a project",
  "proj.update_project": "Updated a project",
  "proj.set_status": "Changed a project's status",
  "proj.set_budget": "Changed a project's budget",
  "proj.add_member": "Added to a project team",
  "proj.remove_member": "Took off a project team",
  "proj.add_milestone": "Added a milestone",
  "proj.complete_milestone": "Marked a milestone done",
  "proj.log_time": "Logged time",
  "proj.decide_time": "Decided time",
  "proj.write_off_time": "Wrote off time",
  "proj.record_expense": "Recorded a project expense",
  "proj.create_invoice": "Drafted a project invoice",
  "conn.import_bank_statement": "Imported a bank statement",
  "conn.auto_match_bank": "Matched bank lines",
  "conn.match_bank_line": "Matched a bank line",
  "conn.unmatch_bank_line": "Reopened a bank line",
  "conn.ignore_bank_line": "Ignored a bank line",
  "conn.import_tally": "Imported Tally masters",
  "p2p.create_supplier": "Added a supplier",
  "p2p.update_supplier": "Updated a supplier",
  "p2p.set_supplier_bank": "Changed a supplier's bank details",
  "p2p.create_purchase_order": "Drafted a purchase order",
  "p2p.submit_purchase_order": "Placed a purchase order",
  "p2p.close_purchase_order": "Closed a purchase order",
  "p2p.cancel_purchase_order": "Cancelled a purchase order",
  "p2p.receive_goods": "Received goods",
  "p2p.create_bill": "Drafted a supplier bill",
  "p2p.submit_bill": "Booked a supplier bill",
  "p2p.cancel_bill": "Cancelled a supplier bill",
  "p2p.record_payment": "Recorded a supplier payment",
  "p2p.pay_bills": "Paid supplier bills",
  "p2p.deposit_tds": "Deposited TDS",
  "mcp.proposed": "Made an assistant proposal",
};

/** A short sentence about what an audit event did. */
export function describe(e: AuditEvent): string {
  const p = e.payload ?? {};
  const result = (p.result ?? {}) as Record<string, unknown>;
  const verb = COMMAND_LABEL[e.command] ?? humanize(e.command);
  if (e.command === "agents.run") {
    const d = (p.decisions ?? {}) as Record<string, number>;
    const parts = Object.entries(d).map(([k, n]) => `${n} ${k}`);
    return `Ran${parts.length ? `: ${parts.join(", ")}` : ""}`;
  }
  // People commands name the person rather than a status.
  if (/^hr\.(create|update|exit)_employee$|^hr\.set_salary$/.test(e.command) && typeof result.name === "string") return `${verb}: ${result.name}`;
  // Project commands name the project, or the milestone that was done.
  if (e.command === "proj.complete_milestone" && typeof result.name === "string") return `${verb}: ${result.name}`;
  if (/^proj\.(create_project|update_project|set_status|set_budget|add_member|remove_member|add_milestone)$/.test(e.command) && typeof result.code === "string") {
    return `${verb}: ${result.code}${typeof result.status === "string" ? ` (${result.status.replace(/_/g, " ")})` : ""}`;
  }
  // Bank and import commands say how much they did.
  if (e.command === "conn.import_bank_statement" && typeof result.lines === "number") return `${verb}: ${result.lines} ${result.lines === 1 ? "line" : "lines"}`;
  if (e.command === "conn.auto_match_bank" && typeof result.matched === "number") return `${verb}: ${result.matched} matched`;
  if (e.command === "conn.import_tally" && typeof result.customers === "number" && typeof result.items === "number") return `${verb}: ${result.customers} customers, ${result.items} items`;
  if (e.command === "mcp.proposed") return typeof p.client === "string" && p.client ? `${verb} (${p.client})` : verb;
  const number = typeof result.number === "string" && !result.number.startsWith("DRAFT-") ? ` ${result.number}` : "";
  const status = typeof result.status === "string" ? ` (${result.status.replace(/_/g, " ")})` : "";
  return `${verb}${number}${status}`;
}

export function ActivityTimeline({ events, compact }: { events: AuditEvent[]; compact?: boolean }) {
  if (!events.length) return <div className="text-[13px] text-fg-subtle">No activity recorded.</div>;
  return (
    <ol className="relative">
      {events.map((e, i) => {
        const Icon = actorIcon(e.actor_type);
        const approvals = Array.isArray(e.payload?.approvals) ? (e.payload.approvals as { label?: string }[]) : [];
        const runId = typeof e.payload?.run_id === "string" ? (e.payload.run_id as string) : null;
        return (
          <li key={e.seq} className="relative flex gap-3 pb-4 last:pb-0">
            {i < events.length - 1 ? <span className="absolute top-6 bottom-0 left-[11px] w-px bg-line" aria-hidden /> : null}
            <span className={clsx("relative z-[1] flex size-6 shrink-0 items-center justify-center rounded-full border border-line bg-bg", e.actor_type === "agent" && "text-accent")}>
              <Icon className="size-3.5" />
            </span>
            <div className="min-w-0 flex-1 pt-0.5">
              <div className="text-[13px]">
                <span className="font-medium">{e.actor_label}</span> <span className="text-fg-muted">{describe(e).toLowerCase()}</span>
              </div>
              <div className={clsx("mt-0.5 flex flex-wrap gap-x-2 text-[12px] text-fg-subtle", compact && "text-[12px]")}>
                <span>{dateTime(e.at)}</span>
                {e.on_behalf_of ? <span>on behalf of {e.on_behalf_of}</span> : null}
                {approvals.length ? <span>approved by {approvals.map((a) => a.label).join(", ")}</span> : null}
                {runId ? (
                  <Link href={`/agents/runs/${runId}`} className="hover:text-fg">
                    agent run
                  </Link>
                ) : null}
                <span className="font-mono" title={e.hash}>
                  #{e.seq}
                </span>
              </div>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
