"use client";

import { useEffect, useState } from "react";
import { acceptRisk, addMember, removeMember, revokeAcceptance, setRoles, signOutMember } from "@/lib/api";
import { addDays, date, isoDay } from "@/lib/format";
import type { AccessAgent, AccessPerson, AccessReview, SodClash } from "@/lib/types";
import { reportOutcome } from "./books";
import { Footer, useSubmit } from "./make-actions";
import { useToast } from "./toast";
import { Field, InlineError, Sheet } from "./ui";

const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

function RolePicker({ roles, value, onChange }: { roles: AccessReview["roles"]; value: string[]; onChange: (v: string[]) => void }) {
  return (
    <div className="space-y-1.5">
      {roles.map((r) => (
        <label key={r.key} className="flex cursor-pointer items-start gap-2 rounded-md border border-line px-3 py-2 text-[13px] hover:bg-bg-subtle">
          <input
            type="checkbox"
            className="mt-0.5"
            checked={value.includes(r.key)}
            onChange={(e) => onChange(e.target.checked ? [...value, r.key] : value.filter((k) => k !== r.key))}
          />
          <span>
            <span className="font-medium">{r.key.replace(/_/g, " ")}</span>
            <span className="block text-[12px] text-fg-subtle">{r.description}</span>
            {r.conflicts.length ? <span className="block text-[12px] text-warn">Clashes on its own: {r.conflicts.join(", ")}</span> : null}
          </span>
        </label>
      ))}
    </div>
  );
}

