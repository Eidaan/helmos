"use client";

import clsx from "clsx";
import { ArrowRight, Check, Minus } from "lucide-react";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { ApiError, listBankAccounts, submitInvoice, submitSalesOrder } from "@/lib/api";
import { date, money, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { type JourneyKind, useJourney } from "@/lib/journey";
import { useSession } from "@/lib/session";
import type { DocDetail, Journey, JourneyAction, JourneyStep } from "@/lib/types";
import { CAN_IMPORT_STATEMENT } from "./banking";
import { ImportStatementSheet } from "./banking-actions";
import { ReportIrnSheet } from "./gst-actions";
import { RecordPaymentSheet } from "./record-payment";
import { announce, CreateDeliverySheet, CreateInvoiceSheet } from "./sales-actions";
import { useToast } from "./toast";
import { Button } from "./ui";

/** The permission each action needs; without it the card names the step and offers no button. */
const NEEDS: Partial<Record<JourneyAction, string>> = {
  confirm: "o2c.submit_sales_order",
  deliver: "o2c.create_delivery",
  invoice: "o2c.create_invoice",
  post_invoice: "o2c.submit_invoice",
  einvoice: "gst.generate_irn",
};

const BUTTON: Partial<Record<JourneyAction, string>> = {
  approve: "Check and approve",
  confirm: "Confirm order",
  deliver: "Send the goods",
  invoice: "Make the invoice",
  post_invoice: "Finish the invoice",
  einvoice: "Get the number",
  fix_einvoice: "See what to fix",
  approve_payment: "Check and approve",
};

/** Where this order is on its way to being paid, and the one button for what comes next. */
export function OrderJourneyCard({ kind, id, doc, onDone }: { kind: JourneyKind; id: string; doc: DocDetail; onDone: () => void }) {
  const journey = useJourney(kind, id);
  const j = journey.data;
  if (!j || j.cancelled || (j.steps.length === 0 && !j.next)) return null;
  return (
    <section aria-label="Where this order stands" className="overflow-hidden rounded-xl border border-line bg-bg-elevated">
      <Track steps={j.steps} />
      {j.next ? (
        <Next j={j} kind={kind} doc={doc} onDone={onDone} />
      ) : j.finished ? (
        <div className="flex items-center gap-2 border-t border-line px-4 py-3 text-[14px]">
          <Check className="size-4 text-ok" /> Finished. {money(j.money.received)} is settled and nothing is left to do.
        </div>
      ) : null}
      <MoneyStrip j={j} />
    </section>
  );
}

function Track({ steps }: { steps: JourneyStep[] }) {
  return (
    <ol className="grid grid-cols-1 gap-y-0 px-4 py-4 sm:auto-cols-fr sm:grid-flow-col">
      {steps.map((s, i) => (
        <li key={s.key} data-state={s.state} className="relative flex gap-3 pb-3 last:pb-0 sm:block sm:pr-3 sm:pb-0">
          {i < steps.length - 1 ? (
            <span aria-hidden className={clsx("absolute top-5 bottom-0 left-[9px] w-px sm:top-[9px] sm:right-1 sm:bottom-auto sm:left-7 sm:h-px sm:w-auto", s.state === "done" || s.state === "skipped" ? "bg-accent/40" : "bg-line-strong")} />
          ) : null}
          <span
            aria-hidden
            className={clsx(
              "relative flex size-[19px] shrink-0 items-center justify-center rounded-full border text-[11px] font-medium",
              s.state === "done" && "border-accent bg-accent text-accent-fg",
              s.state === "now" && "border-accent bg-bg text-accent ring-4 ring-accent-soft",
              s.state === "todo" && "border-line-strong bg-bg text-fg-subtle",
              s.state === "skipped" && "border-line-strong bg-bg-muted text-fg-subtle",
            )}
          >
            {s.state === "done" ? <Check className="size-3" strokeWidth={3} /> : s.state === "skipped" ? <Minus className="size-3" /> : i + 1}
          </span>
          <span className="min-w-0 sm:mt-2 sm:block">
            <span className={clsx("block text-[13px] leading-[19px]", s.state === "now" ? "font-medium text-fg" : s.state === "done" ? "text-fg" : "text-fg-subtle")}>{s.label}</span>
            {s.detail ? <span className="block text-[12px] leading-4 break-words text-fg-subtle">{s.detail}</span> : null}
          </span>
        </li>
      ))}
    </ol>
  );
}

function Next({ j, kind, doc, onDone }: { j: Journey; kind: JourneyKind; doc: DocDetail; onDone: () => void }) {
  const toast = useToast();
  const { can } = useSession();
  const [busy, setBusy] = useState(false);
  const [sheet, setSheet] = useState<null | "deliver" | "invoice" | "einvoice" | "pay" | "import">(null);
  const n = j.next;
  const accounts = useApi(n?.action === "collect" && can(CAN_IMPORT_STATEMENT) ? listBankAccounts : null, [n?.action]);
  if (!n) return null;

  const run = async (what: string, fn: () => Promise<Parameters<typeof announce>[1]>, done: string) => {
    setBusy(true);
    try {
      announce(toast, await fn(), done);
      onDone();
    } catch (e) {
      toast.error(`Couldn't ${what}`, e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setBusy(false);
    }
  };

  const link = "inline-flex h-9 shrink-0 items-center justify-center gap-1.5 rounded-md bg-accent px-3.5 text-[14px] font-medium whitespace-nowrap text-accent-fg hover:bg-accent-hover";
  const need = NEEDS[n.action];
  const label = BUTTON[n.action];
  const inv = j.invoices.find((i) => i.id === n.invoice_id);
  // The goods and the bill are made from the order, so an invoice page sends you there.
  const fromOrder = (n.action === "deliver" || n.action === "invoice") && kind !== "sales_orders";

  let action: ReactNode = null;
  if (need && !can(need)) {
    action = <span className="text-[13px] text-fg-subtle">A colleague with the right role does this step.</span>;
  } else if (n.action === "approve" || n.action === "approve_payment") {
    action = (
      <Link href={`/?item=${n.inbox_item_id}`} className={link} data-tour-for={n.action}>
        {label} <ArrowRight className="size-3.5" />
      </Link>
    );
  } else if (n.action === "fix_einvoice") {
    action = (
      <Link href={`/gst/einvoices/${n.invoice_id}`} className={link}>
        {label} <ArrowRight className="size-3.5" />
      </Link>
    );
  } else if (fromOrder && j.order) {
    action = (
      <Link href={`/sales/sales_orders/${j.order.id}`} className={link}>
        Open the order <ArrowRight className="size-3.5" />
      </Link>
    );
  } else if (n.action === "collect") {
    action = (
      <div className="flex flex-wrap gap-2">
        {can("o2c.record_payment") ? <Button onClick={() => setSheet("pay")}>Enter it yourself</Button> : null}
        {can(CAN_IMPORT_STATEMENT) ? <Button onClick={() => setSheet("import")}>Upload bank statement</Button> : null}
      </div>
    );
  } else {
    const press = () => {
      if (n.action === "confirm" && j.order) void run("confirm the order", () => submitSalesOrder(j.order!.id), `Order ${j.order.number} confirmed`);
      else if (n.action === "post_invoice" && n.invoice_id) void run("finish the invoice", () => submitInvoice(n.invoice_id!), "Invoice finished");
      else if (n.action === "deliver") setSheet("deliver");
      else if (n.action === "invoice") setSheet("invoice");
      else if (n.action === "einvoice") setSheet("einvoice");
    };
    action = (
      <Button variant="primary" loading={busy} onClick={press} data-tour-for={n.action}>
        {label}
      </Button>
    );
  }

  return (
    <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 border-t border-line bg-accent-soft px-4 py-3.5">
      <div className="min-w-0 flex-1 basis-[280px]">
        <div className="text-[14px] font-medium">
          <span className="font-normal text-fg-muted">Next: </span>
          {n.title}
        </div>
        <p className={clsx("mt-0.5 max-w-[70ch] text-[13px]", n.short?.length || n.overdue ? "text-warn" : "text-fg-muted")}>{n.why}</p>
        {n.report_by ? <p className="mt-0.5 text-[12px] text-fg-subtle">Due on the portal by {date(n.report_by)}</p> : null}
      </div>
      {action}
      {kind === "sales_orders" ? (
        <>
          <CreateDeliverySheet open={sheet === "deliver"} onClose={() => setSheet(null)} order={doc} onDone={onDone} />
          <CreateInvoiceSheet open={sheet === "invoice"} onClose={() => setSheet(null)} order={doc} />
        </>
      ) : null}
      {inv ? (
        <ReportIrnSheet
          open={sheet === "einvoice"}
          onClose={() => setSheet(null)}
          invoice={{ invoice_id: inv.id, number: inv.number, customer: j.customer.name, grand_total: inv.grand_total, date: inv.date, report_by: n.report_by }}
          mode={n.sandbox ? "sandbox" : "live"}
          onDone={onDone}
        />
      ) : null}
      <RecordPaymentSheet open={sheet === "pay"} onClose={() => setSheet(null)} onRecorded={onDone} customerId={j.customer.id} invoiceId={n.invoice_id} amountDue={inv?.outstanding} />
      <ImportStatementSheet open={sheet === "import"} onClose={() => setSheet(null)} accounts={accounts.data ?? []} onDone={onDone} />
    </div>
  );
}

/** What the order has done to the business so far, in four figures. */
export function MoneyStrip({ j, className }: { j: Journey; className?: string }) {
  const m = j.money;
  if (!(toNumber(m.goods_cost) || toNumber(m.sales))) return null;
  const cells: [string, string, string?][] = [
    ["Goods cost you", money(m.goods_cost)],
    ["Sale before GST", toNumber(m.sales) ? money(m.sales) : "Not billed yet"],
    ["GST you collect", toNumber(m.gst) ? money(m.gst) : "—"],
    [toNumber(m.profit) < 0 ? "Loss so far" : "Profit", money(Math.abs(toNumber(m.profit))), toNumber(m.profit) < 0 ? "text-danger" : undefined],
  ];
  return (
    <div className={clsx("border-t border-line px-4 py-3", className)}>
      <dl className="grid grid-cols-2 gap-x-6 gap-y-2 sm:grid-cols-4">
        {cells.map(([k, v, tone]) => (
          <div key={k}>
            <dt className="text-[12px] text-fg-subtle">{k}</dt>
            <dd className={clsx("text-[14px] tabular-nums", tone)}>{v}</dd>
          </div>
        ))}
      </dl>
      {m.cost_before_sale ? <p className="mt-2 text-[12px] text-fg-muted">It shows a loss only until you bill: the goods are counted when they leave, the sale when the invoice is made.</p> : null}
    </div>
  );
}
