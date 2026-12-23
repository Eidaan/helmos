"use client";

import { ArrowRight, Check, Mail, Route, X } from "lucide-react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ApiError, getDoc, importBankStatement, INBOX_CHANGED, runAgent } from "@/lib/api";
import { isoDay, money, toNumber } from "@/lib/format";
import { useJourney } from "@/lib/journey";
import { useSession } from "@/lib/session";
import type { Journey, JourneyAction } from "@/lib/types";
import { readOrderEmail, SAMPLE_EMAIL } from "./email-order";
import { useToast } from "./toast";
import { Button } from "./ui";

/*
  The guided tour: one practice order in the made-up company, from Mansi's email to her money in
  the bank. It keeps only the order's id. What to do next is read from the order itself, so the
  tour never says a step is done when it isn't, and doing a step any other way moves it on too.
*/

const KEY = "helmos.tour";
interface Saved {
  company: string;
  /** offered: the invitation shows. on: running. off: put away, with its place kept. */
  mode: "offered" | "on" | "off";
  orderId: string | null;
}

interface TourCtx {
  available: boolean;
  shown: boolean;
  /** An order is on its way, so the tour carries on instead of beginning. */
  started: boolean;
  start: () => void;
  saved: Saved | null;
  update: (p: Partial<Saved>) => void;
}
const Ctx = createContext<TourCtx>({ available: false, shown: false, started: false, start: () => {}, saved: null, update: () => {} });
export const useTour = () => useContext(Ctx);

function load(company: string): Saved {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) || "null") as Saved | null;
    if (v && v.company === company) return v;
  } catch {
    // a damaged note is the same as none
  }
  return { company, mode: "offered", orderId: null };
}

