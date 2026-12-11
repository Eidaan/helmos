"use client";

import { FileCode2, RotateCw, ScanSearch, Upload } from "lucide-react";
import Link from "next/link";
import { useMemo, useRef, useState, type ReactNode } from "react";
import { BankingTabs, CAN_IMPORT_TALLY } from "@/components/banking";
import { AccountSelect, Amt, FigureRow, postable, reportOutcome } from "@/components/books";
import { Note } from "@/components/books-actions";
import { WarehouseSelect } from "@/components/stock";
import { useToast } from "@/components/toast";
import { Badge, Button, Card, EmptyState, Field, InlineError, LoadingRows, PageHeader, Stat, Tabs, TextLink } from "@/components/ui";
import { ApiError, importTally, listGlAccounts, listWarehouses, previewTally } from "@/lib/api";
import { isoDay, money, qty, rate, toNumber } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import { useSession } from "@/lib/session";
import type { CommandOutcome, TallyCustomer, TallyImported, TallyItem, TallyLedger, TallyPreview } from "@/lib/types";

const MAX_TALLY_BYTES = 20 * 1024 * 1024;

type Source = "file" | "paste";
type View = "customers" | "items" | "ledgers" | "journal";

/** Tally often writes its exports as UTF-16; read those with the right decoder. */
async function readText(f: File): Promise<string> {
  const buf = new Uint8Array(await f.arrayBuffer());
  if (buf[0] === 0xff && buf[1] === 0xfe) return new TextDecoder("utf-16le").decode(buf.subarray(2));
  if (buf[0] === 0xfe && buf[1] === 0xff) return new TextDecoder("utf-16be").decode(buf.subarray(2));
  return new TextDecoder("utf-8").decode(buf).replace(/^\uFEFF/, "");
}

/** Accounts with a code filled in: what the preview and the import are told. */
const chosen = (m: Record<string, string>) => Object.fromEntries(Object.entries(m).filter(([, v]) => v.trim()).map(([k, v]) => [k, v.trim()]));

