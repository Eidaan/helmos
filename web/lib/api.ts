// Typed client for the Helmos API. One function per endpoint.
import type {
  AccountLedger,
  AssetDetail,
  AssetRegister,
  BudgetDetail,
  BudgetRow,
  BudgetSuggest,
  BudgetVsActual,
  CostCentreList,
  CostCentrePnl,
  DepreciationPreview,
  RecurringList,
  AgentEvals,
  BankAccount,
  BankAutoMatch,
  BankStatementDetail,
  BankStatementImported,
  BankStatementSummary,
  DateOrder,
  ImportRecord,
  TallyImported,
  TallyPreview,
  AppliedSetup,
  ApprovalRuleChange,
  ApprovalRuleIn,
  CustomFieldChange,
  CustomFieldDoc,
  CustomFieldType,
  LimitsChange,
  SetLimitsIn,
  SetupPlan,
  ShadowRequest,
  ShadowResult,
  TrustDetail,
  TrustOverview,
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
  AuthProviders,
  BalanceSheet,
  BatchList,
  BomDetail,
  BomRef,
  BomSummary,
  CapacityPlan,
  DispatchQueue,
  WorkCentreList,
  MfgOverview,
  MfgPlan,
  WipCheck,
  WorkOrderDetail,
  WorkOrderFilter,
  WorkOrderRef,
  WorkOrderSummary,
  EmployeeDetail,
  EmployeeRef,
  EmployeeSummary,
  HrOverview,
  LeaveEntry,
  LeaveRef,
  LeaveStatus,
  PayrollRunDetail,
  PayrollRunRef,
  PayrollRunSummary,
  ProjectBilling,
  ProjectDetail,
  ProjectExpenseRef,
  ProjectFilter,
  ProjectInvoiceRef,
  ProjectRef,
  ProjectStatus,
  ProjectsOverview,
  ProjectSummary,
  SalaryIn,
  StatutoryKind,
  StatutoryPaymentRef,
  StatutoryReport,
  AccessReview,
  AdvanceKind,
  AdvanceStatus,
  KeyControls,
  OrgStructure,
  AdvancesReport,
  FullFinalPreview,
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
  CreditNote,
  DocKind,
  FlowKind,
  FlowNode,
  DocRef,
  EInvoiceDetail,
  EInvoiceList,
  EInvoiceStatus,
  EWayCancelReason,
  EWayDetail,
  EWayList,
  EWayRef,
  ExtendReason,
  Gstr3b,
  RefundMode,
  TransportMode,
  VehicleReason,
  GlAccount,
  Gstr1Summary,
  Gstr2bPeriod,
  Gstr2bView,
  GstOverview,
  GstReturnKind,
  GstReturnRow,
  GstSettlement,
  GstSummary,
  InboxItem,
  InboxItemDetail,
  InboxStatus,
  InwardList,
  Invoice,
  IrnCancelReason,
  Item,
  ItemLedger,
  JournalDetail,
  Journey,
  JournalSummary,
  Level,
  LoginResponse,
  SignInSession,
  JobList,
  JobStatus,
  SignupIn,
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
  ISODate,
  Decimal,
  Money,
  ReasonCode,
  StockAgeing,
  StockCountDetail,
  StockCountRow,
  StockCountStatus,
  StockStatement,
  InspectionCheckResult,
  InspectionList,
  InspectionLotDetail,
  InspectionStatus,
  StockEntryDetail,
  StockEntryKind,
  StockEntryRef,
  StockEntryStatus,
  StockEntrySummary,
  StockStatus,
  StockSummary,
  TdsReport,
  TimeDecision,
  TimeEntry,
  TimeEntryRef,
  TimeStatus,
  Today,
  Dashboard,
  TrialBalance,
  UUID,
  ValidationIssue,
  ValuationCheck,
  Warehouse,
  GoodsReceiptRef,
  Payables,
  PayBillsResult,
  PurchaseBillCancelled,
  PurchaseBillDetail,
  PurchaseBillFilter,
  PurchaseBillRef,
  PurchaseBillSummary,
  PurchaseOrderDetail,
  PurchaseOrderFilter,
  PurchaseOrderRef,
  PurchaseOrderSummary,
  SupplierBankChanged,
  SupplierCreated,
  SupplierDetail,
  SupplierPayment,
  SupplierPaymentMode,
  SupplierPaymentRef,
  SupplierSummary,
  SupplierTdsReport,
  GoodsReceiptRow,
  PurchaseReturnSummary,
  PurchaseReturnDetail,
  SupplierDebitNoteSummary,
  SupplierDebitNoteDetail,
  PurchaseFlowKind,
  PurchaseReturnReason,
  DebitNoteReason,
  DebitNoteRef,
  PurchaseReturnRef,
  SupplierCreditApplied,
  TdsDeposited,
} from "./types";

/**
 * Base URL of the API, without /api. A production build with no NEXT_PUBLIC_API_URL talks to
 * the same origin (""), so requests go to /api/... on the host that served the page. In
 * development it defaults to the backend on port 8000.
 */
export const API_URL = (
  process.env.NEXT_PUBLIC_API_URL || (process.env.NODE_ENV === "production" ? "" : "http://localhost:8000")
).replace(/\/+$/, "");

export const UNAUTHORIZED_EVENT = "helmos:unauthorized";
/** Fired when an item was added to the Inbox or decided, so the count in the menu is read again. */
export const INBOX_CHANGED = "helmos:inbox-changed";
/** Fired after anything is saved, so views that follow an order can look again. */
export const SAVED_EVENT = "helmos:saved";

/**
 * The session itself is in a cookie no script can read. Next to it the server sets this readable
 * one, which goes back in a header with every change: another site can't do that, so it can't act
 * as the person. Its presence also says whether somebody is signed in.
 */
const CSRF_COOKIE = "helmos_csrf";

function csrfToken(): string | null {
  if (typeof document === "undefined") return null;
  const m = new RegExp(`(?:^|; )${CSRF_COOKIE}=([^;]*)`).exec(document.cookie);
  return m?.[1] ? decodeURIComponent(m[1]) : null;
}

export const isSignedIn = (): boolean => !!csrfToken();

/** Forget the session in this browser when the server says it has ended. */
export function forgetSession(): void {
  if (typeof document === "undefined") return;
  document.cookie = `${CSRF_COOKIE}=; Max-Age=0; path=/`;
}

// Older versions kept the sign-in token here, where any script on the page could read it.
if (typeof window !== "undefined") {
  try {
    window.localStorage.removeItem("helmos.token");
    window.localStorage.removeItem("helmos.companies");
  } catch {
    /* storage is off */
  }
}

function newKey(): string {
  const b = crypto.getRandomValues(new Uint8Array(16)); // randomUUID needs HTTPS, this does not
  return Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
}

/**
 * Keys of changes whose answer never arrived. Sending the very same change again reuses the key,
 * so if the first one did go through, the server answers with its result instead of doing it twice.
 */
