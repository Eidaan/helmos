// Typed client for the Helmos API. One function per endpoint.
import type {
  AccountLedger,
  AccountType,
  AgeingReport,
  AgentDetail,
  AgentRun,
  AgentRunDetail,
  AgentSummary,
  ApiErrorBody,
  AuditEvent,
  AuditVerify,
  AuthMe,
  BalanceSheet,
  BatchList,
  CloseStatus,
  CommandOutcome,
  CommandSpec,
  CompanyConfig,
  CreatedAccount,
  Customer,
  CustomerDetail,
  DecisionResult,
  Delivery,
  DocDetail,
  DocKind,
  DocRef,
  GlAccount,
  GstSettlement,
  GstSummary,
  InboxItem,
  InboxItemDetail,
  InboxStatus,
  Invoice,
  Item,
  ItemLedger,
  JournalDetail,
  JournalSummary,
  Level,
  LoginResponse,
  OutboxMessage,
  Payment,
  PeriodLockResult,
  PostedJournal,
  ProfitAndLoss,
  PromotionCheck,
  Quote,
  ReversedJournal,
  RunRequest,
  RunResponse,
  SalesOrder,
  SalesReport,
  StockEntryDetail,
  StockEntryKind,
  StockEntryRef,
  StockEntryStatus,
  StockEntrySummary,
  StockStatus,
  StockSummary,
  Today,
  TrialBalance,
  ValidationIssue,
  ValuationCheck,
  Warehouse,
} from "./types";

export const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/+$/, "");

const TOKEN_KEY = "helmos.token";
export const UNAUTHORIZED_EVENT = "helmos:unauthorized";

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string | null): void {
  if (typeof window === "undefined") return;
  if (token) window.localStorage.setItem(TOKEN_KEY, token);
  else window.localStorage.removeItem(TOKEN_KEY);
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: ApiErrorBody["details"];

  constructor(status: number, body: ApiErrorBody) {
    super(body.message || body.error || `Request failed (${status})`);
    this.name = "ApiError";
    this.status = status;
    this.code = body.error;
    this.details = body.details;
  }

  get issues(): ValidationIssue[] {
    return this.details?.errors ?? [];
  }

  /** Field errors keyed by a dotted path, e.g. "lines.0.qty". */
  get fieldErrors(): Record<string, string> {
    const out: Record<string, string> = {};
    for (const e of this.issues) {
      const loc = e.loc.filter((p) => p !== "body");
      const key = loc.join(".") || "_";
      out[key] = out[key] ? `${out[key]}; ${e.msg}` : e.msg;
    }
    return out;
  }

  /** A sentence suitable for a toast or an inline error. */
  get friendly(): string {
    if (this.status === 403) return `You don't have permission. ${this.message}`.trim();
    if (this.status === 422 && this.issues.length) {
      return this.issues
        .map((e) => {
          const loc = e.loc.filter((p) => p !== "body").join(".");
          return loc ? `${loc}: ${e.msg}` : e.msg;
        })
        .join("; ");
    }
    if (this.status === 0) return "Can't reach the Helmos server. Is the backend running?";
    return this.message;
  }
}

type Query = Record<string, string | number | boolean | null | undefined>;

function qs(query?: Query): string {
  if (!query) return "";
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) {
    if (v === undefined || v === null || v === "") continue;
    p.set(k, String(v));
  }
  const s = p.toString();
  return s ? `?${s}` : "";
}

async function request<T>(method: string, path: string, opts: { body?: unknown; query?: Query; auth?: boolean } = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";
  const token = opts.auth === false ? null : getToken();
  if (token) headers.Authorization = `Bearer ${token}`;

  let res: Response;
  try {
    res = await fetch(`${API_URL}/api${path}${qs(opts.query)}`, {
      method,
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, { error: "network", message: "Can't reach the Helmos server." });
  }

  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { error: "bad_response", message: text.slice(0, 200) };
    }
  }

  if (!res.ok) {
    const body = (data && typeof data === "object" ? data : {}) as Partial<ApiErrorBody>;
    const err = new ApiError(res.status, {
      error: body.error ?? `http_${res.status}`,
      message: body.message ?? res.statusText,
      details: body.details,
    });
    if (res.status === 401 && opts.auth !== false && typeof window !== "undefined") {
      setToken(null);
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
    }
    throw err;
  }
  return data as T;
}

const get = <T,>(path: string, query?: Query) => request<T>("GET", path, { query });
const post = <T,>(path: string, body?: unknown) => request<T>("POST", path, { body: body ?? {} });

