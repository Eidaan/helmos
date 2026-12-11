import clsx from "clsx";
import { Check, CircleDot, Flag } from "lucide-react";

/*
  A still of the Agent Inbox, built from the same parts as the real one: the list on the left,
  the proposal set as a voucher on the right, stamped once a person approves it.
  The data is made up. The bill's arithmetic holds: 1,00,060 taxable, 18% GST split as CGST and
  SGST because the supplier and the company are both in Maharashtra.
*/

const ROWS = [
  { title: "Bill KWM/0418 from Kettle Works Manufacturing", who: "Bill intake", when: "12 min", amount: "₹1,18,070.80", meta: "96% · L1", flag: false, active: true },
  { title: "Payment run, 4 bills due by 15 Dec", who: "Payables watch", when: "40 min", amount: "₹3,84,620.00", meta: "92% · L1", flag: false },
  { title: "MSME bill near the 45-day limit", who: "Payables watch", when: "1 h", amount: "₹42,480.00", meta: "flag", flag: true },
  { title: "Lock the November 2026 books", who: "Books watch", when: "3 h", amount: "", meta: "L1", flag: false },
];

const LINES = [
  { item: "Electric kettle 2 L", ordered: 60, received: 60, billed: 60 },
  { item: "Vacuum flask 1 L", ordered: 80, received: 80, billed: 80 },
  { item: "Steel mug", ordered: 120, received: 120, billed: 120 },
];

export function InboxPreview({ className }: { className?: string }) {
  return (
    <figure className={clsx("overflow-hidden rounded-2xl border border-line bg-bg shadow-[0_1px_2px_rgba(0,0,0,0.04),0_12px_32px_-12px_rgba(0,0,0,0.12)] dark:shadow-none", className)}>
      <figcaption className="sr-only">
        The Agent Inbox: a supplier bill drafted by the bill intake agent, matched against its purchase order and goods receipt, stamped approved by Mansi.
      </figcaption>
      <div className="flex h-11 items-center justify-between border-b border-line px-4">
        <div className="flex items-center gap-2 text-[13px]">
          <span className="font-medium">Agent Inbox</span>
          <span className="font-mono text-[12px] text-fg-subtle tabular-nums">4 open</span>
        </div>
        <div className="flex gap-1 text-[12px]">
          <span className="rounded-md bg-bg-muted px-2 py-0.5 text-fg">Mine</span>
          <span className="rounded-md px-2 py-0.5 text-fg-subtle">All</span>
        </div>
      </div>

      <div className="grid lg:grid-cols-[232px_minmax(0,1fr)]">
        <ul className="hidden border-r border-line lg:block" aria-hidden>
          {ROWS.map((r) => (
            <li key={r.title} className={clsx("relative flex gap-2.5 border-b border-line py-3 pr-3 pl-4", r.active && "bg-bg-muted")}>
              {r.active ? <span className="absolute inset-y-0 left-0 w-[5px] border-x-2 border-rule" /> : null}
              {r.flag ? <Flag strokeWidth={1.5} className="mt-0.5 size-3.5 shrink-0 text-warn" /> : <CircleDot strokeWidth={1.5} className="mt-0.5 size-3.5 shrink-0 text-fg-subtle" />}
              <div className="min-w-0 flex-1">
                <div className="truncate text-[13px] leading-[18px] text-fg">{r.title}</div>
                <div className="mt-1 flex items-center justify-between gap-2 text-[11px] text-fg-subtle">
                  <span className="truncate">
                    {r.who} · {r.when}
                  </span>
                  <span className="shrink-0 font-mono tabular-nums">{r.amount || r.meta}</span>
                </div>
              </div>
            </li>
          ))}
        </ul>

        <div className="bg-bg-subtle p-3 sm:p-5">
          <Voucher />
        </div>
      </div>
    </figure>
  );
}