export function TourProvider({ children }: { children: ReactNode }) {
  const { me, can } = useSession();
  const available = !!me.demo && can("agents.run") && can("o2c.submit_invoice") && can("conn.import_bank_statement");
  const [saved, setSaved] = useState<Saved | null>(null);

  // The demo company is made again each day under a new id, so yesterday's order is forgotten.
  useEffect(() => setSaved(available ? load(me.company.id) : null), [available, me.company.id]);
  const update = useCallback((patch: Partial<Saved>) => {
    setSaved((cur) => {
      if (!cur) return cur;
      const next = { ...cur, ...patch };
      localStorage.setItem(KEY, JSON.stringify(next));
      return next;
    });
  }, []);

  const value = useMemo(() => ({ available, shown: !!saved && saved.mode !== "off", started: !!saved?.orderId, start: () => update({ mode: "on" }), saved, update }), [available, saved, update]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

/** The band above every page that says what to do now. A new order starts it afresh. */
export function TourStrip() {
  const { saved, update } = useTour();
  if (!saved || saved.mode === "off") return null;
  return <Strip key={saved.orderId ?? "new"} saved={saved} update={update} />;
}

const TOTAL = 7;

interface Say {
  n: number;
  title: string;
  text: string;
  /** Said once the person is on the right screen, in place of `text`. */
  here?: string;
}

function say(j: Journey, action: JourneyAction): Say {
  const who = j.customer.name;
  switch (action) {
    case "approve":
    case "confirm":
      return {
        n: 2,
        title: "Check the order and approve it",
        text: `Helmos turned the email into an order. Nothing is promised to ${who} until a person says yes.`,
        here: "Compare the order with the email below, then press Approve at the bottom of the page.",
      };
    case "deliver":
      return { n: 3, title: "Send the goods", text: "The order is agreed, so the tea can go out.", here: "Press Send the goods. The quantities are already filled in." };
    case "invoice":
    case "post_invoice":
      return {
        n: 4,
        title: "Make the GST invoice",
        text: `The tea has left your stock. It cost you ${money(j.money.goods_cost)}, so profit dips until you bill.`,
        here: `The tea has left your stock and cost you ${money(j.money.goods_cost)}. Now make the bill ${who} will pay.`,
      };
    case "einvoice":
    case "fix_einvoice":
      return {
        n: 5,
        title: "Get the e-invoice number",
        text: `You billed ${money(j.money.billed)}: ${money(j.money.sales)} is your sale, and ${money(j.money.gst)} is GST you pass on to the government.`,
        here: "Bills to a business with a GST number are sent to the government's portal. This one is a test portal, so nothing leaves Helmos.",
      };
    case "collect":
      return {
        n: 6,
        title: "Mansi pays",
        text: "In real life you would wait for the money, then upload your bank statement. Here you can put her payment into a practice statement.",
      };
    case "approve_payment":
      return {
        n: 7,
        title: "Check the money and approve it",
        text: "Helmos found the payment in the bank statement and knows which invoice it is for.",
        here: "The bank line names the invoice and the amount is the same. Press Approve.",
      };
  }
}

function Strip({ saved, update }: { saved: Saved; update: (p: Partial<Saved>) => void }) {
  const router = useRouter();
  const pathname = usePathname();
  const openItem = useSearchParams().get("item");
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const on = saved.mode === "on";
  const journey = useJourney("sales_orders", on ? saved.orderId : null);
  const j = saved.orderId ? journey.data : undefined;
  const next = j?.next ?? null;
  const box = useRef<HTMLElement>(null);

  // The order may be gone or cancelled: begin again rather than getting stuck.
  const lost = !!saved.orderId && (journey.error?.status === 404 || !!j?.cancelled);
  useEffect(() => {
    if (lost) update({ orderId: null });
  }, [lost, update]);

  // Mark the button to press (see globals.css), and give full-height pages the room left.
  const action = on ? (next?.action ?? null) : null;
  useEffect(() => {
    const root = document.documentElement;
    if (action) root.dataset.tour = action;
    return () => {
      delete root.dataset.tour;
    };
  }, [action]);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const root = document.documentElement;
    const seen = new ResizeObserver(() => root.style.setProperty("--tour-h", `${el.offsetHeight}px`));
    seen.observe(el);
    return () => {
      seen.disconnect();
      root.style.removeProperty("--tour-h");
    };
  }, []);

  const attempt = async (what: string, fn: () => Promise<void>) => {
    setBusy(true);
    try {
      await fn();
    } catch (e) {
      toast.error(`Couldn't ${what}`, e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setBusy(false);
    }
  };

  const readEmail = () =>
    attempt("read the email", async () => {
      const out = await readOrderEmail(SAMPLE_EMAIL);
      if (!out.order) throw new Error(out.problem ?? "No order came out of the email.");
      update({ orderId: out.order.id });
      router.push(out.inboxItemId ? `/?item=${out.inboxItemId}` : `/sales/sales_orders/${out.order.id}`);
    });

  /** A one-line statement from the practice bank, read the way an uploaded one is. */
  const pay = () =>
    attempt("add the payment", async () => {
      const invoice = j?.invoices.find((i) => toNumber(i.outstanding) > 0);
      if (!invoice || !j) return;
      const doc = await getDoc("invoices", invoice.id);
      const [y, m, d] = doc.date.split("-");
      const utr = `UTR${Math.floor(1e9 + Math.random() * 9e9)}`;
      await importBankStatement({
        filename: "practice-statement.csv",
        content: `Date,Narration,Withdrawal,Deposit\n${d}/${m}/${y},NEFT CR-${j.customer.name.toUpperCase()}-${invoice.number}-${utr},,${toNumber(invoice.outstanding).toFixed(2)}\n`,
      });
      const run = await runAgent("bank_reco", { type: "manual" });
      window.dispatchEvent(new Event(INBOX_CHANGED));
      const mine = run.decisions.filter((x) => x.command === "o2c.record_payment" && x.inbox_item_id);
      if (!mine.length) throw new Error("The payment was added, but Helmos didn't match it to the invoice. Open Bank to see it.");
      journey.reload();
    });

  const shell = (body: ReactNode, n?: number) => (
    <aside ref={box} aria-label="Guided tour" className="relative border-b border-line bg-accent-soft print:hidden">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-3 px-4 py-3 md:px-8">
        {n ? (
          <div className="flex items-center gap-1" aria-hidden>
            {Array.from({ length: TOTAL }).map((_, i) => (
              <span key={i} className={i + 1 < n ? "size-1.5 rounded-full bg-accent" : i + 1 === n ? "h-1.5 w-4 rounded-full bg-accent" : "size-1.5 rounded-full bg-line-strong"} />
            ))}
          </div>
        ) : null}
        {body}
        <button onClick={() => update({ mode: "off" })} className="absolute right-3 rounded p-1 text-fg-subtle hover:bg-bg-hover hover:text-fg md:static" aria-label="Put the tour away">
          <X className="size-4" />
        </button>
      </div>
    </aside>
  );
  const words = (title: string, text: string, n?: number) => (
    <div className="min-w-0 flex-1 basis-[260px] pr-8 md:pr-0" aria-live="polite">
      <div className="text-[14px] font-medium">
        {n ? (
          <span className="font-normal text-fg-muted">
            Step {n} of {TOTAL}:{" "}
          </span>
        ) : null}
        {title}
      </div>
      <p className="mt-0.5 max-w-[78ch] text-[13px] text-fg-muted">{text}</p>
    </div>
  );

  if (!on) {
    return shell(
      <>
        {words("New here? Follow one order to its payment", "Mansi orders tea by email. In 7 short steps you approve it, send it, bill it and get paid. It is a practice company, so nothing you press is real.")}
        <Button variant="primary" onClick={() => update({ mode: "on" })}>
          <Route className="size-3.5" /> {saved.orderId ? "Carry on" : "Start the tour"}
        </Button>
      </>,
    );
  }

  if (!saved.orderId) {
    return shell(
      <>
        {words("Mansi sends an order", `She writes: “${SAMPLE_EMAIL.text.split("\n\n")[1]}” Helmos reads the email and prepares the order.`, 1)}
        <Button variant="primary" loading={busy} onClick={readEmail}>
          <Mail className="size-3.5" /> Read her email
        </Button>
      </>,
      1,
    );
  }

  if (!j) return shell(words(journey.error ? "The tour can't reach the server" : "One moment", journey.error?.friendly ?? "Looking up your order."));

  if (j.finished) {
    const month = isoDay().slice(0, 7);
    return shell(
      <>
        <Check className="size-5 shrink-0 text-ok" />
        {words(
          "Done: from her email to money in the bank",
          `Mansi paid ${money(j.money.received)}. ${money(j.money.gst)} of it is GST you owe the government. The tea cost you ${money(j.money.goods_cost)}, so you earned ${money(j.money.profit)}. Stock, GST and accounts were updated as you went.`,
        )}
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => update({ orderId: null })}>Do another</Button>
          <Button
            variant="primary"
            onClick={() => {
              update({ mode: "off", orderId: null });
              router.push(`/books?tab=statements&month=${month}`);
            }}
          >
            See this month&apos;s profit <ArrowRight className="size-3.5" />
          </Button>
        </div>
      </>,
    );
  }

  if (!next) return shell(words("This order has nothing left to do", "Start another to see the whole way again."));

  const s = say(j, next.action);
  const item = next.inbox_item_id;
  const target = item ? `/?item=${item}` : `/sales/sales_orders/${saved.orderId}`;
  const invoicePage = j.invoices.some((i) => pathname === `/sales/invoices/${i.id}`);
  const here = item ? pathname === "/" && openItem === item : pathname === `/sales/sales_orders/${saved.orderId}` || (invoicePage && next.action !== "deliver" && next.action !== "invoice");
  return shell(
    <>
      {words(s.title, here && s.here ? s.here : s.text, s.n)}
      {next.action === "collect" ? (
        <Button variant="primary" loading={busy} onClick={pay}>
          Put {money(j.money.owed)} in the bank
        </Button>
      ) : here ? null : (
        <Button variant="primary" onClick={() => router.push(target)}>
          Take me there <ArrowRight className="size-3.5" />
        </Button>
      )}
    </>,
    s.n,
  );
}