/* ------------------------------------------------------------------ auth */

export const login = (email: string, password: string, company?: string) =>
  request<LoginResponse>("POST", "/auth/login", { body: { email, password, company: company || null }, auth: false });
export const getMe = () => get<AuthMe>("/auth/me");

/* ------------------------------------------------------------------ meta */

export const getHealth = () => request<{ status: string; version: string }>("GET", "/health", { auth: false });
export const getCommands = () => get<CommandSpec[]>("/commands");
export const runCommand = <R = Record<string, unknown>,>(name: string, payload: Record<string, unknown>) =>
  post<CommandOutcome<R>>(`/commands/${encodeURIComponent(name)}`, payload);
export const getConfig = () => get<CompanyConfig>("/config");

/* ------------------------------------------------------------------ today / reports */

export const getToday = () => get<Today>("/today");
export const getAgeing = () => get<AgeingReport>("/reports/ageing");
export const getSalesReport = (start?: string, end?: string) => get<SalesReport>("/reports/sales", { start, end });
export const getTrialBalance = (asOf?: string) => get<TrialBalance>("/reports/trial-balance", { as_of: asOf });
export const getProfitAndLoss = (start?: string, end?: string) => get<ProfitAndLoss>("/reports/profit-and-loss", { start, end });
export const getBalanceSheet = (asOf?: string) => get<BalanceSheet>("/reports/balance-sheet", { as_of: asOf });
/** Defaults to last month when no dates are given. */
export const getGstSummary = (start?: string, end?: string) => get<GstSummary>("/reports/gst-summary", { start, end });

/* ------------------------------------------------------------------ finance and GL */

export const listGlAccounts = (asOf?: string) => get<GlAccount[]>("/gl/accounts", { as_of: asOf });
export const getAccountLedger = (code: string, start?: string, end?: string) =>
  get<AccountLedger>(`/gl/accounts/${encodeURIComponent(code)}/ledger`, { start, end });
export const listJournals = (opts: { start?: string; end?: string; source?: string; limit?: number } = {}) => get<JournalSummary[]>("/gl/journals", opts);
export const getJournal = (id: string) => get<JournalDetail>(`/gl/journals/${id}`);
export const getCloseStatus = () => get<CloseStatus>("/gl/close");

/* ------------------------------------------------------------------ inventory */

export const listWarehouses = () => get<Warehouse[]>("/inventory/warehouses");
export const getStock = (opts: { as_of?: string; warehouse?: string; q?: string; status?: StockStatus } = {}) => get<StockSummary>("/inventory/stock", opts);
export const getItemLedger = (ref: string, opts: { warehouse?: string; start?: string; end?: string } = {}) =>
  get<ItemLedger>(`/inventory/items/${encodeURIComponent(ref)}/ledger`, opts);
export const listBatches = (withinDays?: number) => get<BatchList>("/inventory/batches", { within_days: withinDays });
export const listStockEntries = (opts: { kind?: StockEntryKind; status?: StockEntryStatus; limit?: number } = {}) =>
  get<StockEntrySummary[]>("/inventory/entries", opts);
export const getStockEntry = (id: string) => get<StockEntryDetail>(`/inventory/entries/${id}`);
export const getValuationCheck = () => get<ValuationCheck>("/inventory/valuation");

/* ------------------------------------------------------------------ inbox */

export const listInbox = (opts: { status?: InboxStatus; mine?: boolean; limit?: number } = {}) =>
  get<InboxItem[]>("/inbox", { status: opts.status ?? "open", mine: opts.mine ? true : undefined, limit: opts.limit });
export const getInboxItem = (id: string) => get<InboxItemDetail>(`/inbox/${id}`);
export const approveInboxItem = (id: string, body: { note?: string | null; payload?: Record<string, unknown> | null } = {}) =>
  post<DecisionResult>(`/inbox/${id}/approve`, body);
export const rejectInboxItem = (id: string, note?: string | null) => post<DecisionResult>(`/inbox/${id}/reject`, { note: note || null });

/* ------------------------------------------------------------------ order to cash */

export const listCustomers = (q?: string) => get<Customer[]>("/customers", { q });
export const getCustomer = (id: string) => get<CustomerDetail>(`/customers/${id}`);
export const listItems = (q?: string) => get<Item[]>("/items", { q });