function Voucher() {
  return (
    <article className="voucher relative overflow-hidden rounded-xl border border-line" aria-hidden>
      <span className="absolute inset-y-0 left-5 w-[5px] border-x border-rule/70 sm:left-6" />
      <div className="py-4 pr-4 pl-10 sm:py-5 sm:pr-5 sm:pl-12">
        <div className="flex items-center justify-between gap-3 font-mono text-[11px] text-fg-subtle">
          <span>Proposal No. 7f3a91c2</span>
          <span>9 Dec 2026, 10:42</span>
        </div>
        <h3 className="mt-3 max-w-[30ch] text-[16px] leading-[22px] font-medium text-pretty sm:text-[17px] sm:leading-6">
          Submit bill KWM/0418 from Kettle Works Manufacturing
        </h3>
        <p className="mt-1.5 max-w-[46ch] text-[13px] leading-[18px] text-fg-muted">Matched to order PO-0042 and receipt GRN-0117. Quantities, rates and the 18% GST rate agree.</p>

        <div className="mt-4 text-[11px] text-fg-subtle">Amount</div>
        <div className="mt-1 font-mono text-[26px] leading-none tabular-nums sm:text-[28px]">₹1,18,070.80</div>

        <table className="mt-4 w-full border-t border-paper-line text-[12px]">
          <thead>
            <tr className="h-7 border-b border-paper-line text-fg-subtle">
              <th className="text-left font-normal">Item</th>
              <th className="w-12 text-right font-normal">Order</th>
              <th className="w-14 text-right font-normal">Receipt</th>
              <th className="w-10 text-right font-normal">Bill</th>
              <th className="w-6" />
            </tr>
          </thead>
          <tbody className="font-mono tabular-nums">
            {LINES.map((l) => (
              <tr key={l.item} className="h-8 border-b border-paper-line">
                <td className="max-w-0 truncate pr-2 font-sans text-fg">{l.item}</td>
                <td className="text-right text-fg-muted">{l.ordered}</td>
                <td className="text-right text-fg-muted">{l.received}</td>
                <td className="text-right text-fg">{l.billed}</td>
                <td className="text-right">
                  <Check className="ml-auto size-3.5 text-ok" strokeWidth={2} />
                </td>
              </tr>
            ))}
            <tr className="h-8 border-b border-paper-line text-fg-muted">
              <td className="font-sans">CGST 9% + SGST 9%</td>
              <td colSpan={3} className="text-right">
                18,010.80
              </td>
              <td className="text-right">
                <Check className="ml-auto size-3.5 text-ok" strokeWidth={2} />
              </td>
            </tr>
          </tbody>
        </table>

        <dl className="mt-1 text-[12px]">
          <div className="flex h-8 items-center justify-between border-b border-paper-line">
            <dt className="text-fg-subtle">Confidence</dt>
            <dd className="font-mono tabular-nums">96%</dd>
          </div>
          <div className="flex h-8 items-center justify-between border-b border-paper-line">
            <dt className="text-fg-subtle">Will run</dt>
            <dd className="truncate font-mono">p2p.submit_bill</dd>
          </div>
        </dl>

        <div className="mt-5 grid grid-cols-2 gap-5 text-[11px]">
          <div>
            <div className="truncate border-b border-fg-subtle/40 pb-1 text-[13px]">Bill intake agent</div>
            <div className="mt-1 text-fg-subtle">Prepared by</div>
          </div>
          <div>
            <div className="truncate border-b border-fg-subtle/40 pb-1 text-[13px]">Mansi</div>
            <div className="mt-1 text-fg-subtle">Checked by</div>
          </div>
        </div>
      </div>

      <div
        className="pointer-events-none absolute right-4 bottom-5 rounded-md border-2 border-current px-3 py-1.5 text-center font-mono text-ok opacity-85 mix-blend-multiply anim-stamp dark:mix-blend-screen sm:right-6"
        style={{ animationDelay: "650ms", transform: "rotate(-9deg)" }}
      >
        <div className="text-[15px] leading-5 font-medium">Approved</div>
        <div className="mt-0.5 text-[10px] leading-4">9 Dec 2026</div>
      </div>
    </article>
  );
}