const unanswered = new Map<string, string>();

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
  headers["X-Helmos-Client"] = "web";
  const body = opts.body !== undefined ? JSON.stringify(opts.body) : undefined;
  let change: string | null = null;
  if (method !== "GET") {
    const csrf = opts.auth === false ? null : csrfToken();
    if (csrf) headers["X-CSRF-Token"] = csrf;
    if (opts.auth !== false) {
      change = `${method} ${path} ${body ?? ""}`;
      const key = unanswered.get(change) ?? newKey();
      unanswered.set(change, key);
      headers["Idempotency-Key"] = key;
    }
  }

  let res: Response;
  try {
    res = await fetch(`${API_URL}/api${path}${qs(opts.query)}`, {
      method,
      headers,
      body,
      cache: "no-store",
      credentials: API_URL ? "include" : "same-origin",
    });
  } catch {
    throw new ApiError(0, { error: "network", message: "Can't reach the Helmos server." });
  }

  let text: string;
  try {
    text = await res.text();
  } catch {
    throw new ApiError(0, { error: "network", message: "The connection dropped before the answer arrived. Try again; it won't be saved twice." });
  }
  // A real answer, good or bad: the next change is a new one. After a server error it may not be.
  if (change && res.status < 500) unanswered.delete(change);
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
      forgetSession();
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
    }
    throw err;
  }
  if (method === "POST" && opts.auth !== false && typeof window !== "undefined") window.dispatchEvent(new Event(SAVED_EVENT));
  return data as T;
}

const get = <T,>(path: string, query?: Query) => request<T>("GET", path, { query });

/**
 * A file the API sends as an attachment, with the name from its Content-Disposition.
 * The name is null when the header is missing or the browser hides it (a cross-origin API
 * that does not expose the header).
 */
