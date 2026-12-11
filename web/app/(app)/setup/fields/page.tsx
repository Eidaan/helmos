"use client";

import { Pencil, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { errorText, FIELD_TYPE_LABEL, fieldTypeLabel, fieldTypeOf, reportChange, SetupTabs } from "@/components/config";
import { useToast } from "@/components/toast";
import { Button, Card, EmptyState, ErrorState, Field, InlineError, LoadingRows, PageHeader, Sheet } from "@/components/ui";
import { getConfig, setCustomField } from "@/lib/api";
import { humanize } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import { CUSTOM_FIELD_DOCS, CUSTOM_FIELD_TYPES, type CustomFieldDoc, type CustomFieldType, type JsonSchema } from "@/lib/types";

const KEY_RE = /^[a-z][a-z0-9_]{1,39}$/;
const DOC_LABEL: Record<CustomFieldDoc, string> = { customer: "Customers", item: "Items" };

interface Editing {
  doc: CustomFieldDoc;
  key: string | null;
  schema: JsonSchema | null;
}

export default function CustomFieldsPage() {
  const { can } = useSession();
  const allowed = can("read:settings.config");
  const canEdit = can("setup.set_custom_field");
  const config = useApi(allowed ? getConfig : null, [allowed]);
  const [editing, setEditing] = useState<Editing | null>(null);

  if (!allowed) {
    return (
      <div>
        <PageHeader title="Setup" />
        <EmptyState title="You don't have access to settings" hint="Ask an admin for a role that can read the company settings." />
      </div>
    );
  }

  return (
    <div>
      <PageHeader title="Setup" subtitle="Extra details kept on customers and items, beyond the standard ones.">
        <SetupTabs className="mt-4 -mb-1" />
      </PageHeader>

      <div className="space-y-6 px-5 py-6 md:px-8">
        {config.loading && !config.data ? (
          <Card>
            <LoadingRows rows={6} />
          </Card>
        ) : config.error ? (
          <Card>
            <ErrorState error={config.error} onRetry={config.reload} />
          </Card>
        ) : (
          CUSTOM_FIELD_DOCS.map((doc) => (
            <DocFields
              key={doc}
              doc={doc}
              properties={config.data?.fields?.[doc]?.properties ?? {}}
              canEdit={canEdit}
              onEdit={(key, schema) => setEditing({ doc, key, schema })}
              onAdd={() => setEditing({ doc, key: null, schema: null })}
              onChanged={config.reload}
            />
          ))
        )}
        <p className="text-[13px] text-fg-muted">Fields from the industry pack can be changed but not removed. A field that already holds values can only be removed once those are cleared.</p>
      </div>

      {editing ? (
        <FieldForm
          key={`${editing.doc}:${editing.key ?? "new"}`}
          editing={editing}
          taken={Object.keys(config.data?.fields?.[editing.doc]?.properties ?? {})}
          onClose={() => setEditing(null)}
          onDone={() => {
            setEditing(null);
            config.reload();
          }}
        />
      ) : null}
    </div>
  );
}

function DocFields({
  doc,
  properties,
  canEdit,
  onEdit,
  onAdd,
  onChanged,
}: {
  doc: CustomFieldDoc;
  properties: Record<string, JsonSchema>;
  canEdit: boolean;
  onEdit: (key: string, schema: JsonSchema) => void;
  onAdd: () => void;
  onChanged: () => void;
}) {
  const [removing, setRemoving] = useState<string | null>(null);
  const keys = Object.keys(properties);
  return (
    <Card
      title={DOC_LABEL[doc]}
      actions={
        canEdit ? (
          <Button size="sm" onClick={onAdd}>
            <Plus className="size-3.5" /> Add field
          </Button>
        ) : null
      }
    >
      {!keys.length ? (
        <div className="px-4 py-8 text-center text-[13px] text-fg-muted">No custom fields on {doc}s yet.</div>
      ) : (
        <div className="overflow-x-auto">
          <table className="table">
            <thead>
              <tr>
                <th>Field</th>
                <th>Type</th>
                <th>Choices</th>
                {canEdit ? <th className="num" /> : null}
              </tr>
            </thead>
            <tbody>
              {keys.map((k) => (
                <FieldRow
                  key={k}
                  doc={doc}
                  name={k}
                  schema={properties[k]}
                  canEdit={canEdit}
                  removing={removing === k}
                  onEdit={() => onEdit(k, properties[k])}
                  onRemove={() => setRemoving(k)}
                  onCancel={() => setRemoving(null)}
                  onRemoved={() => {
                    setRemoving(null);
                    onChanged();
                  }}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

function FieldRow({
  doc,
  name,
  schema,
  canEdit,
  removing,
  onEdit,
  onRemove,
  onCancel,
  onRemoved,
}: {
  doc: CustomFieldDoc;
  name: string;
  schema: JsonSchema;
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
  const s = schema as Record<string, unknown>;

  const remove = async () => {
    setBusy(true);
    setError(null);
    try {
      const out = await setCustomField({ doc, key: name, remove: true, reason: reason.trim() });
      reportChange(toast, out, { title: `Removed ${humanize(name)} from ${doc}s`, body: "Recorded in the audit trail." });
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
        <td>
          <div className="font-medium">{humanize(name)}</div>
          <code className="font-mono text-[11px] text-fg-subtle">{name}</code>
        </td>
        <td className="text-fg-muted">{fieldTypeLabel(s)}</td>
        <td className="max-w-[360px] text-fg-muted">{schema.enum?.length ? schema.enum.join(", ") : "—"}</td>
        {canEdit ? (
          <td className="num whitespace-nowrap">
            <Button size="sm" variant="ghost" onClick={onEdit} aria-label={`Edit ${name}`}>
              <Pencil className="size-3.5" />
            </Button>
            <Button size="sm" variant="ghost" onClick={onRemove} aria-label={`Remove ${name}`} disabled={removing}>
              <Trash2 className="size-3.5" />
            </Button>
          </td>
        ) : null}
      </tr>
      {removing ? (
        <tr>
          <td colSpan={4} className="bg-bg-subtle">
            <div className="flex flex-wrap items-end gap-2 py-1">
              <span className="w-full text-[13px]">Remove {humanize(name)} from {doc}s?</span>
              <label className="block min-w-[240px] flex-1">
                <span className="mb-1 block text-[12px] text-fg-subtle">Reason (goes in the audit trail)</span>
                <input className="input" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} autoFocus />
              </label>
              <Button variant="danger" loading={busy} disabled={reason.trim().length < 3} onClick={remove}>
                Remove field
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

function FieldForm({ editing, taken, onClose, onDone }: { editing: Editing; taken: string[]; onClose: () => void; onDone: () => void }) {
  const toast = useToast();
  const existing = editing.schema as Record<string, unknown> | null;
  const [key, setKey] = useState(editing.key ?? "");
  const [type, setType] = useState<CustomFieldType>(existing ? fieldTypeOf(existing) : "text");
  const [choices, setChoices] = useState(Array.isArray(existing?.enum) ? (existing.enum as unknown[]).join(", ") : "");
  const [maxLength, setMaxLength] = useState(typeof existing?.maxLength === "number" && existing.format !== "date" ? String(existing.maxLength) : "");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const list = choices
    .split(",")
    .map((c) => c.trim())
    .filter(Boolean);
  const keyError = !key ? undefined : !KEY_RE.test(key) ? "Lower case letters, digits and underscores, starting with a letter (2 to 40)." : !editing.key && taken.includes(key) ? "This field exists. Edit it instead." : undefined;
  const ml = maxLength ? Number(maxLength) : undefined;
  const mlError = ml !== undefined && !(Number.isInteger(ml) && ml >= 1 && ml <= 500) ? "A whole number from 1 to 500." : undefined;
  const choicesError = type === "choice" && list.length > 0 && (list.length < 2 || list.length > 30) ? "Give 2 to 30 choices." : undefined;
  const ready = KEY_RE.test(key) && !keyError && !mlError && !choicesError && (type !== "choice" || list.length >= 2) && reason.trim().length >= 3;

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const out = await setCustomField({
        doc: editing.doc,
        key,
        type,
        ...(type === "choice" ? { choices: list } : {}),
        ...(type === "text" && ml !== undefined ? { max_length: ml } : {}),
        reason: reason.trim(),
      });
      reportChange(toast, out, { title: `${editing.key ? "Changed" : "Added"} ${humanize(key)} on ${editing.doc}s`, body: "Recorded in the audit trail." });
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
      title={editing.key ? `Edit ${humanize(editing.key)} on ${editing.doc}s` : `Add a field to ${editing.doc}s`}
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button variant="primary" loading={busy} disabled={!ready} onClick={save}>
            {editing.key ? "Save field" : "Add field"}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <Field label="Key" required error={keyError} hint="Stored on each record, like aisle or shade_card.">
          <input className="input font-mono" value={key} onChange={(e) => setKey(e.target.value.trim())} disabled={!!editing.key} maxLength={40} aria-invalid={!!keyError} />
        </Field>
        <Field label="Type" required hint={editing.key ? "A field that already holds values keeps its type." : undefined}>
          <select className="input" value={type} onChange={(e) => setType(e.target.value as CustomFieldType)}>
            {CUSTOM_FIELD_TYPES.map((t) => (
              <option key={t} value={t}>
                {FIELD_TYPE_LABEL[t]}
              </option>
            ))}
          </select>
        </Field>
        {type === "choice" ? (
          <Field label="Choices" required error={choicesError} hint="Separate them with commas.">
            <input className="input" value={choices} onChange={(e) => setChoices(e.target.value)} placeholder="retail, distributor, export" />
          </Field>
        ) : null}
        {type === "text" ? (
          <Field label="Longest text" error={mlError} hint="Characters. Leave empty for 120.">
            <input className="input w-28 tabular-nums" type="number" min={1} max={500} value={maxLength} onChange={(e) => setMaxLength(e.target.value)} />
          </Field>
        ) : null}
        <Field label="Reason" required hint="Goes in the audit trail.">
          <input className="input" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />
        </Field>
        <InlineError>{error}</InlineError>
      </div>
    </Sheet>
  );
}