export function AddMemberSheet({ open, onClose, review, onDone }: { open: boolean; onClose: () => void; review: AccessReview; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [email, setEmail] = useState("");
  const [roles, setRolesIn] = useState<string[]>([]);
  const [reason, setReason] = useState("");
  useEffect(() => {
    if (!open) return;
    setEmail("");
    setRolesIn([]);
    setReason("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  const why = !EMAIL_RE.test(email.trim()) ? "Enter their email" : !roles.length ? "Pick at least one role" : reason.trim().length < 3 ? "Say why they need access" : null;
  const submit = () =>
    s.run(async () => {
      const out = await addMember({ email: email.trim(), roles, reason: reason.trim() });
      onDone?.();
      reportOutcome(toast, out, { title: `${out.result?.name ?? email} can now sign in to this company`, body: roles.join(", ") });
      onClose();
    });
  return (
    <Sheet open={open} onClose={onClose} title="Give someone access" footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Give access" />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">They need a Helmos account first; ask them to sign up, then add them here. Adding an admin, or roles whose duties clash, waits for a finance head.</p>
        <Field label="Email" required error={s.errors.email}>
          <input className="input" type="email" maxLength={320} value={email} onChange={(e) => setEmail(e.target.value)} />
        </Field>
        <Field label="Roles" required error={s.errors.roles}>
          <RolePicker roles={review.roles} value={roles} onChange={setRolesIn} />
        </Field>
        <Field label="Why" required error={s.errors.reason}>
          <input className="input" maxLength={500} placeholder="Joins accounts as an assistant" value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

export function RolesSheet({ open, onClose, review, person, onDone }: { open: boolean; onClose: () => void; review: AccessReview; person: AccessPerson | null; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [roles, setRolesIn] = useState<string[]>([]);
  const [reason, setReason] = useState("");
  useEffect(() => {
    if (!open || !person) return;
    setRolesIn(person.roles);
    setReason("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, person]);
  if (!person) return null;
  const same = [...roles].sort().join() === [...person.roles].sort().join();
  const why = !roles.length ? "Pick at least one role" : same ? "Change at least one role" : reason.trim().length < 3 ? "Say why" : null;
  const submit = () =>
    s.run(async () => {
      const out = await setRoles({ user_id: person.id, roles, reason: reason.trim() });
      onDone?.();
      const clashes = out.result?.new_conflicts ?? [];
      reportOutcome(toast, out, { title: `${person.name} is now ${roles.join(", ")}`, body: clashes.length ? `New clash: ${clashes.join(", ")}` : undefined });
      onClose();
    });
  return (
    <Sheet open={open} onClose={onClose} title={`Roles: ${person.name}`} footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Save roles" />}>
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">Takes effect the next time they load a page. Making someone admin, or giving duties that clash, waits for a finance head.</p>
        <RolePicker roles={review.roles} value={roles} onChange={setRolesIn} />
        <Field label="Why" required error={s.errors.reason}>
          <input className="input" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

export function RemoveMemberSheet({ open, onClose, person, onDone }: { open: boolean; onClose: () => void; person: AccessPerson | null; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [reason, setReason] = useState("");
  useEffect(() => {
    if (!open) return;
    setReason("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  if (!person) return null;
  const submit = () =>
    s.run(async () => {
      const out = await removeMember({ user_id: person.id, reason: reason.trim() });
      onDone?.();
      reportOutcome(toast, out, { title: `${person.name} no longer has access`, body: "Their history stays in the audit trail." });
      onClose();
    });
  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Remove ${person.name}`}
      footer={<Footer why={reason.trim().length < 3 ? "Say why" : null} onClose={onClose} busy={s.busy} onSubmit={submit} label="Remove access" variant="danger" />}
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">They can no longer sign in to this company. What they did stays in the audit trail, and any risks accepted for them lapse.</p>
        <Field label="Why" required error={s.errors.reason}>
          <input className="input" maxLength={500} placeholder="Left the company" value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

export function SignOutMemberSheet({ open, onClose, person, onDone }: { open: boolean; onClose: () => void; person: AccessPerson | null; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [reason, setReason] = useState("");
  useEffect(() => {
    if (!open) return;
    setReason("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  if (!person) return null;
  const submit = () =>
    s.run(async () => {
      const out = await signOutMember({ user_id: person.id, reason: reason.trim() });
      onDone?.();
      reportOutcome(toast, out, { title: `${person.name} is signed out on every device`, body: "They can sign in again with their password." });
      onClose();
    });
  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={`Sign out ${person.name}`}
      footer={<Footer why={reason.trim().length < 3 ? "Say why" : null} onClose={onClose} busy={s.busy} onSubmit={submit} label="Sign out everywhere" />}
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">For a lost phone or laptop. It signs them out on every device now and doesn&apos;t change what they may do.</p>
        <Field label="Why" required error={s.errors.reason}>
          <input className="input" maxLength={500} placeholder="Lost a phone" value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

export function AcceptRiskSheet({
  open,
  onClose,
  subject,
  clash,
  reviewDays,
  onDone,
}: {
  open: boolean;
  onClose: () => void;
  subject: AccessPerson | AccessAgent | null;
  clash: SodClash | null;
  reviewDays: number;
  onDone?: () => void;
}) {
  const toast = useToast();
  const s = useSubmit();
  const [mitigation, setMitigation] = useState("");
  const [review, setReview] = useState("");
  const latest = addDays(isoDay(), reviewDays);
  useEffect(() => {
    if (!open) return;
    setMitigation("");
    setReview(addDays(isoDay(), Math.min(90, reviewDays)));
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  if (!subject || !clash) return null;
  const why = mitigation.trim().length < 10 ? "Describe the control that covers it" : !review || review <= isoDay() ? "Pick a review date ahead" : review > latest ? `Review within ${reviewDays} days` : null;
  const submit = () =>
    s.run(async () => {
      const out = await acceptRisk({ subject: subject.subject, rule_id: clash.rule_id, mitigation: mitigation.trim(), review_by: review });
      onDone?.();
      reportOutcome(toast, out, { title: `${clash.name} accepted for ${subject.name}`, body: `To be reviewed by ${date(review)}.` });
      onClose();
    });
  return (
    <Sheet open={open} onClose={onClose} title="Accept a duty clash" width="max-w-xl" footer={<Footer why={why} onClose={onClose} busy={s.busy} onSubmit={submit} label="Accept with this control" />}>
      <div className="space-y-4">
        <div className="rounded-md border border-line bg-bg-subtle px-3 py-2 text-[13px]">
          <div className="font-medium">
            {subject.name}: {clash.name}
          </div>
          <div className="mt-1 text-fg-muted">{clash.why}</div>
          <div className="mt-2 grid gap-1 text-[12px] text-fg-subtle sm:grid-cols-2">
            <span>
              {clash.left_label}: <span className="font-mono">{clash.left.join(", ")}</span>
            </span>
            <span>
              {clash.right_label}: <span className="font-mono">{clash.right.join(", ")}</span>
            </span>
          </div>
        </div>
        <p className="text-[13px] text-fg-muted">When a small team can&apos;t split these duties, say what catches a mistake or misuse instead. The clash stays listed as accepted and comes back for review.</p>
        <Field label="Mitigating control" required error={s.errors.mitigation}>
          <textarea
            className="input min-h-[84px]"
            maxLength={1000}
            placeholder="A second person checks every supplier bank change against a call to the supplier before payment."
            value={mitigation}
            onChange={(e) => setMitigation(e.target.value)}
          />
        </Field>
        <Field label="Review by" required error={s.errors.review_by}>
          <input className="input sm:w-[180px]" type="date" min={addDays(isoDay(), 1)} max={latest} value={review} onChange={(e) => setReview(e.target.value)} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}

export function RevokeAcceptanceSheet({ open, onClose, clash, name, onDone }: { open: boolean; onClose: () => void; clash: SodClash | null; name: string; onDone?: () => void }) {
  const toast = useToast();
  const s = useSubmit();
  const [reason, setReason] = useState("");
  useEffect(() => {
    if (!open) return;
    setReason("");
    s.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  if (!clash?.accepted) return null;
  const acc = clash.accepted;
  const submit = () =>
    s.run(async () => {
      const out = await revokeAcceptance({ acceptance_id: acc.id, reason: reason.trim() });
      onDone?.();
      reportOutcome(toast, out, { title: `${clash.name} is open again for ${name}` });
      onClose();
    });
  return (
    <Sheet
      open={open}
      onClose={onClose}
      title="Withdraw an accepted clash"
      footer={<Footer why={reason.trim().length < 3 ? "Say why" : null} onClose={onClose} busy={s.busy} onSubmit={submit} label="Withdraw" variant="danger" />}
    >
      <div className="space-y-4">
        <p className="text-[13px] text-fg-muted">
          {name}: {clash.name}. The clash goes back to open until their roles change or it is accepted again.
        </p>
        <Field label="Why" required error={s.errors.reason}>
          <input className="input" maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
        <InlineError>{s.formError}</InlineError>
      </div>
    </Sheet>
  );
}