async function download(path: string): Promise<{ blob: Blob; filename: string | null }> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}/api${path}`, { cache: "no-store", credentials: API_URL ? "include" : "same-origin" });
  } catch {
    throw new ApiError(0, { error: "network", message: "Can't reach the Helmos server." });
  }
  if (!res.ok) {
    let body: Partial<ApiErrorBody> = {};
    try {
      body = (await res.json()) as Partial<ApiErrorBody>;
    } catch {
      /* not JSON */
    }
    if (res.status === 401 && typeof window !== "undefined") {
      forgetSession();
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
    }
    throw new ApiError(res.status, { error: body.error ?? `http_${res.status}`, message: body.message ?? res.statusText, details: body.details });
  }
  const cd = res.headers.get("Content-Disposition") ?? "";
  const m = /filename\*=UTF-8''([^;]+)|filename="?([^";]+)"?/i.exec(cd);
  const filename = m ? decodeURIComponent((m[1] ?? m[2] ?? "").trim()) : "";
  return { blob: await res.blob(), filename: filename || null };
}
const post = <T,>(path: string, body?: unknown) => request<T>("POST", path, { body: body ?? {} });

/* ------------------------------------------------------------------ auth */

export const login = (email: string, password: string, company?: string) =>
  request<LoginResponse>("POST", "/auth/login", { body: { email, password, company: company || null }, auth: false });
export const logout = () => post<{ ok: boolean }>("/auth/logout");
export const getMe = () => get<AuthMe>("/auth/me");
/** Where this person is signed in. */
export const getSessions = () => get<SignInSession[]>("/auth/sessions");
export const endSession = (id: string) => post<{ ended: number }>(`/auth/sessions/${id}/end`);
export const endOtherSessions = () => post<{ ended: number }>("/auth/sessions/end-others");
/** Which ways in this server offers. Public. */
export const getAuthProviders = () => request<AuthProviders>("GET", "/auth/providers", { auth: false });
/** Signs in to the demo company. Same response as login. */
export const demoLogin = () => request<LoginResponse>("POST", "/auth/demo", { body: {}, auth: false });
/** 409: the email is already in use. 404: sign-up is closed on this server. */
export const signup = (body: SignupIn) => request<LoginResponse>("POST", "/auth/signup", { body, auth: false });
export const forgotPassword = (email: string) =>
  request<{ ok: boolean }>("POST", "/auth/password/forgot", { body: { email }, auth: false });
export const resetPassword = (token: string, password: string) =>
  request<{ ok: boolean }>("POST", "/auth/password/reset", { body: { token, password }, auth: false });
/** Google sign-in is a full-page navigation to this address, not a fetch. */
export function googleStartUrl(intent: "signin" | "signup", next = "/"): string {
  return `${API_URL}/api/auth/google/start?${new URLSearchParams({ next, intent }).toString()}`;
}

/* ------------------------------------------------------------------ meta */

export const getHealth = () => request<{ status: string; version: string }>("GET", "/health", { auth: false });
export const getCommands = () => get<CommandSpec[]>("/commands");
export const runCommand = <R = Record<string, unknown>,>(name: string, payload: Record<string, unknown>) =>
  post<CommandOutcome<R>>(`/commands/${encodeURIComponent(name)}`, payload);
export const getConfig = () => get<CompanyConfig>("/config");

/* ------------------------------------------------------------------ today / reports */

export const getToday = () => get<Today>("/today");
export const getDashboard = (months = 6) => get<Dashboard>("/reports/dashboard", { months });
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
export const listInspections = (status?: InspectionStatus | "rejected") => get<InspectionList>("/inventory/inspections", { status });
export const getInspection = (id: string) => get<InspectionLotDetail>(`/inventory/inspections/${id}`);
export const listStockCounts = (status?: StockCountStatus) => get<StockCountRow[]>("/inventory/counts", { status });
export const getStockCount = (id: string) => get<StockCountDetail>(`/inventory/counts/${id}`);
export const getStockStatement = (opts: { start?: string; end?: string; warehouse?: string; q?: string } = {}) => get<StockStatement>("/inventory/reports/statement", opts);
export const getStockAgeing = (warehouse?: string) => get<StockAgeing>("/inventory/reports/ageing", { warehouse });
export const getInventoryDocJournals = (kind: "entry" | "inspection" | "count", id: string) => get<JournalDetail[]>(`/inventory/docs/${kind}/${id}/journals`);

/* ------------------------------------------------------------------ manufacturing */

export const getMfgOverview = () => get<MfgOverview>("/mfg/overview");
export const listBoms = (opts: { item?: string; include_inactive?: boolean } = {}) =>
  get<BomSummary[]>("/mfg/boms", { item: opts.item, include_inactive: opts.include_inactive ? true : undefined });
export const getBom = (code: string) => get<BomDetail>(`/mfg/boms/${encodeURIComponent(code)}`);
export const listWorkOrders = (opts: { status?: WorkOrderFilter; item?: string; limit?: number } = {}) => get<WorkOrderSummary[]>("/mfg/work-orders", opts);
export const getWorkOrder = (id: string) => get<WorkOrderDetail>(`/mfg/work-orders/${encodeURIComponent(id)}`);
export const getMfgPlan = (horizonDays?: number) => get<MfgPlan>("/mfg/plan", { horizon_days: horizonDays });
export const getWipCheck = () => get<WipCheck>("/mfg/wip");
export const listWorkCentres = () => get<WorkCentreList>("/mfg/work-centres");
export const getCapacity = (weeks?: number) => get<CapacityPlan>("/mfg/capacity", { weeks });
export const getDispatchQueue = (code: string) => get<DispatchQueue>(`/mfg/work-centres/${encodeURIComponent(code)}/queue`);

/* ------------------------------------------------------------------ HR and payroll */

export const getHrOverview = () => get<HrOverview>("/hr/overview");
export const listEmployees = (opts: { status?: "active" | "exited" } = {}) => get<EmployeeSummary[]>("/hr/employees", opts);
export const getEmployee = (code: string) => get<EmployeeDetail>(`/hr/employees/${encodeURIComponent(code)}`);
export const listLeave = (opts: { status?: LeaveStatus; employee?: string } = {}) => get<LeaveEntry[]>("/hr/leave", opts);
export const listPayrollRuns = (opts: { include_cancelled?: boolean } = {}) =>
  get<PayrollRunSummary[]>("/hr/payroll-runs", { include_cancelled: opts.include_cancelled ? true : undefined });
export const getPayrollRun = (id: string) => get<PayrollRunDetail>(`/hr/payroll-runs/${encodeURIComponent(id)}`);
export const getStatutory = () => get<StatutoryReport>("/hr/statutory");
export const getAccessReview = () => get<AccessReview>("/org/access");
export const getOrgStructure = () => get<OrgStructure>("/org/structure");
export const getKeyControls = () => get<KeyControls>("/org/controls");
export const addMember = (payload: { email: string; roles: string[]; reason: string }) => runCommand<{ id: string; name: string; roles: string[] }>("access.add_member", payload);
export const setRoles = (payload: { user_id: string; roles: string[]; reason: string }) =>
  runCommand<{ id: string; name: string; roles: string[]; new_conflicts: string[] }>("access.set_roles", payload);
export const signOutMember = (payload: { user_id: string; reason: string }) => runCommand<{ name: string; ended: number }>("access.sign_out_member", payload);
/** This company's background jobs, newest first. */
export const getJobs = (status?: JobStatus) => get<JobList>("/jobs", { status });
export const retryJob = (job_id: string) => runCommand<{ status: string }>("jobs.retry", { job_id });
export const cancelJob = (job_id: string) => runCommand<{ status: string }>("jobs.cancel", { job_id });
export const removeMember = (payload: { user_id: string; reason: string }) => runCommand<{ id: string; name: string }>("access.remove_member", payload);
export const acceptRisk = (payload: { subject: string; rule_id: string; mitigation: string; review_by: string }) =>
  runCommand<{ id: string; name: string; rule: string; review_by: string }>("access.accept_risk", payload);
export const revokeAcceptance = (payload: { acceptance_id: string; reason: string }) => runCommand<{ id: string }>("access.revoke_acceptance", payload);
export const getAdvances = (opts: { status?: AdvanceStatus } = {}) => get<AdvancesReport>("/hr/advances", opts);
export const previewFullFinal = (code: string, opts: { carried_leave_days?: string; notice_short_days?: number } = {}) =>
  get<FullFinalPreview>(`/hr/employees/${encodeURIComponent(code)}/full-final`, opts);

/* ------------------------------------------------------------------ projects */

export const getProjectsOverview = () => get<ProjectsOverview>("/proj/overview");
export const listProjects = (opts: { status?: ProjectFilter } = {}) => get<ProjectSummary[]>("/proj/projects", opts);
export const getProject = (code: string) => get<ProjectDetail>(`/proj/projects/${encodeURIComponent(code)}`);
export const listTime = (opts: { status?: TimeStatus; project?: string; employee?: string; since?: string } = {}) => get<TimeEntry[]>("/proj/time", opts);

/* ------------------------------------------------------------------ GST */

export const getGstOverview = () => get<GstOverview>("/gst/overview");
export const listEInvoices = (opts: { status?: EInvoiceStatus; days?: number } = {}) => get<EInvoiceList>("/gst/einvoices", opts);
export const getEInvoice = (invoiceId: string) => get<EInvoiceDetail>(`/gst/einvoices/${encodeURIComponent(invoiceId)}`);
export const getGstr1 = (period: string) => get<Gstr1Summary>("/gst/gstr1", { period });
/** A return's JSON for the portal, as a file. */
async function downloadReturn(kind: "GSTR1" | "GSTR3B", period: string): Promise<{ blob: Blob; filename: string }> {
  const { blob, filename } = await download(`/gst/${kind.toLowerCase()}/${encodeURIComponent(period)}.json`);
  if (filename) return { blob, filename };
  // Without the header, name it the way the server does, from the GSTIN inside the file.
  let gstin = "";
  try {
    const body = JSON.parse(await blob.text()) as { gstin?: unknown };
    gstin = typeof body.gstin === "string" ? body.gstin.replace(/[^0-9A-Z]/g, "") : "";
  } catch {
    /* keep the plain name */
  }
  return { blob, filename: `${kind}_${gstin || "company"}_${period.replace("-", "")}.json` };
}
/** The GSTR-1 JSON for the portal's offline tool, as a file. */
export const downloadGstr1 = (period: string) => downloadReturn("GSTR1", period);
export const getGstr3b = (period: string) => get<Gstr3b>("/gst/gstr3b", { period });
/** The GSTR-3B JSON in the portal's layout, as a file. */
export const downloadGstr3b = (period: string) => downloadReturn("GSTR3B", period);
export const listEWayBills = (opts: { days?: number } = {}) => get<EWayList>("/gst/eway-bills", opts);
export const getEWayBill = (id: string) => get<EWayDetail>(`/gst/eway-bills/${encodeURIComponent(id)}`);
export const listInward = (opts: { period?: string; q?: string } = {}) => get<InwardList>("/gst/inward", opts);
export const listGstr2bPeriods = () => get<Gstr2bPeriod[]>("/gst/gstr2b");
export const getGstr2b = (period: string) => get<Gstr2bView>(`/gst/gstr2b/${encodeURIComponent(period)}`);
export const listGstReturns = (months = 12) => get<GstReturnRow[]>("/gst/returns", { months });
export const getTds = (fy?: string) => get<TdsReport>("/gst/tds", { fy });

/* ------------------------------------------------------------------ banking and imports */

export const listBankAccounts = () => get<BankAccount[]>("/conn/accounts");
export const listBankStatements = (opts: { account?: string } = {}) => get<BankStatementSummary[]>("/conn/bank/statements", opts);
export const getBankStatement = (id: string) => get<BankStatementDetail>(`/conn/bank/statements/${encodeURIComponent(id)}`);
export const listImports = () => get<ImportRecord[]>("/conn/imports");
/** Reads a Tally masters export and says what an import would do. Changes nothing. */
export const previewTally = (payload: { content: string; accounts?: Record<string, string> }) => post<TallyPreview>("/conn/tally/preview", payload);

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

type DocListMap = { quotes: Quote; sales_orders: SalesOrder; invoices: Invoice; credit_notes: CreditNote };
export const listDocs = <K extends DocKind>(kind: K, opts: { status?: string; customer_id?: string } = {}) =>
  get<DocListMap[K][]>(`/docs/${kind}`, opts);
export const getDoc = (kind: DocKind, id: string) => get<DocDetail>(`/docs/${kind}/${id}`);
export const getDocFlow = (kind: FlowKind, id: string) => get<{ nodes: FlowNode[] }>(`/docs/${kind}/${id}/flow`);
export const getJourney = (kind: "sales_orders" | "invoices", id: string) => get<Journey>(`/docs/${kind}/${id}/journey`);
export const getDocJournals = (kind: DocKind, id: string) => get<JournalDetail[]>(`/docs/${kind}/${id}/journals`);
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

export const recordPayment = (payload: {
  customer_id: string;
  amount: string;
  date?: string | null;
  mode: string;
  reference?: string;
  tds_amount?: string;
  tds_section?: string;
  on_account?: boolean;
  allocations?: { invoice_id: string; amount: string }[];
}) =>
  runCommand<DocRef>("o2c.record_payment", payload);

export interface ChargeInput {
  kind: "freight" | "packing" | "insurance" | "other";
  amount: string;
  description?: string;
}
export interface NoteLineInput {
  invoice_line_id: string;
  qty: string;
  rate?: string;
}
export const createDelivery = (payload: {
  sales_order_id: string;
  date?: string | null;
  lines?: { so_line_id: string; qty: string }[];
  transporter?: string;
  vehicle_no?: string;
  warehouse?: string | null;
}) => runCommand<DocRef>("o2c.create_delivery", payload);
export const submitDelivery = (deliveryId: string) => runCommand<DocRef>("o2c.submit_delivery", { delivery_id: deliveryId });
export const createInvoice = (payload: { sales_order_id: string; basis?: "delivered" | "ordered"; charges?: ChargeInput[]; date?: string | null; notes?: string }) =>
  runCommand<DocRef>("o2c.create_invoice", payload);
export const submitInvoice = (invoiceId: string) => runCommand<DocRef>("o2c.submit_invoice", { invoice_id: invoiceId });
export const cancelInvoice = (invoiceId: string, reason: string) => runCommand<DocRef>("o2c.cancel_invoice", { invoice_id: invoiceId, reason });
export const createCreditNote = (payload: {
  invoice_id: string;
  reason: "return" | "price" | "discount" | "damaged" | "other";
  lines: NoteLineInput[];
  restock?: boolean | null;
  warehouse?: string | null;
  date?: string | null;
  notes?: string;
}) => runCommand<DocRef>("o2c.create_credit_note", payload);
export const submitCreditNote = (id: string) => runCommand<DocRef>("o2c.submit_credit_note", { credit_note_id: id });
export const cancelCreditNote = (id: string, reason: string) => runCommand<DocRef>("o2c.cancel_credit_note", { credit_note_id: id, reason });
export const createDebitNote = (payload: {
  invoice_id: string;
  reason: "price" | "short_billed" | "charges" | "other";
  lines: NoteLineInput[];
  charges: ChargeInput[];
  date?: string | null;
  notes?: string;
}) => runCommand<DocRef>("o2c.create_debit_note", payload);
export const applyCredit = (payload: { customer_id: string; payment_id?: string; credit_note_id?: string; allocations?: { invoice_id: string; amount: string }[] }) =>
  runCommand<DocRef>("o2c.apply_credit", payload);

export const setAutonomy = (payload: { agent: string; action: string; level: Level; reason: string }) =>
  runCommand<{ id: string; status: Level; from: Level }>("agents.set_autonomy", payload);

export interface JournalLineIn {
  account: string;
  debit: string;
  credit: string;
  note?: string;
  cost_centre?: string | null;
}

export const postJournal = (payload: { date?: string | null; memo: string; reference?: string; lines: JournalLineIn[]; reverse_on?: string | null }) =>
  runCommand<PostedJournal>("gl.post_journal", payload);

/* fixed assets */
export const getAssetRegister = (status?: string) => get<AssetRegister>(`/gl/assets${status ? `?status=${status}` : ""}`);
export const getAsset = (id: string) => get<AssetDetail>(`/gl/assets/${id}`);
export const getDepreciationPreview = (periodEnd: string) => get<DepreciationPreview>(`/gl/assets/preview?period_end=${periodEnd}`);
export interface NewAssetIn extends Record<string, unknown> {
  name: string;
  class_code: string;
  cost: string;
  put_to_use: string;
  residual?: string | null;
  life_months?: number | null;
  method?: "slm" | "wdv" | null;
  wdv_rate?: string | null;
  location?: string;
  serial_no?: string;
  custodian?: string;
  supplier?: string;
  notes?: string;
  cost_centre?: string | null;
}
export const createAsset = (payload: NewAssetIn) => runCommand<{ id: string; number: string; status: string; residual: Money }>("gl.create_asset", payload);
export const capitaliseAsset = (payload: { asset_id: string; date?: string | null; credit_account?: string | null }) =>
  runCommand<{ id: string; number: string; journal: string; cost: Money }>("gl.capitalise_asset", payload);
export const runDepreciation = (periodEnd: string) =>
  runCommand<{ id: string; number: string; total: Money; assets: number; journal: string | null }>("gl.run_depreciation", { period_end: periodEnd });
export const disposeAsset = (payload: { asset_id: string; date?: string | null; kind: "sale" | "scrap" | "lost"; proceeds?: string; proceeds_account?: string | null; reason: string }) =>
  runCommand<{ id: string; number: string; journal: string; book_value: Money; depreciation_to_date: Money; gain: Money }>("gl.dispose_asset", payload);

/* recurring journals */
export const listRecurring = () => get<RecurringList>("/gl/recurring");
export const getRecurringEntries = (id: string) => get<JournalDetail[]>(`/gl/recurring/${id}/entries`);
export const createRecurring = (payload: {
  name: string;
  memo: string;
  lines: JournalLineIn[];
  frequency: "monthly" | "quarterly" | "yearly";
  day: number;
  start_date: string;
  end_date?: string | null;
  auto_reverse: boolean;
}) => runCommand<{ id: string; name: string; next_date: ISODate; total: Money }>("gl.create_recurring_journal", payload);
export const updateRecurring = (payload: { id: string; action: "pause" | "resume" | "end"; reason?: string }) =>
  runCommand<{ id: string; status: string; next_date: ISODate | null }>("gl.update_recurring_journal", payload);
export const postDueJournals = () =>
  runCommand<{ posted: { name: string; number: string; date: ISODate; total: Money }[]; reversed: { number: string; reverses: string; date: ISODate }[]; held: string[] }>(
    "gl.post_due_journals",
    {},
  );

/* cost centres and budgets */
export const getCostCentres = () => get<CostCentreList>("/gl/cost-centres");
export const getCostCentrePnl = (start: string, end: string) => get<CostCentrePnl>(`/gl/cost-centres/pnl?start=${start}&end=${end}`);
export const listBudgets = () => get<BudgetRow[]>("/gl/budgets");
export const getBudget = (id: string) => get<BudgetDetail>(`/gl/budgets/${id}`);
export const getBudgetActuals = (p: { fy_start?: string; through?: string; centre?: string | null }) => {
  const q = new URLSearchParams();
  if (p.fy_start) q.set("fy_start", p.fy_start);
  if (p.through) q.set("through", p.through);
  if (p.centre) q.set("centre", p.centre);
  const qs = q.toString();
  return get<BudgetVsActual>(`/gl/budgets/actuals${qs ? `?${qs}` : ""}`);
};
export const suggestBudget = (fyStart: string, uplift: number) => get<BudgetSuggest>(`/gl/budgets/suggest?fy_start=${fyStart}&uplift=${uplift}`);
export const createCostCentre = (payload: { code: string; name: string; kind: "cost" | "profit"; parent?: string | null; manager?: string }) =>
  runCommand<{ id: string; code: string; name: string; kind: string; parent: string | null }>("gl.create_cost_centre", payload);
export const updateCostCentre = (payload: { code: string; name?: string; manager?: string; parent?: string; is_active?: boolean }) =>
  runCommand<{ code: string; name: string; manager: string; parent: string | null; is_active: boolean }>("gl.update_cost_centre", payload);
export const saveBudget = (payload: { fy_start: string; name?: string; notes?: string; lines: { account: string; cost_centre?: string | null; months?: string[]; annual?: string }[] }) =>
  runCommand<{ id: string; name: string; version: number; status: string; lines: number; total: Money; in_force: number | null }>("gl.save_budget", payload);
export const approveBudget = (payload: { id: string; note?: string }) =>
  runCommand<{ id: string; version: number; status: string; superseded: number[] }>("gl.approve_budget", payload);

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
  reason_code?: ReasonCode;
  lines: StockEntryLineIn[];
}) => runCommand<StockEntryRef>("inv.create_stock_entry", payload);

export const submitStockEntry = (entryId: string) => runCommand<StockEntryRef>("inv.submit_stock_entry", { entry_id: entryId });

export const cancelStockEntry = (payload: { entry_id: string; reason: string }) => runCommand<StockEntryRef>("inv.cancel_stock_entry", payload);

export const setItemStock = (payload: {
  item_id: string;
  is_stock_item?: boolean;
  has_batch?: boolean;
  shelf_life_days?: number | null;
  reorder_level?: string | null;
  reorder_qty?: string | null;
  lead_time_days?: number | null;
  inspect_on_receipt?: boolean;
}) => runCommand<Record<string, unknown>>("inv.set_item_stock", payload);
export const recordInspection = (payload: {
  lot_id: string;
  accepted_qty: string;
  rejected_qty: string;
  checks: InspectionCheckResult[];
  defect: string;
  notes: string;
}) => runCommand<{ id: string; number: string; status: InspectionStatus }>("inv.record_inspection", payload);
export const scrapRejected = (payload: { lot_id: string; qty: string; reason: string; date?: string }) =>
  runCommand<{ id: string; number: string; value: Money; journal?: string }>("inv.scrap_rejected", payload);
export const createStockCount = (payload: { warehouse?: string; date?: string; items?: { item_id: string }[]; notes?: string }) =>
  runCommand<{ id: string; number: string; lines: number }>("inv.create_stock_count", payload);
export const enterCounts = (payload: { count_id: string; lines: { line_id: string; counted_qty: string; notes?: string }[] }) =>
  runCommand<{ id: string; number: string; status: StockCountStatus; lines_left: number }>("inv.enter_counts", payload);
export const postStockCount = (countId: string) => runCommand<{ id: string; number: string; differences: number; gain_value: Money; loss_value: Money }>("inv.post_stock_count", { count_id: countId });
export const cancelStockCount = (payload: { count_id: string; reason: string }) => runCommand<{ id: string; number: string }>("inv.cancel_stock_count", payload);

/* ------------------------------------------------------------------ manufacturing commands */

export interface BomLineIn {
  sku: string;
  qty: string;
  scrap_pct?: string;
}

export interface OperationIn {
  seq?: number;
  work_centre: string;
  description: string;
  setup_minutes?: string;
  run_minutes?: string;
}

export const createBom = (payload: {
  sku: string;
  code?: string;
  output_qty?: string;
  conversion_cost?: string;
  lines: BomLineIn[];
  operations?: OperationIn[];
  make_default?: boolean;
  notes?: string;
}) => runCommand<BomRef>("mfg.create_bom", payload);

export const setBomStatus = (payload: { code: string; is_default?: boolean; is_active?: boolean; reason: string }) =>
  runCommand<BomRef>("mfg.set_bom_status", payload);

export const createWorkOrder = (payload: {
  sku: string;
  qty: string;
  bom?: string;
  date?: string;
  due_date?: string;
  sales_order_id?: string;
  notes?: string;
}) => runCommand<WorkOrderRef>("mfg.create_work_order", payload);

export const releaseWorkOrder = (workOrderId: string) => runCommand<WorkOrderRef>("mfg.release_work_order", { work_order_id: workOrderId });

export interface MaterialQtyIn {
  sku: string;
  qty: string;
  batch_no?: string;
}

/** Leave lines out to issue everything the order still needs. */
export const issueMaterials = (payload: { work_order_id: string; lines?: MaterialQtyIn[]; date?: string }) =>
  runCommand<WorkOrderRef>("mfg.issue_materials", payload);

export const returnMaterials = (payload: { work_order_id: string; lines: MaterialQtyIn[]; date?: string }) =>
  runCommand<WorkOrderRef>("mfg.return_materials", payload);

export const completeWorkOrder = (payload: { work_order_id: string; qty: string; date?: string; batch_no?: string; mfg_date?: string; expiry_date?: string }) =>
  runCommand<WorkOrderRef>("mfg.complete_work_order", payload);

export const closeWorkOrder = (payload: { work_order_id: string; reason: string; date?: string }) => runCommand<WorkOrderRef>("mfg.close_work_order", payload);

export const cancelWorkOrder = (payload: { work_order_id: string; reason: string }) => runCommand<WorkOrderRef>("mfg.cancel_work_order", payload);

export interface WorkCentreRef {
  code: string;
  name: string;
  rate: Money;
  is_active: boolean;
}

export interface WorkCentreIn {
  code: string;
  name?: string;
  cost_centre?: string;
  hours_per_day?: string;
  days_per_week?: number;
  labour_rate?: string;
  overhead_rate?: string;
  notes?: string;
}

export const createWorkCentre = (payload: WorkCentreIn) => runCommand<WorkCentreRef>("mfg.create_work_centre", { ...payload });
export const updateWorkCentre = (payload: WorkCentreIn & { clear_cost_centre?: boolean; is_active?: boolean }) =>
  runCommand<WorkCentreRef>("mfg.update_work_centre", { ...payload });

/** An empty list of operations with a conversion cost takes the routing off. */
export const setBomRouting = (payload: { code: string; operations: OperationIn[]; conversion_cost?: string; reason: string }) =>
  runCommand<{ code: string; operations: number; conversion_per_unit: Money; unit_cost: Money | null }>("mfg.set_bom_routing", payload);

export interface ConfirmationRef {
  id: string;
  number: string;
  seq: number;
  status: string;
  hours: Decimal;
  cost: Money;
  qty_good: Decimal;
  wip: Money;
}

export const confirmOperation = (payload: {
  work_order_id: string;
  seq: number;
  qty_good?: string;
  qty_scrap?: string;
  scrap_reason?: string;
  setup_hours?: string;
  run_hours?: string;
  final?: boolean;
  operator?: string;
  note?: string;
  date?: string;
}) => runCommand<ConfirmationRef>("mfg.confirm_operation", payload);

export const cancelConfirmation = (payload: { confirmation_id: string; reason: string }) =>
  runCommand<{ number: string; seq: number; status: string; wip: Money }>("mfg.cancel_confirmation", payload);

/* ------------------------------------------------------------------ GST commands */

export interface EInvoiceRef {
  id: UUID;
  number: string;
  status: EInvoiceStatus;
  errors?: string[];
  irn?: string;
  ack_no?: string;
  ack_at?: string | null;
  mode?: string;
}

export const prepareEInvoice = (invoiceId: string) => runCommand<EInvoiceRef>("gst.prepare_einvoice", { invoice_id: invoiceId });
export const generateIrn = (invoiceId: string) => runCommand<EInvoiceRef>("gst.generate_irn", { invoice_id: invoiceId });
export const cancelEInvoice = (payload: { invoice_id: string; reason: IrnCancelReason; remark: string }) => runCommand<EInvoiceRef>("gst.cancel_einvoice", payload);
export const prepareCreditNoteEInvoice = (creditNoteId: string) => runCommand<EInvoiceRef>("gst.prepare_credit_note_einvoice", { credit_note_id: creditNoteId });
export const generateCreditNoteIrn = (creditNoteId: string) => runCommand<EInvoiceRef>("gst.generate_credit_note_irn", { credit_note_id: creditNoteId });

export const generateEWayBill = (payload: {
  invoice_id: string;
  distance_km: number;
  transport_mode: TransportMode;
  vehicle_no?: string | null;
  transporter_gstin?: string | null;
  transporter_name?: string;
  transport_doc_no?: string | null;
  transport_doc_date?: string | null;
  from_place?: string;
  to_place?: string;
  to_pincode: string;
}) => runCommand<EWayRef>("gst.generate_eway_bill", payload);
export const updateEWayVehicle = (payload: { eway_bill_id: string; vehicle_no: string; reason: VehicleReason; place: string; remark?: string }) =>
  runCommand<EWayRef>("gst.update_eway_vehicle", payload);
export const extendEWayBill = (payload: { eway_bill_id: string; remaining_km: number; place: string; reason: ExtendReason; remark?: string }) =>
  runCommand<EWayRef>("gst.extend_eway_bill", payload);
export const cancelEWayBill = (payload: { eway_bill_id: string; reason: EWayCancelReason; remark: string }) => runCommand<EWayRef>("gst.cancel_eway_bill", payload);

export interface RefundRef {
  id: UUID;
  number: string;
  status: string;
  amount: Money;
  source?: string;
  left?: Money;
}
export const refundCustomer = (payload: {
  customer_id: string;
  payment_id?: string;
  credit_note_id?: string;
  amount: string;
  date?: string;
  mode: RefundMode;
  reference?: string;
  reason: string;
}) => runCommand<RefundRef>("o2c.refund_customer", payload);
export const recordSupplierRefund = (payload: { source: "payment" | "debit_note"; source_id: string; amount: string; date?: string; mode: RefundMode; reference?: string; reason: string }) =>
  runCommand<RefundRef>("p2p.record_supplier_refund", payload);

export const recordInwardInvoice = (payload: {
  supplier_gstin: string;
  supplier_name: string;
  number: string;
  date: string;
  place_of_supply?: string | null;
  taxable: string;
  igst?: string;
  cgst?: string;
  sgst?: string;
  cess?: string;
  reverse_charge?: boolean;
  itc_eligible?: boolean;
  reference?: string;
  notes?: string;
}) => runCommand<{ id: UUID; number: string; status: string; total: string }>("gst.record_inward_invoice", payload);

export const importGstr2b = (payload: { data: Record<string, unknown>; file_name: string }) =>
  runCommand<{ id: UUID; number: string; status: string; lines?: number; counts?: Record<string, number>; itc_available?: string }>("gst.import_gstr2b", payload);

export const resolve2bLine = (payload: { line_id: string; action: "link" | "accept_difference" | "ignore"; inward_id?: string; note: string }) =>
  runCommand<{ id: UUID; number: string; status: string }>("gst.resolve_2b_line", payload);

export const markReturnFiled = (payload: { kind: GstReturnKind; period: string; filed_on: string; arn: string }) =>
  runCommand<{ id: UUID; number: string; status: string; days_late: number }>("gst.mark_return_filed", payload);

/* ------------------------------------------------------------------ configuration */

/** Read a description of the company and return the setup it implies. Nothing changes. */
export const previewSetup = (text: string) => post<SetupPlan>("/setup/preview", { text });

/** Apply a setup plan. Destructive, so it can wait in the inbox for an approval. */
export const applySetup = (payload: { pack: string; overrides: Record<string, unknown>; reason: string }) =>
  runCommand<AppliedSetup>("setup.apply", payload);

/** Hand the description to the Setup agent, which proposes setup.apply into the Inbox. */
export const sendToSetupAgent = (text: string) => runAgent("setup", { type: "manual", text });

export const setApprovalRule = (payload: { rule: ApprovalRuleIn; reason: string } | { remove: string; reason: string }) =>
  runCommand<ApprovalRuleChange>("setup.set_approval_rule", payload);

export const setCustomField = (payload: {
  doc: CustomFieldDoc;
  key: string;
  type?: CustomFieldType;
  choices?: string[];
  max_length?: number;
  remove?: boolean;
  reason: string;
}) => runCommand<CustomFieldChange>("setup.set_custom_field", payload);

/* ------------------------------------------------------------------ trust and agent studio */

export const getTrust = () => get<TrustOverview>("/trust");
export const getTrustAgent = (name: string) => get<TrustDetail>(`/trust/${encodeURIComponent(name)}`);

/** Only the fields present change; null clears max_amount or daily_cap. */
export const setLimits = (payload: SetLimitsIn) => runCommand<LimitsChange>("agents.set_limits", { ...payload });

/** Plan as usual and say what governance would do. Nothing runs and nothing reaches the inbox. */
export const shadowRun = (name: string, body: ShadowRequest) => post<ShadowResult>(`/agents/${encodeURIComponent(name)}/shadow`, body);

export const getAgentEvals = (name: string) => get<AgentEvals>(`/agents/${encodeURIComponent(name)}/evals`);

/* ------------------------------------------------------------------ HR and payroll commands */

export interface EmployeeIn {
  code?: string;
  name: string;
  email?: string;
  department: string;
  cost_centre?: string;
  designation: string;
  manager_code?: string;
  join_date: string;
  state_code?: string;
  gender?: "female" | "male" | "other";
  pan?: string;
  uan?: string;
  esic_no?: string;
  pf_member: boolean;
  esi_member: boolean;
  salary?: SalaryIn;
  notes?: string;
}

export const createEmployee = (payload: EmployeeIn) => runCommand<EmployeeRef>("hr.create_employee", { ...payload });
export const updateEmployee = (payload: { code: string } & Partial<Omit<EmployeeIn, "code" | "join_date" | "salary">>) =>
  runCommand<EmployeeRef>("hr.update_employee", payload);
export const setSalary = (payload: { code: string; effective_from: string; reason: string } & SalaryIn) => runCommand<EmployeeRef>("hr.set_salary", { ...payload });
export const exitEmployee = (payload: { code: string; exit_date: string; reason: string }) => runCommand<EmployeeRef>("hr.exit_employee", payload);
export const requestLeave = (payload: { code: string; kind: string; from_date: string; to_date: string; half_day: boolean; reason: string }) =>
  runCommand<LeaveRef>("hr.request_leave", payload);
export const decideLeave = (payload: { leave_id: string; approve: boolean; note: string }) => runCommand<LeaveRef>("hr.decide_leave", payload);
export const cancelLeave = (leaveId: string) => runCommand<LeaveRef>("hr.cancel_leave", { leave_id: leaveId });
export const createPayrollRun = (payload: { period: string; notes?: string }) => runCommand<PayrollRunRef>("hr.create_payroll_run", payload);
export const submitPayrollRun = (runId: string) => runCommand<PayrollRunRef>("hr.submit_payroll_run", { run_id: runId });
export const payPayrollRun = (payload: { run_id: string; paid_on?: string }) => runCommand<PayrollRunRef>("hr.pay_payroll_run", payload);
export const cancelPayrollRun = (payload: { run_id: string; reason: string }) => runCommand<PayrollRunRef>("hr.cancel_payroll_run", payload);
export interface AdvanceRef {
  id: string;
  number: string;
  amount: Money;
  emi: Money;
  balance: Money;
  status: AdvanceStatus;
  months?: number;
  journal_entry?: string;
}
export interface FullFinalRef {
  id: string;
  number: string;
  status: "settled" | "paid";
  net: Money;
  journal_entry?: string;
}
export const giveAdvance = (payload: {
  code: string;
  kind: AdvanceKind;
  amount: string;
  emi: string;
  given_on?: string;
  start_period?: string;
  reason: string;
}) => runCommand<AdvanceRef>("hr.give_advance", payload);
export const cancelAdvance = (payload: { loan_id: string; reason: string }) => runCommand<AdvanceRef>("hr.cancel_advance", payload);
export const settleFullFinal = (payload: { code: string; date?: string; carried_leave_days: string; notice_short_days: number; notes: string }) =>
  runCommand<FullFinalRef>("hr.settle_full_final", payload);
export const payFullFinal = (payload: { settlement_id: string; paid_on?: string; reference: string }) =>
  runCommand<FullFinalRef>("hr.pay_full_final", payload);
export const payStatutory = (payload: { kind: StatutoryKind; period: string; amount: string; paid_on?: string; reference: string }) =>
  runCommand<StatutoryPaymentRef>("hr.pay_statutory", payload);

/* ------------------------------------------------------------------ project commands */

export interface ProjectMemberIn {
  employee: string;
  bill_rate?: string;
  role?: string;
}

export interface MilestoneIn {
  name: string;
  due_date?: string;
  amount?: string;
}

export interface ProjectIn {
  code?: string;
  name: string;
  customer?: string;
  billing: ProjectBilling;
  start_date: string;
  end_date?: string;
  manager?: string;
  item?: string;
  contract_value?: string;
  budget_hours?: string;
  budget_cost?: string;
  members?: ProjectMemberIn[];
  milestones?: MilestoneIn[];
  notes?: string;
}

export const createProject = (payload: ProjectIn) => runCommand<ProjectRef>("proj.create_project", { ...payload });
export const setProjectStatus = (payload: { code: string; status: ProjectStatus; reason: string }) => runCommand<ProjectRef>("proj.set_status", payload);
export const completeMilestone = (payload: { milestone_id: string; done_on?: string }) => runCommand<ProjectRef>("proj.complete_milestone", payload);
/** Without employee the hours are the logger's own; billable defaults from the project's billing. */
export const logTime = (payload: { code: string; date: string; hours: string; task?: string; billable?: boolean; employee?: string }) =>
  runCommand<TimeEntryRef>("proj.log_time", payload);
/** A rejection needs a note. */
export const decideTime = (payload: { entry_ids: string[]; approve: boolean; note: string }) => runCommand<TimeDecision>("proj.decide_time", payload);
export const recordProjectExpense = (payload: {
  code: string;
  date?: string;
  description: string;
  amount: string;
  billable: boolean;
  paid_from: "bank" | "cash";
  reference?: string;
}) => runCommand<ProjectExpenseRef>("proj.record_expense", payload);
/** Drafts a GST invoice for what is ready to bill. Nothing posts until it is submitted. */
export const createProjectInvoice = (payload: { code: string; upto?: string }) => runCommand<ProjectInvoiceRef>("proj.create_invoice", payload);

/* ------------------------------------------------------------------ banking commands */

/** A CSV statement read as text in the browser, at most 5 MB. */
export const importBankStatement = (payload: { account?: string; filename: string; content: string; date_order?: DateOrder }) =>
  runCommand<BankStatementImported>("conn.import_bank_statement", payload);
export const autoMatchBank = (statementId: string) => runCommand<BankAutoMatch>("conn.auto_match_bank", { statement_id: statementId });
export const matchBankLine = (payload: { line_id: string; journal_line_id: string; note?: string }) => runCommand<Record<string, unknown>>("conn.match_bank_line", payload);
/** The reason needs at least 3 characters. */
export const unmatchBankLine = (payload: { line_id: string; reason: string }) => runCommand<Record<string, unknown>>("conn.unmatch_bank_line", payload);
/** The reason needs at least 3 characters. */
export const ignoreBankLine = (payload: { line_id: string; reason: string }) => runCommand<Record<string, unknown>>("conn.ignore_bank_line", payload);

export interface TallyImportIn {
  filename: string;
  content: string;
  customers: boolean;
  items: boolean;
  opening_stock: boolean;
  opening_balances: boolean;
  /** Needed when either opening flag is on. */
  opening_date?: string;
  warehouse?: string;
  accounts: Record<string, string>;
}

export const importTally = (payload: TallyImportIn) => runCommand<TallyImported>("conn.import_tally", { ...payload });

/* ------------------------------------------------------------------ procure to pay */

export const listSuppliers = (q?: string) => get<SupplierSummary[]>("/p2p/suppliers", { q });
/** Bank details come back masked; nothing here can show a full account number. */
export const getSupplier = (id: string) => get<SupplierDetail>(`/p2p/suppliers/${encodeURIComponent(id)}`);
export const listPurchaseOrders = (opts: { status?: PurchaseOrderFilter; supplier_id?: string } = {}) => get<PurchaseOrderSummary[]>("/p2p/purchase-orders", opts);
export const getPurchaseOrder = (id: string) => get<PurchaseOrderDetail>(`/p2p/purchase-orders/${encodeURIComponent(id)}`);
export const listPurchaseBills = (opts: { status?: PurchaseBillFilter; supplier_id?: string } = {}) => get<PurchaseBillSummary[]>("/p2p/bills", opts);
export const getPurchaseBill = (id: string) => get<PurchaseBillDetail>(`/p2p/bills/${encodeURIComponent(id)}`);
export const getPayables = (withinDays?: number) => get<Payables>("/p2p/payables", { within_days: withinDays });
export const listSupplierPayments = (opts: { supplier_id?: string } = {}) => get<SupplierPayment[]>("/p2p/payments", opts);
export const getSupplierTds = () => get<SupplierTdsReport>("/p2p/tds");
export const listGoodsReceipts = (opts: { supplier_id?: string; q?: string } = {}) => get<GoodsReceiptRow[]>("/p2p/receipts", opts);
export const listPurchaseReturns = (opts: { supplier_id?: string } = {}) => get<PurchaseReturnSummary[]>("/p2p/returns", opts);
export const getPurchaseReturn = (id: string) => get<PurchaseReturnDetail>(`/p2p/returns/${encodeURIComponent(id)}`);
export const listSupplierDebitNotes = (opts: { status?: "open" | "applied"; supplier_id?: string } = {}) => get<SupplierDebitNoteSummary[]>("/p2p/debit-notes", opts);
export const getSupplierDebitNote = (id: string) => get<SupplierDebitNoteDetail>(`/p2p/debit-notes/${encodeURIComponent(id)}`);
export const getPurchaseDocFlow = (kind: PurchaseFlowKind, id: string) => get<{ nodes: FlowNode[] }>(`/p2p/docs/${kind}/${encodeURIComponent(id)}/flow`);
export const getPurchaseDocJournals = (kind: PurchaseFlowKind, id: string) => get<JournalDetail[]>(`/p2p/docs/${kind}/${encodeURIComponent(id)}/journals`);

/* ------------------------------------------------------------------ procure to pay commands */

export interface SupplierIn {
  name: string;
  gstin?: string;
  state_code?: string;
  pan?: string;
  email?: string;
  phone?: string;
  address?: string;
  payment_terms_days?: number;
  msme?: boolean;
  udyam_no?: string;
  tds_section?: string;
}

export const createSupplier = (payload: SupplierIn) => runCommand<SupplierCreated>("p2p.create_supplier", { ...payload });

/** Always needs a finance head. The account number goes to the server and is never shown back in full. */
export const setSupplierBank = (payload: { supplier_id: string; bank_name: string; account_number: string; ifsc: string; reason: string; confirmed_how: string }) =>
  runCommand<SupplierBankChanged>("p2p.set_supplier_bank", payload);

export interface PurchaseOrderLineIn {
  item_id?: string;
  sku?: string;
  qty: string;
  rate: string;
  description?: string;
}

export const createPurchaseOrder = (payload: {
  supplier_id: string;
  date?: string;
  expected_date?: string;
  warehouse?: string;
  notes?: string;
  lines: PurchaseOrderLineIn[];
}) => runCommand<PurchaseOrderRef>("p2p.create_purchase_order", payload);

export const submitPurchaseOrder = (poId: string) => runCommand<PurchaseOrderRef>("p2p.submit_purchase_order", { po_id: poId });
export const closePurchaseOrder = (payload: { po_id: string; reason: string }) => runCommand<PurchaseOrderRef>("p2p.close_purchase_order", payload);
export const cancelPurchaseOrder = (payload: { po_id: string; reason: string }) => runCommand<PurchaseOrderRef>("p2p.cancel_purchase_order", payload);

export interface ReceiveLineIn {
  po_line_id: string;
  qty: string;
  batch_no?: string;
}

export const receiveGoods = (payload: { po_id: string; date?: string; warehouse?: string; supplier_challan?: string; lines: ReceiveLineIn[] }) =>
  runCommand<GoodsReceiptRef>("p2p.receive_goods", payload);

/** One of po_line_id, sku or account; an expense (account) line needs its gst_rate. */
export interface BillLineIn {
  po_line_id?: string;
  /** A freight or clearing charge on this goods receipt: it goes into the cost of those goods. */
  receipt_id?: string;
  sku?: string;
  account?: string;
  description?: string;
  hsn?: string;
  qty?: string;
  rate: string;
  gst_rate?: string;
  /** Only on an expense (account) line. */
  cost_centre?: string | null;
}

export const createPurchaseBill = (payload: {
  supplier_id: string;
  supplier_invoice_no: string;
  supplier_invoice_date: string;
  date?: string;
  po_id?: string;
  reverse_charge?: boolean;
  itc_eligible?: boolean;
  tds_section?: string;
  stated_total?: string;
  notes?: string;
  lines: BillLineIn[];
}) => runCommand<PurchaseBillRef>("p2p.create_bill", payload);

export const submitPurchaseBill = (billId: string) => runCommand<PurchaseBillRef>("p2p.submit_bill", { bill_id: billId });
export const cancelPurchaseBill = (payload: { bill_id: string; reason: string }) => runCommand<PurchaseBillCancelled>("p2p.cancel_bill", payload);

/** Records money already paid. Helmos does not move money. */
export const recordSupplierPayment = (payload: {
  supplier_id: string;
  amount: string;
  date?: string;
  mode: SupplierPaymentMode;
  reference?: string;
  allocations?: { bill_id: string; amount: string }[];
  /** An advance: kept unapplied until it is set against a bill. */
  on_account?: boolean;
}) => runCommand<SupplierPaymentRef>("p2p.record_payment", payload);

/** Send goods back against a receipt; a billed quantity raises a debit note on its bill. */
export const returnGoods = (payload: {
  receipt_id: string;
  date?: string;
  reason: PurchaseReturnReason;
  supplier_note_no?: string;
  transporter?: string;
  vehicle_no?: string;
  notes?: string;
  lines: { receipt_line_id: string; qty: string }[];
}) => runCommand<PurchaseReturnRef>("p2p.return_goods", payload);

/** Reduce a booked bill for a price difference or a discount agreed after it was booked. */
export const raiseSupplierDebitNote = (payload: {
  bill_id: string;
  date?: string;
  reason: DebitNoteReason;
  supplier_note_no?: string;
  notes?: string;
  lines: { bill_line_id: string; qty: string; rate: string }[];
}) => runCommand<DebitNoteRef>("p2p.raise_debit_note", payload);

/** Set an advance or an open debit note against open bills; no new journal entry. */
export const applySupplierCredit = (payload: { source: "payment" | "debit_note"; source_id: string; date?: string; allocations?: { bill_id: string; amount: string }[] }) =>
  runCommand<SupplierCreditApplied>("p2p.apply_supplier_credit", payload);

/** Each bill paid in full, one payment per supplier, into the account on the supplier master. */
export const payBills = (payload: { bill_ids: string[]; date?: string; mode: Exclude<SupplierPaymentMode, "cash">; reference?: string }) =>
  runCommand<PayBillsResult>("p2p.pay_bills", payload);

export const depositTds = (payload: { period: string; date?: string; challan: string; mode: "bank" | "neft" | "rtgs" | "imps" | "upi" }) =>
  runCommand<TdsDeposited>("p2p.deposit_tds", payload);
