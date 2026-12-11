"use client";

import { useEffect, useState } from "react";
import { ApiError, cancelStockEntry } from "@/lib/api";
import { money, toNumber } from "@/lib/format";
import type { StockEntryDetail } from "@/lib/types";
import { reportOutcome } from "./books";
import { Note } from "./books-actions";
import { entryKindLabel } from "./stock";
import { useToast } from "./toast";
import { Button, Field, InlineError, Sheet } from "./ui";

/* ------------------------------------------------------------------ cancel a stock entry */

export function CancelStockEntrySheet({ open, onClose, entry, onDone }: { open: boolean; onClose: () => void; entry: StockEntryDetail; onDone?: () => void }) {
  const toast = useToast();
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldError, setFieldError] = useState<string | undefined>();

  useEffect(() => {
    if (!open) return;
    setReason("");
    setBusy(false);
    setError(null);
    setFieldError(undefined);
  }, [open]);

  const submitted = entry.status === "submitted";
  const label = entryKindLabel(entry.kind, entry.purpose);
  const ok = reason.trim().length >= 3;

  const submit = async () => {
    setBusy(true);
    setError(null);
    setFieldError(undefined);
    try {
      const out = await cancelStockEntry({ entry_id: entry.id, reason: reason.trim() });
      onDone?.();
      reportOutcome(toast, out, {
        title: `${label} ${entry.number} cancelled`,
        body: submitted ? "The stock movement and its ledger posting were reversed." : undefined,
      });
      onClose();
    } catch (e) {
      if (e instanceof ApiError) {
        setFieldError(e.fieldErrors.reason);
        setError(e.friendly);
      } else setError(String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Cancel ${entry.number}`}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Keep it
          </Button>
          <Button variant="danger" loading={busy} disabled={!ok} onClick={submit}>
            Cancel entry
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          {submitted ? (
            <>
              Helmos reverses the stock movement
              {toNumber(entry.value) !== 0 ? (
                <>
                  {" "}
                  and the <span className="num text-fg">{money(Math.abs(toNumber(entry.value)))}</span> posted to the books
                </>
              ) : null}
              . The entry stays on record, marked as cancelled.
            </>
          ) : (
            "This draft has not moved any stock. Cancelling keeps it on record, marked as cancelled."
          )}
        </p>
        <Field label="Reason" required error={fieldError}>
          <input className="input" maxLength={500} placeholder="Received against the wrong warehouse" value={reason} onChange={(e) => setReason(e.target.value)} aria-invalid={!!fieldError} />
        </Field>
        {submitted ? <Note>A submitted entry can be cancelled only while nothing else has moved the same items since. Otherwise, post a correcting entry.</Note> : null}
        <InlineError>{error}</InlineError>
      </div>
    </Sheet>
  );
}
