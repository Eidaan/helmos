"use client";

import { Pencil, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { errorText, reportChange, SetupTabs } from "@/components/config";
import { useToast } from "@/components/toast";
import { Button, Card, EmptyState, ErrorState, Field, InlineError, LoadingRows, PageHeader, Sheet } from "@/components/ui";
import { getCommands, getConfig, setApprovalRule } from "@/lib/api";
import { humanize } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { ApprovalRule, CommandSpec } from "@/lib/types";

const ID_RE = /^[a-z][a-z0-9_]{2,59}$/;

export default function ApprovalRulesPage() {
  const { can } = useSession();
  const allowed = can("read:settings.config");
  const canEdit = can("setup.set_approval_rule");
  const config = useApi(allowed ? getConfig : null, [allowed]);
  const commands = useApi(allowed ? getCommands : null, [allowed]);
  const [editing, setEditing] = useState<ApprovalRule | "new" | null>(null);
  const [removing, setRemoving] = useState<string | null>(null);

  if (!allowed) {
    return (
      <div>
        <PageHeader title="Settings" />
        <EmptyState title="You don't have access to settings" hint="Ask an admin for a role that can read the company settings." />
      </div>
    );
  }

  const rules = config.data?.approvals ?? [];
  const roles = Object.keys(config.data?.roles ?? {});

  return (
    <div>
      <PageHeader title="Settings">
        <SetupTabs className="mt-4 -mb-1" />
      </PageHeader>

      <div className="space-y-6 px-5 py-6 md:px-8">
        <Card
          title="Approval matrix"
          actions={
            canEdit ? (
              <Button size="sm" onClick={() => setEditing("new")} disabled={!config.data}>
                <Plus className="size-3.5" /> Add rule
              </Button>
            ) : null
          }
        >
          {config.loading && !config.data ? (
            <LoadingRows rows={5} />
          ) : config.error ? (
            <ErrorState error={config.error} onRetry={config.reload} compact />
          ) : !rules.length ? (
            <EmptyState title="No approval rules" hint="Without rules, people with the right permission act on their own and agents follow their autonomy." />
          ) : (
            <div className="overflow-x-auto">
              <table className="table">
                <thead>
                  <tr>
                    <th>Rule</th>
                    <th>Command</th>
                    <th>When</th>
                    <th>Approved by</th>
                    <th>Message</th>
                    {canEdit ? <th className="num" /> : null}
                  </tr>
                </thead>
                <tbody>
                  {rules.map((r) => (
                    <RuleRow
                      key={r.id}
                      rule={r}
                      canEdit={canEdit}
                      removing={removing === r.id}
                      onEdit={() => setEditing(r)}
                      onRemove={() => setRemoving(r.id)}
                      onCancel={() => setRemoving(null)}
                      onRemoved={() => {
                        setRemoving(null);
                        config.reload();
                      }}
                    />
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Card>
        <p className="text-[13px] text-fg-muted">
          Conditions read the command&apos;s input, for example <code className="font-mono text-[12px]">grand_total &gt; 300000</code> or{" "}
          <code className="font-mono text-[12px]">credit_exceeded</code>. Rules apply to people and agents alike.
        </p>
      </div>

      <RuleSheet
        open={editing !== null}
        rule={editing === "new" ? null : editing}
        taken={rules.map((r) => r.id)}
        roles={roles}
        commands={commands.data ?? []}
        onClose={() => setEditing(null)}
        onDone={() => {
          setEditing(null);
          config.reload();
        }}
      />
    </div>
  );
}

function RuleRow({
  rule,
  canEdit,
  removing,
  onEdit,
  onRemove,
  onCancel,
  onRemoved,
}: {
  rule: ApprovalRule;
  canEdit: boolean;
  removing: boolean;
  onEdit: () => void;
  onRemove: () => void;
  onCancel: () => void;
  onRemoved: () => void;
}) {
  const toast = useToast();
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const remove = async () => {
    setBusy(true);
    setError(null);
    try {
      const out = await setApprovalRule({ remove: rule.id, reason: reason.trim() });
      reportChange(toast, out, { title: `Removed rule ${rule.id}`, body: "Recorded in the audit trail." });
      setReason("");
      onRemoved();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <tr>
        <td className="align-top font-mono text-[12px]">{rule.id}</td>
        <td className="align-top">
          <code className="font-mono text-[12px]">{rule.command}</code>
        </td>
        <td className="align-top">
          <code className="font-mono text-[12px]">{rule.when}</code>
        </td>
        <td className="align-top">
          {rule.require_roles.map((r) => humanize(r)).join(" or ")}
          {rule.count > 1 ? <span className="text-fg-subtle"> · {rule.count} people</span> : null}
        </td>
        <td className="max-w-[320px] align-top text-fg-muted">{rule.message || "—"}</td>
        {canEdit ? (
          <td className="num align-top whitespace-nowrap">
            {rule.locked ? (
              <span className="text-[12px] text-fg-subtle">Always on</span>
            ) : (
              <>
                <Button size="sm" variant="ghost" onClick={onEdit} aria-label={`Edit ${rule.id}`}>
                  <Pencil className="size-3.5" />
                </Button>
                <Button size="sm" variant="ghost" onClick={onRemove} aria-label={`Remove ${rule.id}`} disabled={removing}>
                  <Trash2 className="size-3.5" />
                </Button>
              </>
            )}
          </td>
        ) : null}
      </tr>
      {removing ? (
        <tr>
          <td colSpan={6} className="bg-bg-subtle">
            <div className="flex flex-wrap items-end gap-2 py-1">
              <span className="w-full text-[13px]">Remove {rule.id}? Commands it covers will no longer wait for this approval.{rule.protected ? " It guards payments or access, so a finance head has to agree first." : ""}</span>
              <label className="block min-w-[240px] flex-1">
                <span className="mb-1 block text-[12px] text-fg-subtle">Reason (goes in the audit trail)</span>
                <input className="input" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} autoFocus />
              </label>
              <Button variant="danger" loading={busy} disabled={reason.trim().length < 3} onClick={remove}>
                Remove rule
              </Button>
              <Button variant="ghost" onClick={onCancel} disabled={busy}>
                Cancel
              </Button>
            </div>
            {error ? (
              <div className="pb-1">
                <InlineError>{error}</InlineError>
              </div>
            ) : null}
          </td>
        </tr>
      ) : null}
    </>
  );
}

function RuleSheet({
  open,
  rule,
  taken,
  roles,
  commands,
  onClose,
  onDone,
}: {
  open: boolean;
  rule: ApprovalRule | null;
  taken: string[];
  roles: string[];
  commands: CommandSpec[];
  onClose: () => void;
  onDone: () => void;
}) {
  return open ? <RuleForm key={rule?.id ?? "new"} rule={rule} taken={taken} roles={roles} commands={commands} onClose={onClose} onDone={onDone} /> : null;
}

function RuleForm({
  rule,
  taken,
  roles,
  commands,
  onClose,
  onDone,
}: {
  rule: ApprovalRule | null;
  taken: string[];
  roles: string[];
  commands: CommandSpec[];
  onClose: () => void;
  onDone: () => void;
}) {
  const toast = useToast();
  const [id, setId] = useState(rule?.id ?? "");
  const [command, setCommand] = useState(rule?.command ?? "");
  const [when, setWhen] = useState(rule?.when ?? "");
  const [picked, setPicked] = useState<string[]>(rule?.require_roles ?? []);
  const [count, setCount] = useState(String(rule?.count ?? 1));
  const [message, setMessage] = useState(rule?.message ?? "");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const idError = !id ? undefined : !ID_RE.test(id) ? "Lower case letters, digits and underscores, starting with a letter (3 to 60)." : !rule && taken.includes(id) ? "A rule with this id exists. Edit it instead." : undefined;
  const n = Number(count);
  const ready =
    ID_RE.test(id) && !idError && command.trim().length >= 3 && when.trim().length > 0 && picked.length > 0 && picked.length <= 5 && n >= 1 && n <= 5 && reason.trim().length >= 3;

  const toggle = (r: string) => setPicked((p) => (p.includes(r) ? p.filter((x) => x !== r) : [...p, r]));

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const out = await setApprovalRule({
        rule: { id, command: command.trim(), when: when.trim(), require_roles: picked, count: n, message: message.trim() },
        reason: reason.trim(),
      });
      reportChange(toast, out, { title: rule ? `Changed rule ${id}` : `Added rule ${id}`, body: "Recorded in the audit trail." });
      onDone();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Sheet
      open
      onClose={onClose}
      title={rule ? `Edit rule ${rule.id}` : "Add an approval rule"}
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button variant="primary" loading={busy} disabled={!ready} onClick={save}>
            {rule ? "Save rule" : "Add rule"}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <Field label="Rule id" required error={idError} hint="Short and stable, like large_sales_order.">
          <input className="input font-mono" value={id} onChange={(e) => setId(e.target.value.trim())} disabled={!!rule} maxLength={60} aria-invalid={!!idError} />
        </Field>
        <Field label="Command" required hint="One command, or a pattern like gl.* for several.">
          <input className="input font-mono" list="rule-commands" value={command} onChange={(e) => setCommand(e.target.value)} maxLength={120} placeholder="o2c.submit_sales_order" />
          <datalist id="rule-commands">
            {commands.map((c) => (
              <option key={c.name} value={c.name}>
                {humanize(c.name)}
              </option>
            ))}
          </datalist>
        </Field>
        <Field label="When" required hint="A condition on the command's input, like grand_total > 300000.">
          <input className="input font-mono" value={when} onChange={(e) => setWhen(e.target.value)} maxLength={300} />
        </Field>
        <div>
          <span className="mb-1 block text-[13px] font-medium text-fg-muted">
            Approved by<span className="text-accent"> *</span>
          </span>
          <div className="flex flex-wrap gap-x-4 gap-y-1.5">
            {roles.map((r) => (
              <label key={r} className="inline-flex items-center gap-1.5 text-[13px]">
                <input type="checkbox" checked={picked.includes(r)} onChange={() => toggle(r)} />
                {humanize(r)}
              </label>
            ))}
          </div>
          <span className="mt-1 block text-[12px] text-fg-subtle">Anyone holding one of these roles may approve. Up to five roles.</span>
        </div>
        <Field label="Approvals needed" hint="How many different people must approve, 1 to 5.">
          <input className="input w-24 tabular-nums" type="number" min={1} max={5} value={count} onChange={(e) => setCount(e.target.value)} />
        </Field>
        <Field label="Message" hint="Shown to the person who has to approve.">
          <input className="input" value={message} onChange={(e) => setMessage(e.target.value)} maxLength={300} placeholder="Orders above Rs 3,00,000 need Mansi's approval." />
        </Field>
        <Field label="Reason" required hint="Goes in the audit trail.">
          <input className="input" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />
        </Field>
        <InlineError>{error}</InlineError>
      </div>
    </Sheet>
  );
}