export default function TallyPage() {
  const { can } = useSession();
  const allowed = can(CAN_IMPORT_TALLY);
  const toast = useToast();
  const input = useRef<HTMLInputElement>(null);

  const [source, setSource] = useState<Source>("file");
  const [filename, setFilename] = useState("");
  const [content, setContent] = useState("");
  const [readError, setReadError] = useState<string | null>(null);

  const [preview, setPreview] = useState<TallyPreview | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewedWith, setPreviewedWith] = useState("{}");
  const [accounts, setAccounts] = useState<Record<string, string>>({});
  const [view, setView] = useState<View>("customers");

  const [withCustomers, setWithCustomers] = useState(true);
  const [withItems, setWithItems] = useState(true);
  const [openingStock, setOpeningStock] = useState(false);
  const [openingBalances, setOpeningBalances] = useState(false);
  const [openingDate, setOpeningDate] = useState("");
  const [warehouse, setWarehouse] = useState("");

  const [importing, setImporting] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<CommandOutcome<TallyImported> | null>(null);

  const gl = useApi(allowed && preview ? () => listGlAccounts() : null, [allowed, !!preview]);
  const warehouses = useApi(allowed && openingStock ? listWarehouses : null, [allowed, openingStock]);
  const glAccounts = useMemo(() => postable(gl.data), [gl.data]);

  const reset = () => {
    setPreview(null);
    setPreviewError(null);
    setOutcome(null);
    setImportError(null);
    setAccounts({});
    setPreviewedWith("{}");
  };

  const onFile = async (f: File | undefined) => {
    reset();
    setReadError(null);
    setContent("");
    setFilename("");
    if (!f) return;
    if (f.size > MAX_TALLY_BYTES) {
      setReadError("This file is larger than 20 MB. Export the masters alone, without vouchers.");
      return;
    }
    try {
      const text = await readText(f);
      if (!/^\s*</.test(text)) throw new Error("This does not look like an XML file. In Tally, export the masters in the XML format.");
      setContent(text);
      setFilename(f.name);
    } catch (e) {
      setReadError(e instanceof Error ? e.message : String(e));
    }
  };

  const runPreview = async (withAccounts: Record<string, string>) => {
    setPreviewing(true);
    setPreviewError(null);
    setOutcome(null);
    setImportError(null);
    try {
      const p = await previewTally({ content, ...(Object.keys(withAccounts).length ? { accounts: withAccounts } : {}) });
      setPreview(p);
      setPreviewedWith(JSON.stringify(withAccounts));
      if (p.ledgers_needing_an_account.length) setOpeningBalances(false);
    } catch (e) {
      setPreviewError(e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setPreviewing(false);
    }
  };

  const stale = preview !== null && JSON.stringify(chosen(accounts)) !== previewedWith;
  const needs = preview?.ledgers_needing_an_account ?? [];
  const opening = openingStock || openingBalances;
  const name = (filename || "tally-masters.xml").slice(0, 200);

  const why = !preview
    ? "Preview the file first"
    : stale
      ? "Check the accounts again first"
      : !withCustomers && !withItems && !opening
        ? "Choose what to bring in"
        : opening && !openingDate
          ? "Enter the opening date"
          : openingBalances && needs.length
            ? "Choose an account for every ledger first"
            : null;

  const runImport = async () => {
    setImporting(true);
    setImportError(null);
    try {
      const out = await importTally({
        filename: name,
        content,
        customers: withCustomers,
        items: withItems,
        opening_stock: openingStock,
        opening_balances: openingBalances,
        ...(opening && openingDate ? { opening_date: openingDate } : {}),
        ...(openingStock && warehouse ? { warehouse } : {}),
        accounts: chosen(accounts),
      });
      const r = out.result;
      reportOutcome(toast, out, {
        title: "Tally masters imported",
        body: r ? `${r.customers} ${r.customers === 1 ? "customer" : "customers"} and ${r.items} ${r.items === 1 ? "item" : "items"} added.` : undefined,
      });
      setOutcome(out);
    } catch (e) {
      setImportError(e instanceof ApiError ? e.friendly : String(e));
    } finally {
      setImporting(false);
    }
  };

  if (!allowed) {
    return (
      <div>
        <PageHeader title="Banking">
          <BankingTabs className="mt-4 -mb-1" />
        </PageHeader>
        <EmptyState title="You don't have access to Tally import" hint="Ask an admin for a role that can import Tally masters." />
      </div>
    );
  }

  return (
    <div>
      <PageHeader title="Tally import" subtitle="Bring customers, stock items, opening stock and opening balances in from a Tally masters export.">
        <BankingTabs className="mt-4 -mb-1" />
      </PageHeader>

      <div className="max-w-5xl space-y-6 px-5 py-6 md:px-8">
        <Card title="1. The export">
          <div className="space-y-4 p-4">
            <p className="text-[13px] text-fg-muted">
              In Tally, open Export, choose Masters and the XML format, and export all masters. Choose the file here, or paste its text. Nothing changes until you import.
            </p>
            <Tabs
              value={source}
              onChange={(v) => {
                setSource(v);
                reset();
                setContent("");
                setFilename("");
                setReadError(null);
                if (input.current) input.current.value = "";
              }}
              tabs={[
                { value: "file", label: "Choose a file" },
                { value: "paste", label: "Paste the XML" },
              ]}
            />
            {source === "file" ? (
              <Field label="Masters file" hint="An .xml file of at most 20 MB.">
                <input ref={input} className="input pt-1.5 text-[13px]" type="file" accept=".xml,text/xml,application/xml" onChange={(e) => onFile(e.target.files?.[0])} />
              </Field>
            ) : (
              <Field label="Masters XML">
                <textarea
                  className="input min-h-[160px] py-2 font-mono text-[12px]"
                  spellCheck={false}
                  placeholder="<ENVELOPE>…</ENVELOPE>"
                  value={content}
                  onChange={(e) => {
                    reset();
                    setContent(e.target.value);
                    setFilename("pasted-tally-masters.xml");
                  }}
                />
              </Field>
            )}
            {readError ? <InlineError>{readError}</InlineError> : null}
            {previewError ? <InlineError>{previewError}</InlineError> : null}
            <div className="flex items-center gap-3">
              <Button variant={preview ? "secondary" : "primary"} loading={previewing} disabled={content.trim().length < 20} onClick={() => runPreview(chosen(accounts))}>
                <ScanSearch className="size-3.5" /> {preview ? "Preview again" : "Preview"}
              </Button>
              {filename && content ? (
                <span className="inline-flex min-w-0 items-center gap-1.5 text-[13px] text-fg-muted">
                  <FileCode2 className="size-3.5 shrink-0 text-fg-subtle" />
                  <span className="truncate">{filename}</span>
                </span>
              ) : null}
            </div>
          </div>
        </Card>

        {previewing && !preview ? <LoadingRows rows={6} /> : null}

        {preview ? (
          <>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Stat label="New customers" value={preview.counts.customers_new} hint={`of ${preview.customers.length} in the file`} />
              <Stat label="New items" value={preview.counts.items_new} hint={`of ${preview.items.length} in the file`} />
              <Stat label="Ledgers" value={preview.counts.ledgers} hint={`${preview.counts.groups} groups`} />
              <Stat label="Need an account" value={needs.length} tone={needs.length ? "accent" : undefined} hint={needs.length ? "Before opening balances" : "Every ledger has one"} />
            </div>

            {preview.warnings.length ? (
              <Note>
                {preview.warnings.length === 1 ? preview.warnings[0] : `${preview.warnings.length} things to know about this file:`}
                {preview.warnings.length > 1 ? (
                  <ul className="mt-1 list-disc pl-4">
                    {preview.warnings.slice(0, 10).map((w, i) => (
                      <li key={i}>{w}</li>
                    ))}
                  </ul>
                ) : null}
              </Note>
            ) : null}

            <Card
              title="2. What the file holds"
              actions={
                <Tabs
                  value={view}
                  onChange={setView}
                  tabs={[
                    { value: "customers", label: "Customers", count: preview.customers.length },
                    { value: "items", label: "Items", count: preview.items.length },
                    { value: "ledgers", label: "Ledgers", count: preview.ledgers.length },
                    { value: "journal", label: "Opening journal", count: preview.opening_journal.length },
                  ]}
                />
              }
            >
              {view === "customers" ? <CustomersTable rows={preview.customers} /> : null}
              {view === "items" ? <ItemsTable rows={preview.items} /> : null}
              {view === "ledgers" ? (
                <LedgersTable
                  rows={preview.ledgers}
                  needs={needs}
                  accounts={accounts}
                  setAccount={(n, code) => setAccounts((m) => ({ ...m, [n]: code }))}
                  glAccounts={gl.error ? null : glAccounts}
                  stale={stale}
                  checking={previewing}
                  onCheck={() => runPreview(chosen(accounts))}
                />
              ) : null}
              {view === "journal" ? <JournalTable rows={preview.opening_journal} /> : null}
            </Card>

            <Card title="3. Bring in">
              <div className="space-y-4 p-4">
                <div className="grid gap-3 sm:grid-cols-2">
                  <Check checked={withCustomers} onChange={setWithCustomers} label="Customers" hint={`${preview.counts.customers_new} new; those already here or with a problem are left out.`} />
                  <Check checked={withItems} onChange={setWithItems} label="Stock items" hint={`${preview.counts.items_new} new, at a zero selling rate to set later.`} />
                  <Check checked={openingStock} onChange={setOpeningStock} label="Opening stock" hint="A draft stock receipt for the opening quantities, submitted from Stock." />
                  <Check
                    checked={openingBalances}
                    onChange={setOpeningBalances}
                    disabled={needs.length > 0}
                    label="Opening balances"
                    hint={needs.length ? "Choose an account for every ledger under Ledgers first." : "A journal for the opening balances, which may wait for approval."}
                  />
                </div>
                {opening ? (
                  <div className="grid gap-4 sm:grid-cols-2">
                    <Field label="Opening date" required hint="The day before the first transaction in Helmos.">
                      <input className="input" type="date" max={isoDay()} value={openingDate} onChange={(e) => setOpeningDate(e.target.value)} />
                    </Field>
                    {openingStock && warehouses.data?.length ? (
                      <Field label="Warehouse" hint="The default warehouse if left empty.">
                        <WarehouseSelect warehouses={warehouses.data} value={warehouse} onChange={setWarehouse} placeholder="Default warehouse" activeOnly />
                      </Field>
                    ) : null}
                  </div>
                ) : null}
                {importError ? <InlineError>{importError}</InlineError> : null}
                <div className="flex items-center justify-end gap-3 border-t border-line pt-4">
                  <span className="mr-auto text-[12px] text-fg-subtle">{why}</span>
                  <Button variant="primary" loading={importing} disabled={!!why || !!outcome} onClick={runImport}>
                    <Upload className="size-3.5" /> Import
                  </Button>
                </div>
              </div>
            </Card>

            {outcome ? <ResultCard outcome={outcome} /> : null}
          </>
        ) : null}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ pieces */

function Check({ checked, onChange, label, hint, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; hint?: ReactNode; disabled?: boolean }) {
  return (
    <label className={disabled ? "flex items-start gap-2 text-[13px] opacity-60" : "flex items-start gap-2 text-[13px]"}>
      <input type="checkbox" className="mt-0.5 accent-[var(--accent)]" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      <span>
        {label}
        {hint ? <span className="block text-[12px] text-fg-subtle">{hint}</span> : null}
      </span>
    </label>
  );
}

function RowState({ exists, problem }: { exists: boolean; problem: string | null | undefined }) {
  if (problem) return <span className="text-[12px] text-warn">Left out: {problem}</span>;
  if (exists) return <Badge>Already here</Badge>;
  return <Badge tone="accent">New</Badge>;
}

const Empty = ({ children }: { children: ReactNode }) => <div className="px-4 py-6 text-center text-[13px] text-fg-muted">{children}</div>;

function CustomersTable({ rows }: { rows: TallyCustomer[] }) {
  if (!rows.length) return <Empty>No customers (sundry debtors) in this file.</Empty>;
  return (
    <div className="overflow-x-auto">
      <table className="table">
        <thead>
          <tr>
            <th>Name</th>
            <th>GSTIN</th>
            <th>State</th>
            <th className="num">Opening</th>
            <th>Import</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((c) => (
            <tr key={c.name}>
              <td className="max-w-[260px]">
                <div className="truncate">{c.name}</div>
                {c.email ? <div className="truncate text-[12px] text-fg-subtle">{c.email}</div> : null}
              </td>
              <td className="font-mono text-[12px] whitespace-nowrap text-fg-muted">{c.gstin || "—"}</td>
              <td className="font-mono text-[12px] text-fg-muted">{c.state_code || "—"}</td>
              <td className="num">
                <Amt value={c.opening} signed />
              </td>
              <td className="max-w-[260px]">
                <RowState exists={c.exists} problem={c.problem} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ItemsTable({ rows }: { rows: TallyItem[] }) {
  if (!rows.length) return <Empty>No stock items in this file.</Empty>;
  return (
    <div className="overflow-x-auto">
      <table className="table">
        <thead>
          <tr>
            <th>Item</th>
            <th>HSN</th>
            <th className="num">GST</th>
            <th className="num">Opening qty</th>
            <th className="num">Opening value</th>
            <th>Import</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((i) => (
            <tr key={`${i.sku}-${i.name}`}>
              <td className="max-w-[260px]">
                <div className="truncate">{i.name}</div>
                <div className="truncate font-mono text-[12px] text-fg-subtle">{i.sku}</div>
              </td>
              <td className="font-mono text-[12px] text-fg-muted">{i.hsn || "—"}</td>
              <td className="num text-fg-muted">{i.gst_rate !== null ? rate(i.gst_rate) : "—"}</td>
              <td className="num">{toNumber(i.opening_qty) ? `${qty(i.opening_qty)}${i.unit ? ` ${i.unit}` : ""}` : <span className="text-fg-subtle">—</span>}</td>
              <td className="num">
                <Amt value={i.opening_value} />
              </td>
              <td className="max-w-[240px]">
                <RowState exists={i.exists} problem={i.problem} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function LedgersTable({
  rows,
  needs,
  accounts,
  setAccount,
  glAccounts,
  stale,
  checking,
  onCheck,
}: {
  rows: TallyLedger[];
  needs: string[];
  accounts: Record<string, string>;
  setAccount: (ledger: string, code: string) => void;
  glAccounts: ReturnType<typeof postable> | null;
  stale: boolean;
  checking: boolean;
  onCheck: () => void;
}) {
  if (!rows.length) return <Empty>No ledgers with an opening balance in this file.</Empty>;
  const need = new Set(needs);
  return (
    <>
      {needs.length || stale ? (
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-3 text-[13px]">
          <span className="text-fg-muted">
            {stale
              ? "Accounts changed. Check them again to update the opening journal."
              : `${needs.length === 1 ? "One ledger needs" : `${needs.length} ledgers need`} an account before opening balances can come in.`}
          </span>
          <Button size="sm" loading={checking} onClick={onCheck} disabled={!stale}>
            <RotateCw className="size-3.5" /> Check accounts
          </Button>
        </div>
      ) : null}
      <div className="overflow-x-auto">
        <table className="table">
          <thead>
            <tr>
              <th>Ledger</th>
              <th>Tally group</th>
              <th className="num">Opening</th>
              <th>Account in Helmos</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((l) => (
              <tr key={l.name}>
                <td className="max-w-[240px] truncate">{l.name}</td>
                <td className="max-w-[200px] truncate text-fg-muted">{l.group || "—"}</td>
                <td className="num">
                  <Amt value={l.opening} signed />
                </td>
                <td className="min-w-[240px]">
                  {l.left_out ? (
                    <span className="text-[12px] text-fg-subtle">Left out: {l.left_out}</span>
                  ) : need.has(l.name) || l.name in accounts ? (
                    <div className="space-y-1">
                      {glAccounts?.length ? (
                        <AccountSelect accounts={glAccounts} value={accounts[l.name] ?? ""} onChange={(c) => setAccount(l.name, c)} label={`Account for ${l.name}`} className="h-8 text-[13px]" />
                      ) : (
                        <input
                          className="input h-8 font-mono text-[13px]"
                          aria-label={`Account for ${l.name}`}
                          placeholder="Account code"
                          maxLength={20}
                          value={accounts[l.name] ?? ""}
                          onChange={(e) => setAccount(l.name, e.target.value.replace(/\s+/g, ""))}
                        />
                      )}
                      {l.problem ? <div className="text-[12px] text-warn">{l.problem}</div> : need.has(l.name) ? <div className="text-[12px] text-fg-subtle">No account suggested for this group</div> : null}
                    </div>
                  ) : (
                    <span className="font-mono text-[13px]">{l.account ?? "—"}</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function JournalTable({ rows }: { rows: TallyPreview["opening_journal"] }) {
  if (!rows.length) return <Empty>No opening balances to post.</Empty>;
  const dr = rows.reduce((t, r) => t + (toNumber(r.debit) || 0), 0);
  const cr = rows.reduce((t, r) => t + (toNumber(r.credit) || 0), 0);
  return (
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
          {rows.map((r) => (
            <tr key={r.account}>
              <td className="font-mono text-[13px]">{r.account}</td>
              <td className="num">
                <Amt value={r.debit} />
              </td>
              <td className="num">
                <Amt value={r.credit} />
              </td>
            </tr>
          ))}
          <tr>
            <td className="font-medium">Total</td>
            <td className="num font-medium">{money(dr)}</td>
            <td className="num font-medium">{money(cr)}</td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}

function ResultCard({ outcome }: { outcome: CommandOutcome<TallyImported> }) {
  if (outcome.status === "pending_approval") {
    return (
      <Card title="Waiting for approval">
        <div className="space-y-2 p-4 text-[13px] text-fg-muted">
          <p>{outcome.rules.join(" ") || "The import waits in the Agent Inbox and runs once approved."}</p>
          {outcome.inbox_item_id ? <TextLink href={`/?item=${outcome.inbox_item_id}`}>Open the inbox item</TextLink> : null}
        </div>
      </Card>
    );
  }
  const r = outcome.result;
  const j = r.opening_journal;
  return (
    <Card title="Imported">
      <div className="space-y-4 p-4">
        <div className="space-y-1.5 text-[13px]">
          <FigureRow label="Customers added" value={r.customers} />
          <FigureRow label="Stock items added" value={r.items} />
          <FigureRow
            label="Opening stock"
            value={
              r.opening_stock ? (
                <Link href={`/stock/entries/${r.opening_stock.entry_id}`} className="font-sans hover:underline">
                  Draft {r.opening_stock.number ?? "stock entry"}, {r.opening_stock.lines} {r.opening_stock.lines === 1 ? "line" : "lines"}
                </Link>
              ) : (
                <span className="font-sans text-fg-subtle">Not brought in</span>
              )
            }
          />
          <FigureRow
            label="Opening balances"
            value={
              !j ? (
                <span className="font-sans text-fg-subtle">Not brought in</span>
              ) : j.status === "pending_approval" ? (
                j.inbox_item_id ? (
                  <Link href={`/?item=${j.inbox_item_id}`} className="font-sans hover:underline">
                    Journal waits for approval in the inbox
                  </Link>
                ) : (
                  <span className="font-sans">Journal waits for approval</span>
                )
              ) : (
                <span className="font-sans">Posted{j.number ? ` as ${j.number}` : ""}</span>
              )
            }
          />
        </div>
        {r.opening_stock ? <p className="text-[12px] text-fg-subtle">The opening stock entry is a draft. Check it and submit it from Stock to put the quantities on hand.</p> : null}
        {r.skipped.length ? (
          <div className="border-t border-line pt-3">
            <div className="mb-1.5 text-[13px] font-medium text-fg-muted">
              Skipped <span className="font-mono text-[12px] text-fg-subtle tabular-nums">{r.skipped.length}</span>
            </div>
            <ul className="space-y-1 text-[13px] text-fg-muted">
              {r.skipped.map((s, i) => (
                <li key={i}>{s}</li>
              ))}
            </ul>
          </div>
        ) : null}
        {r.warnings?.length ? (
          <div className="border-t border-line pt-3 text-[12px] text-fg-subtle">
            {r.warnings.map((w, i) => (
              <p key={i}>{w}</p>
            ))}
          </div>
        ) : null}
      </div>
    </Card>
  );
}
