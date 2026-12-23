"use client";

import { CheckCircle2, CircleAlert, Mail } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { ApiError, INBOX_CHANGED, runAgent } from "@/lib/api";
import { invalidateLookups } from "@/lib/lookups";
import { useSession } from "@/lib/session";
import type { RunResponse } from "@/lib/types";
import { Button, Field, InlineError, Sheet } from "./ui";

/** The practice email the demo company can read, from its made-up customer. */
export const SAMPLE_EMAIL = {
  from: "mansi@mansiteahouse.example",
  subject: "Order for my shop",
  text: "Hi Eidaan,\n\nPlease send 10 packs of Assam tea 500 g.\n\nThanks,\nMansi\nMansi Tea House",
};

export interface EmailOutcome {
  order: { id: string; number: string } | null;
  /** The approval or the question waiting in the Inbox. */
  inboxItemId: string | null;
  /** Why no order was made, in the agent's words. */
  problem: string | null;
}

/** What came of reading an order email: a drafted order, an item in the Inbox, or a problem. */
export function emailOutcome(run: RunResponse): EmailOutcome {
  const of = (command: string) => run.decisions.find((d) => d.command === command);
  const made = of("o2c.create_sales_order");
  const result = (made?.result as { result?: { id?: string; number?: string } } | null | undefined)?.result;
  const order = made?.decision === "executed" && result?.id ? { id: result.id, number: String(result.number ?? "") } : null;
  const waiting = run.decisions.find((d) => d.decision === "inbox") ?? run.decisions.find((d) => d.decision === "flagged");
  const flag = of("flag");
  return {
    order,
    inboxItemId: waiting?.inbox_item_id ? String(waiting.inbox_item_id) : null,
    problem: order || made?.decision === "inbox" ? null : String(flag?.reason ?? run.summary ?? "Helmos could not read an order in this email."),
  };
}

export async function readOrderEmail(mail: { from: string; subject: string; text: string }): Promise<EmailOutcome> {
  const run = await runAgent("order_intake", { type: "email", sender: mail.from, subject: mail.subject, text: mail.text });
  invalidateLookups();
  window.dispatchEvent(new Event(INBOX_CHANGED));
  return emailOutcome(run);
}

/** Paste a customer's email and let Helmos prepare the order. */
export function EmailOrderSheet({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone?: () => void }) {
  const { me } = useSession();
  const [from, setFrom] = useState("");
  const [subject, setSubject] = useState("");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [out, setOut] = useState<EmailOutcome | null>(null);

  useEffect(() => {
    if (!open) return;
    setFrom("");
    setSubject("");
    setText("");
    setError(null);
    setOut(null);
  }, [open]);

  const submit = async () => {
    if (!from.trim() || !text.trim()) {
      setError("Fill in who sent it and what they wrote.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      setOut(await readOrderEmail({ from: from.trim(), subject: subject.trim(), text }));
      onDone?.();
    } catch (e) {
      setError(e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setBusy(false);
    }
  };

  const link = "inline-flex h-9 items-center justify-center rounded-md bg-accent px-3.5 text-[14px] font-medium text-accent-fg hover:bg-accent-hover";
  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="Order from an email"
      footer={
        out ? (
          <>
            <Button variant="ghost" onClick={onClose}>
              Close
            </Button>
            {out.inboxItemId ? (
              <Link href={`/?item=${out.inboxItemId}`} className={link}>
                {out.problem ? "Open it in the Inbox" : "Check and approve"}
              </Link>
            ) : out.order ? (
              <Link href={`/sales/sales_orders/${out.order.id}`} className={link}>
                Open the order
              </Link>
            ) : null}
          </>
        ) : (
          <>
            <Button variant="ghost" onClick={onClose}>
              Cancel
            </Button>
            <Button variant="primary" loading={busy} onClick={submit}>
              Read the email
            </Button>
          </>
        )
      }
    >
      {out ? (
        <div className="flex flex-col items-center gap-2 py-10 text-center">
          {out.problem ? <CircleAlert className="size-5 text-warn" /> : <CheckCircle2 className="size-5 text-ok" />}
          <div className="text-[15px] font-medium">{out.problem ? "A person has to look at this one" : out.order ? `Order ${out.order.number} is prepared` : "The order is prepared"}</div>
          <p className="max-w-[42ch] text-[13px] text-fg-muted">
            {out.problem ?? (out.inboxItemId ? "Check it against the email, then approve it. Nothing is promised to the customer until you do." : "It went through on its own, inside the limits you set.")}
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="flex items-start gap-2 rounded-md bg-bg-muted px-3 py-2.5 text-[13px] text-fg-muted">
            <Mail className="mt-0.5 size-4 shrink-0" />
            <span>Helmos isn&apos;t connected to your mailbox yet, so paste the customer&apos;s email here. It finds the customer, the products and the quantities, and prepares the order for you to approve.</span>
          </div>
          <Field label="From" required hint="The customer's email address. Helmos uses it to know who is ordering.">
            <input className="input" type="email" maxLength={320} value={from} onChange={(e) => setFrom(e.target.value)} />
          </Field>
          <Field label="Subject">
            <input className="input" maxLength={300} value={subject} onChange={(e) => setSubject(e.target.value)} />
          </Field>
          <Field label="What they wrote" required>
            <textarea className="input" rows={9} maxLength={20000} value={text} onChange={(e) => setText(e.target.value)} />
          </Field>
          {me.demo ? (
            <button
              type="button"
              className="text-[13px] font-medium text-accent hover:underline"
              onClick={() => {
                setFrom(SAMPLE_EMAIL.from);
                setSubject(SAMPLE_EMAIL.subject);
                setText(SAMPLE_EMAIL.text);
              }}
            >
              Fill in a sample email
            </button>
          ) : null}
          <InlineError>{error}</InlineError>
        </div>
      )}
    </Sheet>
  );
}