type DocListMap = { quotes: Quote; sales_orders: SalesOrder; invoices: Invoice };
export const listDocs = <K extends DocKind>(kind: K, opts: { status?: string; customer_id?: string } = {}) =>
  get<DocListMap[K][]>(`/docs/${kind}`, opts);
export const getDoc = (kind: DocKind, id: string) => get<DocDetail>(`/docs/${kind}/${id}`);
export const listPayments = () => get<Payment[]>("/payments");
export const listDeliveries = () => get<Delivery[]>("/deliveries");
export const listOutbox = () => get<OutboxMessage[]>("/outbox");

/* ------------------------------------------------------------------ agents */

export const listAgents = () => get<AgentSummary[]>("/agents");
export const getAgent = (name: string) => get<AgentDetail>(`/agents/${encodeURIComponent(name)}`);
export const runAgent = (name: string, body: RunRequest) => post<RunResponse>(`/agents/${encodeURIComponent(name)}/run`, body);
export const ask = (text: string) => runAgent("ask", { type: "question", text });
export const listAgentRuns = (opts: { agent?: string; limit?: number } = {}) => get<AgentRun[]>("/agent-runs", opts);
export const getAgentRun = (id: string) => get<AgentRunDetail>(`/agent-runs/${id}`);
export const getPromotion = (name: string, action: string, level: Level) =>
  get<PromotionCheck>(`/agents/${encodeURIComponent(name)}/promotion`, { action, level });

/* ------------------------------------------------------------------ audit */

export const listAudit = (opts: { before?: number; actor_type?: string; limit?: number } = {}) => get<AuditEvent[]>("/audit", opts);
export const verifyAudit = () => get<AuditVerify>("/audit/verify");

/* ------------------------------------------------------------------ command helpers */

export interface SalesOrderLineIn {
  item_id?: string | null;
  sku?: string | null;
  qty: string;
  rate?: string | null;
  discount_pct?: string;
}

export const createSalesOrder = (payload: {
  customer_id: string;
  lines: SalesOrderLineIn[];
  customer_ref?: string;
  delivery_date?: string | null;
  notes?: string;
  source?: "manual";
}) => runCommand<DocRef>("o2c.create_sales_order", payload);

export const submitSalesOrder = (salesOrderId: string) => runCommand<DocRef>("o2c.submit_sales_order", { sales_order_id: salesOrderId });

export const recordPayment = (payload: { customer_id: string; amount: string; date?: string | null; mode: string; reference?: string }) =>
  runCommand<DocRef>("o2c.record_payment", payload);

export const setAutonomy = (payload: { agent: string; action: string; level: Level; reason: string }) =>
  runCommand<{ id: string; status: Level; from: Level }>("agents.set_autonomy", payload);

export interface JournalLineIn {
  account: string;
  debit: string;
  credit: string;
  note?: string;
}

export const postJournal = (payload: { date?: string | null; memo: string; reference?: string; lines: JournalLineIn[] }) =>
  runCommand<PostedJournal>("gl.post_journal", payload);

export const reverseJournal = (payload: { entry_id: string; date?: string | null; reason: string }) => runCommand<ReversedJournal>("gl.reverse_journal", payload);

export const lockPeriod = (payload: { through: string; reason?: string }) => runCommand<PeriodLockResult>("gl.lock_period", payload);

export const settleGst = (payload: { period_end: string; date?: string | null; bank_account?: string | null; reference?: string }) =>
  runCommand<GstSettlement>("gl.settle_gst", payload);

export const createAccount = (payload: { code: string; name: string; parent?: string | null; type?: AccountType | null }) =>
  runCommand<CreatedAccount>("gl.create_account", payload);

export interface StockEntryLineIn {
  sku: string;
  qty?: string;
  counted_qty?: string;
  rate?: string;
  batch_no?: string;
  mfg_date?: string;
  expiry_date?: string;
}

export const createStockEntry = (payload: {
  kind: StockEntryKind;
  date?: string;
  purpose?: "purchase" | "opening";
  warehouse?: string;
  from_warehouse?: string;
  to_warehouse?: string;
  supplier?: string;
  reference?: string;
  reason?: string;
  lines: StockEntryLineIn[];
}) => runCommand<StockEntryRef>("inv.create_stock_entry", payload);

export const submitStockEntry = (entryId: string) => runCommand<StockEntryRef>("inv.submit_stock_entry", { entry_id: entryId });

export const cancelStockEntry = (payload: { entry_id: string; reason: string }) => runCommand<StockEntryRef>("inv.cancel_stock_entry", payload);
