// Types for the Helmos API, derived from real sample responses.
// Money and quantities arrive as decimal strings ("3415.00"); keep them as strings
// and format at the edge.

export type Money = string;
export type Decimal = string;
export type ISODate = string; // 2026-12-11
export type ISODateTime = string; // 2026-12-11T07:20:20.328872Z
export type UUID = string;

export type Level = "L0" | "L1" | "L2" | "L3" | "L4";
export const LEVELS: Level[] = ["L0", "L1", "L2", "L3", "L4"];

/* ------------------------------------------------------------------ errors */

export interface ValidationIssue {
  loc: (string | number)[];
  msg: string;
  type: string;
  input?: unknown;
}

export interface ApiErrorBody {
  error: string;
  message: string;
  details?: { errors?: ValidationIssue[] } & Record<string, unknown>;
}

/* ------------------------------------------------------------------ auth */

export interface CompanyRef {
  slug: string;
  name: string;
  roles?: string[];
}

/** The session itself is in a cookie, so nothing here opens anything. */
export interface LoginResponse {
  company: CompanyRef;
  companies: CompanyRef[];
}

export interface SignInSession {
  id: UUID;
  current: boolean;
  kind: "browser" | "token";
  device: string;
  company: string;
  signed_in_at: ISODateTime;
  last_seen_at: ISODateTime;
  expires_at: ISODateTime;
}

export type JobStatus = "queued" | "running" | "done" | "failed" | "cancelled";

export interface BackgroundJob {
  id: UUID;
  kind: string;
  label: string;
  agent: string | null;
  status: JobStatus;
  attempts: number;
  max_attempts: number;
  created_at: ISODateTime;
  run_at: ISODateTime;
  finished_at: ISODateTime | null;
  last_error: string | null;
}

export interface JobList {
  counts: Partial<Record<JobStatus, number>>;
  jobs: BackgroundJob[];
}

/** GET /api/auth/providers: the ways in this server offers. */
export interface AuthProviders {
  password: boolean;
  google: boolean;
  signup: boolean;
  demo: boolean;
  password_reset_email: boolean;
}

export type CompanyPack = "trading" | "retail" | "manufacturing" | "services";

/** POST /api/auth/signup. Either password or google_ticket. */
export interface SignupIn {
  name: string;
  email: string;
  password?: string;
  google_ticket?: string;
  company_name: string;
  pack: CompanyPack;
  state_code: string;
}

export interface AuthMe {
  user: { id: UUID; name: string };
  company: { id: UUID; slug: string; name: string; pack: string };
  /** The made-up company, where the guided tour can place a practice order. */
  demo?: boolean;
  /** This server also runs the public demo, so nothing real belongs on it. */
  practice?: boolean;
  /** The companies this person can sign in to. */
  companies: CompanyRef[];
  roles: string[];
  permissions: string[];
  /** user:<id> -> full name of each colleague in this company. */
  people?: Record<string, string>;
  /** Areas this company uses; screens for the rest stay hidden. */
  modules?: { stock: boolean; make: boolean; buy: boolean; assets: boolean; budgets: boolean; people: boolean; projects: boolean };
}

/* ------------------------------------------------------------------ today / reports */

export interface MonthSummary {
  start: ISODate;
  end: ISODate;
  invoices: number;
  taxable: Money;
  gst: Money;
  gross: Money;
  collected: Money;
}

export interface TopOverdue {
  id: UUID;
  number: string;
  customer_name: string;
  outstanding: Money;
  overdue_days: number;
}

export interface Today {
  date: ISODate;
  inbox_open: number;
  /** Null where the role can't see the screen the figure comes from. */
  overdue: { amount: Money; invoices: number } | null;
  orders_today: { count: number; value: Money } | null;
  month: MonthSummary | null;
  agents_today: Record<string, number> | null;
  top_overdue: TopOverdue[] | null;
}

export type SalesReport = MonthSummary;

export type AgeingBucket = "current" | "1-30" | "31-60" | "61-90" | "90+";

export type AgeingRow = {
  customer_id: UUID;
  customer_name: string;
  total: Money;
} & Record<AgeingBucket, Money>;

export interface AgeingReport {
  as_of: ISODate;
  buckets: AgeingBucket[];
  rows: AgeingRow[];
  totals: Record<AgeingBucket, Money>;
  total: Money;
}

export interface TrialBalanceRow {
  account: string;
  name: string;
  type: string;
  debit: Money;
  credit: Money;
}

export interface TrialBalance {
  rows: TrialBalanceRow[];
  total_debit: Money;
  total_credit: Money;
  balanced: boolean;
}

/* ------------------------------------------------------------------ master data */

export interface Customer {
  id: UUID;
  code: string;
  name: string;
  gstin: string | null;
  state_code: string | null;
  email: string | null;
  phone: string | null;
  billing_address: string;
  credit_limit: Money;
  payment_terms_days: number;
  credit_hold: boolean;
  aliases: string[];
  extra: Record<string, unknown>;
  is_active: boolean;
  exposure: Money;
}

export interface OpenInvoice {
  id: UUID;
  number: string;
  date: ISODate;
  due_date: ISODate;
  grand_total: Money;
  outstanding: Money;
  status: string;
}

export interface OpenCredit {
  kind: "payment" | "credit_note";
  id: UUID;
  number: string;
  date: ISODate;
  amount: Money;
  /** What can still be paid back; tax the customer deducted never came in, so it is left out. */
  refundable?: Money;
}

export type RefundMode = "bank" | "neft" | "rtgs" | "imps" | "upi" | "cheque" | "cash";
export const REFUND_MODES: RefundMode[] = ["neft", "rtgs", "imps", "upi", "cheque", "bank", "cash"];

export interface RefundRow {
  id: UUID;
  number: string;
  date: ISODate;
  amount: Money;
  mode: RefundMode;
  reference: string;
  reason: string;
  source_kind: "payment" | "credit_note" | "debit_note";
  source: string | null;
  journal_entry_id: UUID | null;
  journal_entry: string | null;
  created_by: string;
}

export interface CustomerDetail extends Customer {
  open_invoices: OpenInvoice[];
  open_credits: OpenCredit[];
  unapplied_credit: Money;
  refunds?: RefundRow[];
}

export interface Item {
  id: UUID;
  sku: string;
  name: string;
  hsn: string;
  uom: string;
  rate: Money;
  gst_rate: Decimal;
  extra: Record<string, unknown>;
  is_active: boolean;
}

/* ------------------------------------------------------------------ documents */

export type DocKind = "quotes" | "sales_orders" | "invoices" | "credit_notes";
export type FlowKind = DocKind | "deliveries" | "payments";
export type PurchaseFlowKind = "purchase_orders" | "goods_receipts" | "purchase_returns" | "purchase_bills" | "supplier_debit_notes" | "supplier_payments";

export interface DocBase {
  id: UUID;
  number: string;
  date: ISODate;
  status: string;
  customer_id: UUID;
  customer_name: string;
  place_of_supply: string;
  subtotal: Money;
  cgst: Money;
  sgst: Money;
  igst: Money;
  round_off: Money;
  grand_total: Money;
  notes: string;
  created_by: string;
  created_at: ISODateTime;
}

export interface Quote extends DocBase {
  valid_until: ISODate | null;
}

/** What an order is waiting for, in one word. */
export type OrderStage = "to_confirm" | "to_send" | "to_bill" | "to_collect" | "done" | "cancelled";

export interface SalesOrder extends DocBase {
  stage?: OrderStage;
  owed?: Money;
  source: string;
  customer_ref: string;
  delivery_date: ISODate | null;
}

export interface Invoice extends DocBase {
  due_date: ISODate;
  outstanding: Money;
  overdue_days?: number;
  doc_kind?: "invoice" | "debit_note";
}

export interface CreditNote extends DocBase {
  reason: string;
  unapplied: Money;
  invoice_id: UUID;
}

export type AnyDoc = Quote | SalesOrder | Invoice | CreditNote;

export interface DocLine {
  id: UUID;
  line_no: number;
  item_id: UUID | null;
  sku: string | null;
  description: string;
  hsn: string;
  qty: Decimal;
  rate: Money;
  discount_pct: Decimal;
  gst_rate: Decimal;
  taxable: Money;
  cgst: Money;
  sgst: Money;
  igst: Money;
  delivered_qty?: Decimal;
  invoiced_qty?: Decimal;
  /** On an invoice: already taken back or credited by credit notes. */
  returned_qty?: Decimal;
  credited?: Money;
  /** On a credit note: the invoice line it corrects. */
  invoice_line_id?: UUID;
}

export interface DocCharge {
  kind: "freight" | "packing" | "insurance" | "other";
  description: string;
  gst_rate: Decimal;
  taxable: Money;
  cgst: Money;
  sgst: Money;
  igst: Money;
}

export interface FlowNode {
  kind: FlowKind | PurchaseFlowKind;
  id: UUID;
  number: string;
  date: ISODate;
  status: string;
  amount: Money | null;
  depth: number;
  current: boolean;
  doc_kind?: "invoice" | "debit_note";
  reason?: string;
  outstanding?: Money;
  applied?: Money;
  /** A freight or clearing bill that added cost to a goods receipt. */
  landed_cost?: boolean;
  journals: { id: UUID; number: string; source_type: string; reversal: boolean }[];
}

export interface AuditEvent {
  seq: number;
  at: ISODateTime;
  actor_type: "user" | "agent" | "system" | string;
  actor_id: string;
  actor_label: string;
  on_behalf_of: string | null;
  command: string;
  doc_type: string | null;
  doc_id: string | null;
  payload: Record<string, unknown>;
  hash: string;
}

export interface RelatedDoc {
  id: UUID;
  number: string;
  date?: ISODate;
  status: string;
  grand_total?: Money;
}

export interface DocDetail {
  id: UUID;
  number: string;
  date: ISODate;
  status: string;
  customer_id: UUID;
  customer_name: string;
  place_of_supply: string;
  subtotal: Money;
  cgst: Money;
  sgst: Money;
  igst: Money;
  round_off: Money;
  grand_total: Money;
  notes: string;
  created_by: string;
  created_at: ISODateTime;
  lines: DocLine[];
  activity: AuditEvent[];
  // kind-specific
  stage?: OrderStage;
  owed?: Money;
  valid_until?: ISODate | null;
  source?: string;
  customer_ref?: string;
  delivery_date?: ISODate | null;
  quote_id?: UUID | null;
  deliveries?: RelatedDoc[];
  invoices?: RelatedDoc[];
  due_date?: ISODate;
  outstanding?: Money;
  sales_order_id?: UUID | null;
  last_reminder_on?: ISODate | null;
  charges?: DocCharge[];
  doc_kind?: "invoice" | "debit_note";
  reason?: string;
  against_invoice?: { id: UUID; number: string } | null;
  note_deadline?: ISODate;
  /** The live e-way bill of an invoice, if one was generated. */
  eway_bill?: EWayRef | null;
  /** The invoice value is above the e-way bill limit. */
  eway_required?: boolean;
  // credit notes
  restock?: boolean;
  unapplied?: Money;
  invoice?: { id: UUID; number: string } | null;
  allocations?: { invoice_id: UUID; invoice_number: string; date: ISODate | null; amount: Money }[];
}

export type JourneyStepKey = "received" | "confirmed" | "sent" | "invoiced" | "einvoice" | "paid";
export type JourneyAction = "approve" | "confirm" | "deliver" | "invoice" | "post_invoice" | "einvoice" | "fix_einvoice" | "approve_payment" | "collect";

export interface JourneyStep {
  key: JourneyStepKey;
  label: string;
  state: "done" | "now" | "todo" | "skipped";
  detail: string;
  on?: ISODate | null;
}

export interface JourneyNext {
  step: JourneyStepKey;
  action: JourneyAction;
  title: string;
  why: string;
  inbox_item_id?: UUID;
  invoice_id?: UUID;
  number?: string;
  report_by?: ISODate | null;
  sandbox?: boolean;
  due_date?: ISODate;
  overdue?: boolean;
  short?: { item: string; sku: string; need: Decimal; have: Decimal; warehouse: string }[];
}

/** Where one order stands between the customer's request and the money. */
export interface Journey {
  order: { id: UUID; number: string; status: string } | null;
  customer: { id: UUID; name: string };
  cancelled: boolean;
  steps: JourneyStep[];
  next: JourneyNext | null;
  finished: boolean;
  invoices: { id: UUID; number: string; status: string; date: ISODate; grand_total: Money; outstanding: Money }[];
  money: {
    goods_cost: Money;
    sales: Money;
    gst: Money;
    billed: Money;
    received: Money;
    owed: Money;
    profit: Money;
    cost_before_sale: boolean;
  };
}

export interface Payment {
  id: UUID;
  number: string;
  date: ISODate;
  customer_id: UUID;
  customer_name: string;
  amount: Money;
  unallocated: Money;
  mode: string;
  reference: string;
}

export interface Delivery {
  id: UUID;
  number: string;
  date: ISODate;
  status: string;
  sales_order_id: UUID;
  sales_order_number: string;
  customer_name: string;
  lines: number;
}

export interface OutboxMessage {
  id: UUID;
  to: string;
  subject: string;
  body: string;
  status: string;
  doc_type: string | null;
  doc_id: UUID | null;
  created_by: string;
  created_at: ISODateTime;
}

/* ------------------------------------------------------------------ inbox */

export type InboxStatus = "open" | "approved" | "rejected" | "dismissed" | "all";

export interface Approval {
  user_id: UUID;
  label: string;
  roles: string[];
  note: string | null;
  at: string;
}

export interface EmailEvidence {
  from: string;
  subject: string;
  excerpt: string;
}

export interface LineMatch {
  sku: string;
  via: string;
  name: string;
  score: number;
}

export interface EvidenceLine {
  qty: string;
  phrase: string;
  match: LineMatch | null;
}

export interface CustomerMatch {
  via: string;
  name: string;
  score: number;
}

export interface InjectionFinding {
  kind: string;
  risk: string;
  detail: string;
}

export interface EvidenceInvoice {
  number: string;
  due_date: ISODate;
  outstanding: Money;
  days_overdue: number;
}

/** Evidence is free-form; these are the shapes the agents use today. */
export interface Evidence {
  why_waiting?: string;
  email?: EmailEvidence;
  lines?: EvidenceLine[];
  phrases?: string[];
  customer?: CustomerMatch | null;
  customer_phrase?: string | null;
  findings?: InjectionFinding[];
  invoices?: EvidenceInvoice[];
  [key: string]: unknown;
}

export interface InboxItem {
  id: UUID;
  kind: "approval" | "flag" | string;
  status: Exclude<InboxStatus, "all">;
  source_type: "agent" | "rule" | string;
  source: string;
  title: string;
  summary: string;
  command: string | null;
  payload: Record<string, unknown>;
  evidence: Evidence;
  confidence: Decimal | null;
  autonomy: Level | null;
  amount: Money | null;
  required_roles: string[];
  required_count: number;
  approvals: Approval[];
  doc_type: string | null;
  doc_id: UUID | null;
  run_id: UUID | null;
  requested_by: string;
  created_at: ISODateTime;
  decided_by: string | null;
  decided_at: ISODateTime | null;
  decision_note: string | null;
  result: Record<string, unknown> | null;
  can_decide: boolean;
}

export interface InboxItemDetail extends InboxItem {
  schema?: JsonSchema;
}

export interface DecisionResult {
  status: "approved" | "rejected" | "dismissed" | "awaiting_more_approvals" | string;
  item_id: UUID;
  approvals?: number;
  required?: number;
  /** For approvals: what running the command did (it can itself need another approval). */
  outcome?: CommandOutcome;
}

/* ------------------------------------------------------------------ JSON schema (subset) */

export interface JsonSchema {
  type?: "string" | "number" | "integer" | "boolean" | "array" | "object" | "null";
  title?: string;
  description?: string;
  format?: string;
  enum?: (string | number)[];
  default?: unknown;
  minLength?: number;
  maxLength?: number;
  minimum?: number;
  maximum?: number;
  exclusiveMinimum?: number;
  pattern?: string;
  properties?: Record<string, JsonSchema>;
  required?: string[];
  items?: JsonSchema;
  minItems?: number;
  maxItems?: number;
  anyOf?: JsonSchema[];
  $ref?: string;
  $defs?: Record<string, JsonSchema>;
  additionalProperties?: boolean | JsonSchema;
}

/* ------------------------------------------------------------------ commands */

export interface CommandSpec {
  name: string;
  description: string;
  stage: "draft" | "commit" | string;
  effect: "write" | "destructive" | "external" | string;
  doc_type: string | null;
  input_schema: JsonSchema;
}

export interface CommandOutcome<R = Record<string, unknown>> {
  status: "done" | "pending_approval";
  command: string;
  result: R;
  inbox_item_id: UUID | null;
  rules: string[];
}

export interface DocRef {
  id: UUID;
  number?: string;
  status?: string;
  [key: string]: unknown;
}

/* ------------------------------------------------------------------ agents */

export interface EvalResult {
  score: number;
  cases: number;
  passed: number;
  suite: string;
  run_at: ISODateTime;
}

export interface AgentStats {
  decisions: Record<string, number>;
  outcomes: Record<string, number>;
  real_cases: number;
  reviewed: number;
  override_rate: number;
  eval: EvalResult | null;
}

export interface ActionConfig {
  autonomy: Level;
  max_amount: Money | null;
  min_confidence: number;
  daily_cap: number | null;
}

export interface PromotionCheck {
  agent: string;
  command: string;
  current: Level;
  target: Level;
  allowed: boolean;
  reasons: string[];
  stats: AgentStats;
}

export interface AgentSummary {
  name: string;
  description: string;
  enabled: boolean;
  actions: Record<string, ActionConfig>;
  stats: AgentStats;
}

export interface AgentAction extends ActionConfig {
  stats: AgentStats;
  next: PromotionCheck | null;
}

export interface PromotionBar {
  min_eval_score: number;
  min_real_cases: number;
  max_override_rate: number;
}

export interface AgentDetail {
  name: string;
  description: string;
  enabled: boolean;
  permissions: string[];
  settings: Record<string, unknown>;
  actions: Record<string, AgentAction>;
  stats: AgentStats;
  promotion: Partial<Record<Level, PromotionBar>>;
}

export interface RunSummary {
  plan: string | null;
  stop: string | null;
  answer: string | null;
  decisions: Record<string, number>;
  injection_risk: string;
}

export interface AgentRun {
  id: UUID;
  agent: string;
  trigger_type: string;
  trigger_ref: string | null;
  status: string;
  started_at: ISODateTime;
  finished_at: ISODateTime | null;
  planner: string;
  pii_masked: number;
  llm_calls: number;
  tokens: number;
  summary: RunSummary | null;
  error: string | null;
}

export interface RunStep {
  seq: number;
  name: string;
  data: Record<string, unknown>;
  latency_ms: number;
}

export interface RunAction {
  command: string;
  payload: Record<string, unknown>;
  decision: string;
  autonomy: Level | string;
  confidence: Decimal;
  reason: string;
  inbox_item_id: UUID | null;
  outcome: string | null;
}

export interface AgentRunDetail extends AgentRun {
  masked_input: string;
  steps: RunStep[];
  actions: RunAction[];
}

export interface RunRequest {
  type: "email" | "schedule" | "manual" | "question";
  text?: string | null;
  sender?: string | null;
  subject?: string | null;
}

export interface AskAnswer {
  text: string;
  intent: string;
  data: unknown;
}

export interface RunResponse {
  run_id: UUID;
  agent: string;
  status: string;
  decisions: Record<string, unknown>[];
  answer: AskAnswer | null;
  summary: string | null;
}

/* ------------------------------------------------------------------ audit / config */

export interface AuditVerify {
  ok: boolean;
  events: number;
  head: string;
  [key: string]: unknown;
}

export interface ApprovalRule {
  id: string;
  command: string;
  when: string;
  require_roles: string[];
  count: number;
  message: string;
  /** Guards payments or access: loosening it waits for a finance head. */
  protected?: boolean;
  /** Guards the other rules, so nobody can change or remove it. */
  locked?: boolean;
}

export interface RoleConfig {
  description: string;
  permissions: string[];
}

export interface CompanyConfig {
  pack: { name: string; version: string; description: string; industry: string };
  company: {
    legal_name: string;
    gstin: string;
    state_code: string;
    address: string;
    currency: string;
    fiscal_year_start_month: number;
    email: string;
  };
  gst: { rates: string[]; round_grand_total: boolean; default_rate: string };
  roles: Record<string, RoleConfig>;
  approvals: ApprovalRule[];
  agents: Record<string, unknown>;
  /** Custom fields per document, as JSON schema objects. */
  fields?: Partial<Record<CustomFieldDoc, CustomFieldsSchema>>;
  [key: string]: unknown;
}

/* ------------------------------------------------------------------ finance and GL */

export type AccountType = "asset" | "liability" | "equity" | "income" | "expense";
export const ACCOUNT_TYPES: AccountType[] = ["asset", "liability", "equity", "income", "expense"];

/** Where a journal entry came from. Other values may appear; treat them as system postings. */
export type JournalSource = "invoice" | "payment" | "manual" | "gst_settlement";

export interface GlAccount {
  code: string;
  name: string;
  type: AccountType;
  parent: string | null;
  is_active: boolean;
  /** Natural sign: assets and expenses positive when in debit, the rest positive when in credit. */
  balance: Money;
  system_role: string | null;
  /** Kept by a subledger (receivables). Documents post to it, people do not. */
  control: boolean;
}

export interface LedgerLine {
  entry_id: UUID;
  number: string;
  date: ISODate;
  memo: string;
  source_type: string | null;
  source_id: string | null;
  debit: Money;
  credit: Money;
  balance: Money;
}

export interface AccountLedger {
  account: { code: string; name: string; type: AccountType; is_active: boolean };
  start: ISODate;
  end: ISODate;
  opening: Money;
  debits: Money;
  credits: Money;
  closing: Money;
  lines: LedgerLine[];
  truncated: boolean;
}

export interface JournalSummary {
  id: UUID;
  number: string;
  date: ISODate;
  memo: string;
  source_type: string | null;
  source_id: string | null;
  total: Money;
  created_by: string;
  is_reversal: boolean;
  /** Number of the entry that reverses this one. */
  reversed_by: string | null;
  /** An accrual: reversed automatically on this date. */
  auto_reverse_on?: ISODate | null;
}

export interface JournalLineDetail {
  line_no: number;
  account: string;
  name: string;
  debit: Money;
  credit: Money;
  party_type: string | null;
  party_id: UUID | null;
  note?: string;
  cost_centre?: string | null;
}

export interface JournalDetail extends JournalSummary {
  /** Number of the entry this one reverses. */
  reverses: string | null;
  lines: JournalLineDetail[];
  activity: AuditEvent[];
}

export interface PeriodLockEntry {
  locked_through: ISODate;
  reason: string;
  set_by: string;
  at: ISODateTime;
}

export interface ReceivablesCheck {
  account: string;
  ledger: Money;
  subledger: Money;
  difference: Money;
}

export interface OutputGstCheck {
  accounts: string[];
  ledger: Money;
  expected: Money;
  difference: Money;
}

export interface CloseStatus {
  locked_through: ISODate | null;
  history: PeriodLockEntry[];
  /** payables is there only while purchasing is on. */
  checks: {
    receivables: ReceivablesCheck;
    output_gst: OutputGstCheck;
    payables?: ReceivablesCheck;
    inventory?: ValuationCheck;
    wip?: WipCheck;
    payroll?: PayrollCheck;
  };
  month_end?: MonthEndStatus;
}

export interface MonthEndStatus {
  recurring: { due: number; names: string[]; reversals_due: number };
  depreciation?: {
    last_run: ISODate | null;
    next_period: ISODate;
    can_run: boolean;
    drafts: number;
    clearing: { account: string | null; balance: Money };
    difference: Money;
  };
}

/* ------------------------------------------------------------------ fixed assets */

export type AssetStatus = "draft" | "active" | "disposed";

export interface AssetRow {
  id: UUID;
  number: string;
  name: string;
  class_code: string;
  class_label: string;
  status: AssetStatus;
  location: string;
  custodian: string;
  cost: Money;
  accumulated: Money;
  book_value: Money;
  residual: Money;
  method: "slm" | "wdv";
  put_to_use: ISODate;
  capitalised_on: ISODate | null;
  depreciated_to: ISODate | null;
  disposed_on: ISODate | null;
  cost_centre: string | null;
}

export interface AssetClassSummary {
  class_code: string;
  label: string;
  method: "slm" | "wdv";
  life_years: number;
  wdv_rate: Money;
  asset_account: string;
  depreciation_account: string;
  assets: number;
  cost: Money;
  accumulated: Money;
  book_value: Money;
  ledger_cost: Money;
  ledger_accumulated: Money;
  difference: Money;
}

export interface DepreciationRunRow {
  id: UUID;
  number: string;
  period_end: ISODate;
  total: Money;
  assets: number;
  journal: string | null;
  entry_id: UUID | null;
  created_by: string;
}

export interface AssetRegister {
  rows: AssetRow[];
  classes: AssetClassSummary[];
  clearing: { account: string | null; balance: Money };
  last_run: ISODate | null;
  next_run: ISODate;
  drafts: number;
  capitalise_above: Money;
  runs: DepreciationRunRow[];
}

export interface AssetDetail extends AssetRow {
  serial_no: string;
  supplier: string;
  bill_id: UUID | null;
  life_months: number;
  wdv_rate: Money;
  credit_account: string | null;
  notes: string;
  created_by: string;
  created_at: ISODateTime;
  disposal: { number: string; date: ISODate; kind: "sale" | "scrap" | "lost"; proceeds: Money; gain: Money; reason: string } | null;
  history: { run: string | null; source: "run" | "disposal"; from_date: ISODate; to_date: ISODate; opening: Money; amount: Money; closing: Money }[];
  journals: JournalDetail[];
  forecast: { month: ISODate; amount: Money; book_value: Money }[];
  activity: AuditEvent[];
}

export interface DepreciationPreview {
  period_end: ISODate;
  problem: string | null;
  total: Money;
  lines: {
    asset_id: UUID;
    number: string;
    name: string;
    class_label: string;
    method: "slm" | "wdv";
    from_date: ISODate;
    to_date: ISODate;
    opening: Money;
    amount: Money;
    closing: Money;
  }[];
}

/* ------------------------------------------------------------------ recurring journals */

export interface RecurringJournalRow {
  id: UUID;
  name: string;
  memo: string;
  frequency: "monthly" | "quarterly" | "yearly";
  day: number;
  start_date: ISODate;
  end_date: ISODate | null;
  next_date: ISODate | null;
  auto_reverse: boolean;
  status: "active" | "paused" | "ended";
  total: Money;
  posted_count: number;
  last_posted_on: ISODate | null;
  due: boolean;
  lines: { account: string; name: string; debit: string; credit: string; note?: string }[];
  created_by: string;
}

export interface RecurringList {
  rows: RecurringJournalRow[];
  due: number;
  due_reversals: { id: UUID; number: string; on: ISODate }[];
}

export interface StatementRow {
  code: string | null;
  name: string;
  parent: string | null;
  amount: Money;
}

export interface ProfitAndLoss {
  start: ISODate;
  end: ISODate;
  income: StatementRow[];
  expenses: StatementRow[];
  total_income: Money;
  total_expenses: Money;
  net_profit: Money;
  previous: { start: ISODate; end: ISODate; total_income: Money; total_expenses: Money; net_profit: Money };
}

export interface BalanceSheet {
  as_of: ISODate;
  assets: StatementRow[];
  liabilities: StatementRow[];
  equity: StatementRow[];
  total_assets: Money;
  total_liabilities: Money;
  total_equity: Money;
  balanced: boolean;
}

export type GstHead = "igst" | "cgst" | "sgst";
export const GST_HEADS: GstHead[] = ["igst", "cgst", "sgst"];

export interface GstSupply {
  rate: Decimal;
  supply: "intra_state" | "inter_state";
  invoices: number;
  taxable: Money;
  cgst: Money;
  sgst: Money;
  igst: Money;
}

export interface GstPosition {
  liability: Partial<Record<GstHead, Money>>;
  credit: Partial<Record<GstHead, Money>>;
  used: { credit: GstHead; against: GstHead; amount: Money }[];
  cash: Partial<Record<GstHead, Money>>;
  carry_forward: Partial<Record<GstHead, Money>>;
}

export interface GstSummary {
  start: ISODate;
  end: ISODate;
  supplies: GstSupply[];
  output_tax: Partial<Record<GstHead, Money>>;
  input_credit: Partial<Record<GstHead, Money>>;
  position_at_end: GstPosition;
  /** Reverse-charge tax, which can only be paid in cash. */
  reverse_charge?: Money;
  to_pay_from_bank: Money;
  paid: { number: string; date: ISODate } | null;
}

export interface PostedJournal {
  id: UUID;
  number: string;
  date: ISODate;
  total: Money;
}

export interface ReversedJournal {
  id: UUID;
  number: string;
  reverses: string;
}

export interface PeriodLockResult {
  locked_through: ISODate;
  previous: ISODate | null;
}

export interface GstSettlement {
  id: UUID;
  number: string;
  paid_from_bank: Money;
  credit_used: Partial<Record<GstHead, Money>>;
  set_off: GstPosition;
}

export interface CreatedAccount {
  id: UUID;
  code: string;
  name: string;
  type: AccountType;
}

/* ------------------------------------------------------------------ inventory */

export type StockStatus = "ok" | "low" | "out";
export type Valuation = "moving_average" | "fifo";

export interface Warehouse {
  id: UUID;
  code: string;
  name: string;
  address: string;
  is_active: boolean;
  is_default: boolean;
  /** Items with stock in this warehouse. */
  items: number;
  value: Money;
}

export interface WarehouseQty {
  code: string;
  qty: Decimal;
  value: Money;
  quality_qty?: Decimal;
  blocked_qty?: Decimal;
}

export interface StockRow {
  item_id: UUID;
  sku: string;
  name: string;
  uom: string;
  qty: Decimal;
  value: Money;
  avg_cost: Money | null;
  sale_rate: Money;
  reorder_level: Decimal | null;
  reorder_qty: Decimal | null;
  has_batch: boolean;
  status: StockStatus;
  daily_usage: Decimal;
  days_of_cover: number | null;
  warehouses: WarehouseQty[];
  /** Free to use: on hand less what is in quality inspection or blocked. */
  free_qty: Decimal;
  quality_qty: Decimal;
  blocked_qty: Decimal;
  inspect_on_receipt: boolean;
}

export interface StockSummary {
  as_of: ISODate;
  warehouse: string | null;
  valuation: Valuation;
  total_value: Money;
  counts: Record<StockStatus, number>;
  items: StockRow[];
  held?: { quality: Decimal; blocked: Decimal; items: number };
}

export interface ValuationCheck {
  account: string | null;
  ledger: Money;
  stock: Money;
  difference: Money;
}

export interface StockSource {
  type: "stock_entry" | "delivery" | "invoice" | string;
  kind?: string;
  number?: string;
  id: string;
}

export interface StockLedgerLine {
  id: UUID;
  date: ISODate;
  warehouse: string;
  batch: string | null;
  /** Signed: positive in, negative out. */
  qty: Decimal;
  rate: Money;
  value: Money;
  balance_qty: Decimal;
  balance_value: Money;
  source: StockSource;
  reversal: boolean;
  stock_type?: StockType;
}

export interface StockBinRow {
  warehouse: string;
  qty: Decimal;
  value: Money;
  avg_cost: Money | null;
  quality_qty?: Decimal;
  blocked_qty?: Decimal;
}

export type BatchState = "ok" | "expiring" | "expired";

export interface BatchRow {
  batch_id: UUID;
  batch: string;
  item_id: UUID;
  sku: string;
  name: string;
  uom: string;
  warehouse: string | null;
  qty: Decimal;
  mfg_date: ISODate | null;
  expiry_date: ISODate | null;
  days_left: number | null;
  state: BatchState;
}

export interface BatchList {
  as_of: ISODate;
  batches: BatchRow[];
}

export interface StockItem {
  id: UUID;
  sku: string;
  name: string;
  uom: string;
  is_stock_item: boolean;
  has_batch: boolean;
  shelf_life_days: number | null;
  reorder_level: Decimal | null;
  reorder_qty: Decimal | null;
  lead_time_days: number | null;
  sale_rate: Money;
  inspect_on_receipt?: boolean;
}

export interface ItemLedger {
  item: StockItem;
  warehouse: string | null;
  opening: { qty: Decimal; value: Money };
  lines: StockLedgerLine[];
  closing: { qty: Decimal; value: Money };
  bins: StockBinRow[];
  batches: BatchRow[];
  inspections?: InspectionLotRow[];
}

export type StockEntryKind = "receipt" | "transfer" | "adjustment";
export type StockEntryStatus = "draft" | "submitted" | "cancelled";

export interface StockEntrySummary {
  id: UUID;
  number: string;
  kind: StockEntryKind;
  purpose: "purchase" | "opening" | null;
  date: ISODate;
  status: StockEntryStatus;
  from_warehouse: string | null;
  to_warehouse: string | null;
  supplier: string;
  reference: string;
  reason: string;
  reason_code?: ReasonCode | null;
  reason_label?: string | null;
  /** Number of lines. */
  lines: number;
  value: Money;
  created_by: string;
}

export interface StockEntryLine {
  line_no: number;
  item_id: UUID;
  sku: string;
  name: string;
  uom: string;
  qty: Decimal | null;
  counted_qty: Decimal | null;
  rate: Money | null;
  batch_no: string | null;
  mfg_date: ISODate | null;
  expiry_date: ISODate | null;
  /** Filled when the entry is submitted. */
  value: Money;
}

export interface StockEntryDetail extends Omit<StockEntrySummary, "lines"> {
  created_at: ISODateTime;
  lines: StockEntryLine[];
  journals: { id: UUID; number: string; date: ISODate; reverses: UUID | null }[];
  activity: AuditEvent[];
  inspections?: { id: UUID; number: string; status: InspectionStatus; item_id: UUID }[];
  count?: { id: UUID; number: string } | null;
}

export type StockType = "unrestricted" | "quality" | "blocked";
export type ReasonCode = "count" | "damaged" | "expired" | "lost" | "found" | "other";
export type InspectionStatus = "open" | "decided" | "cancelled";

export interface InspectionLotRow {
  id: UUID;
  number: string;
  date: ISODate;
  status: InspectionStatus;
  item_id: UUID;
  sku: string;
  name: string;
  uom: string;
  warehouse: string;
  batch: string | null;
  supplier: string;
  reference: string;
  receipt_id: UUID | null;
  qty: Decimal;
  rate: Money;
  value: Money;
  accepted_qty: Decimal;
  rejected_qty: Decimal;
  scrapped_qty: Decimal;
  returned_qty: Decimal;
  /** Rejected stock still blocked: not yet returned or scrapped. */
  rejected_left: Decimal;
  defect: string;
  age_days: number | null;
  decided_by: string | null;
  decided_at: ISODateTime | null;
}

export interface InspectionList {
  summary: { open: number; open_value: Money; decided: number; with_rejected_stock: number };
  lots: InspectionLotRow[];
}

export interface InspectionCheckResult {
  name: string;
  result: "pass" | "fail";
  note: string;
}

export interface InspectionLotDetail extends InspectionLotRow {
  checks: InspectionCheckResult[];
  notes: string;
  inspect_on_receipt: boolean;
  stock_entry: { id: UUID; number: string } | null;
  receipt: { id: UUID; number: string; date: ISODate; order_id: UUID; order: string | null; supplier_id: UUID; supplier: string } | null;
  returns: { id: UUID; number: string; date: ISODate; qty: Decimal; value: Money }[];
  scraps: { qty: Decimal; value: Money; reason: string; date: ISODate; journal_entry_id?: string; by?: string }[];
  journals: { id: UUID; number: string; date: ISODate; memo: string }[];
  activity: AuditEvent[];
}

export type StockCountStatus = "open" | "counted" | "posted" | "cancelled";

export interface StockCountRow {
  id: UUID;
  number: string;
  date: ISODate;
  warehouse: string;
  status: StockCountStatus;
  lines: number;
  counted: number;
  differences: number;
  gain_value: Money | null;
  loss_value: Money | null;
  created_by: string;
  notes: string;
}

export interface StockCountLine {
  id: UUID;
  line_no: number;
  item_id: UUID;
  sku: string;
  name: string;
  uom: string;
  batch: string | null;
  book_qty: Decimal;
  current_qty: Decimal;
  moved_since: boolean;
  counted_qty: Decimal | null;
  difference: Decimal | null;
  rate: Money | null;
  value: Money | null;
  notes: string;
}

export interface StockCountDetail {
  id: UUID;
  number: string;
  date: ISODate;
  warehouse: string;
  status: StockCountStatus;
  notes: string;
  created_by: string;
  created_at: ISODateTime;
  counted_by: string | null;
  posted_by: string | null;
  lines: StockCountLine[];
  totals: { lines: number; counted: number; differences: number; gain_value: Money; loss_value: Money; net_value: Money };
  stock_entry: { id: UUID; number: string } | null;
  journals: { id: UUID; number: string; date: ISODate; memo: string }[];
  activity: AuditEvent[];
}

export interface StockStatementRow {
  item_id: UUID;
  sku: string;
  name: string;
  uom: string;
  opening_qty: Decimal;
  opening_value: Money;
  in_qty: Decimal;
  in_value: Money;
  out_qty: Decimal;
  out_value: Money;
  closing_qty: Decimal;
  closing_value: Money;
}

export interface StockStatement {
  start: ISODate;
  end: ISODate;
  warehouse: string | null;
  items: StockStatementRow[];
  totals: { opening_value: Money; in_value: Money; out_value: Money; closing_value: Money };
}

export interface StockAgeingRow {
  item_id: UUID;
  sku: string;
  name: string;
  uom: string;
  qty: Decimal;
  value: Money;
  oldest_days: number;
  buckets: Record<string, { qty: Decimal; value: Money }>;
}

export interface StockAgeing {
  as_of: ISODate;
  warehouse: string | null;
  valuation: Valuation;
  buckets: string[];
  items: StockAgeingRow[];
  totals: Record<string, Money>;
  total_value: Money;
}

export interface StockEntryRef {
  id: UUID;
  number: string;
  kind?: StockEntryKind;
  status: StockEntryStatus;
  value?: Money;
}

/* ------------------------------------------------------------------ GST: e-invoices, returns, purchases, 2B, TDS */

export type EInvoiceStatus = "not_prepared" | "ready" | "invalid" | "generated" | "cancelled";
export const EINVOICE_STATUSES: EInvoiceStatus[] = ["not_prepared", "invalid", "ready", "generated", "cancelled"];

export type EInvoiceKind = "invoice" | "debit_note" | "credit_note";

export interface EInvoiceRow {
  /** The id of the invoice, debit note or credit note. */
  invoice_id: UUID;
  kind?: EInvoiceKind;
  number: string;
  date: ISODate;
  customer: string;
  customer_gstin: string | null;
  grand_total: Money;
  invoice_status: string;
  status: EInvoiceStatus;
  errors: string[];
  irn: string | null;
  ack_no: string | null;
  ack_at: ISODateTime | null;
  /** Until when the IRP still takes a cancellation; null once it is too late. */
  cancel_until?: ISODateTime | null;
  /** Last day the IRP takes the invoice; only while it is not reported. */
  report_by: ISODate | null;
  days_left: number | null;
}

export interface EInvoiceList {
  enabled: boolean;
  mode: "sandbox" | "live" | string;
  report_within_days: number | null;
  /** Counts over the whole window, whatever the status filter. */
  counts: Partial<Record<EInvoiceStatus, number>>;
  invoices: EInvoiceRow[];
}

export interface EInvoiceDetail {
  invoice_id: UUID;
  kind?: EInvoiceKind;
  /** For a credit note, the invoice it corrects. */
  against?: { id: UUID; number: string; date: ISODate } | null;
  number: string;
  date: ISODate;
  customer: string | null;
  grand_total: Money;
  status: EInvoiceStatus;
  mode: string;
  errors: string[];
  payload: Record<string, unknown> | null;
  irn: string | null;
  ack_no: string | null;
  ack_at: ISODateTime | null;
  qr_data: string | null;
  cancelled_at: ISODateTime | null;
  cancel_reason: string | null;
  /** The IRN can be cancelled until this moment. */
  cancel_until: ISODateTime | null;
  report_by: ISODate | null;
}

export type IrnCancelReason = "duplicate" | "data_entry_mistake" | "order_cancelled" | "other";

export type Gstr1Section = "b2b" | "b2cl" | "b2cs";
export const GSTR1_SECTIONS: Gstr1Section[] = ["b2b", "b2cl", "b2cs"];

export interface Gstr1SectionTotal {
  count: number;
  taxable: Money;
  igst: Money;
  cgst: Money;
  sgst: Money;
}

export interface Gstr1Documents {
  num: number;
  from: string;
  to: string;
  totnum: number;
  cancel: number;
  net_issue: number;
}

export interface Gstr1Summary {
  period: string;
  due_on: ISODate;
  filed: { on: ISODate; arn: string } | null;
  sections: Record<Gstr1Section, Gstr1SectionTotal>;
  hsn_rows: number;
  documents: Gstr1Documents | null;
  check: { return_tax: Money; ledger_tax: Money; difference: Money };
  /** Numbers of B2B invoices with no IRN while e-invoicing is on. */
  einvoice_missing: string[];
}

export type Gstr2bStatus = "matched" | "probable" | "mismatch" | "missing_in_books" | "itc_not_available" | "accepted" | "ignored";

export interface InwardInvoice {
  id: UUID;
  supplier_gstin: string;
  supplier_name: string;
  number: string;
  date: ISODate;
  taxable: Money;
  igst: Money;
  cgst: Money;
  sgst: Money;
  cess: Money;
  total: Money;
  itc: Money;
  itc_eligible: boolean;
  reverse_charge: boolean;
  reference: string;
  gstr2b_period: string | null;
  gstr2b_status: Gstr2bStatus | null;
}

export interface InwardList {
  period: string | null;
  invoices: InwardInvoice[];
  /** Credit on eligible invoices that are not under reverse charge. */
  itc: Money;
}

export interface Gstr2bSummary {
  lines: number;
  counts: Partial<Record<Gstr2bStatus, number>>;
  itc_available: Money;
}

export interface Gstr2bPeriod extends Gstr2bSummary {
  id: UUID;
  period: string;
  generated_on: ISODate | null;
  imported_at: ISODateTime;
  file_name: string;
}

/** One field that differs: what the portal says against what the books say. */
export interface Gstr2bDiff {
  gstr2b: string;
  books: string;
  difference?: string;
}

export interface Gstr2bLine {
  id: UUID;
  supplier_gstin: string;
  supplier_name: string;
  number: string;
  date: ISODate;
  taxable: Money;
  itc: Money;
  total: Money;
  reverse_charge: boolean;
  itc_available: boolean;
  itc_reason: string;
  status: Gstr2bStatus;
  diff: Record<string, Gstr2bDiff>;
  note: string;
  resolved_by: string | null;
  /** The register invoice it is matched to, or the one suggested for a probable match. */
  books: { id: UUID; number: string; date: ISODate; total: Money } | null;
}

export interface Gstr2bView {
  period: string;
  imported: boolean;
  import_id?: UUID;
  generated_on?: ISODate | null;
  imported_at?: ISODateTime;
  summary?: Gstr2bSummary;
  itc: { books: Money; gstr2b: Money; matched: Money; at_risk: Money } | null;
  lines: Gstr2bLine[];
  /** Register invoices no 2B line matched: credit at risk. */
  missing_in_2b: InwardInvoice[];
}

export type GstReturnKind = "gstr1" | "gstr3b";

export interface GstReturnRow {
  kind: GstReturnKind;
  period: string;
  due_on: ISODate;
  filed_on: ISODate | null;
  arn: string | null;
  status: "filed" | "due" | "overdue";
  days_late: number;
}

export interface TdsReceipt {
  payment_id: UUID;
  number: string;
  date: ISODate;
  quarter: string;
  customer: string;
  section: string | null;
  received: Money;
  tds: Money;
}

export interface TdsReport {
  fy: string;
  total: Money;
  by_quarter: Record<string, Money>;
  by_customer: { customer: string; pan: string | null; tds: Money; receipts: number }[];
  receipts: TdsReceipt[];
  ledger: { account: string | null; debits_in_year: Money | null };
}

export interface GstOverview {
  einvoice: { enabled: boolean; mode: string; counts: Partial<Record<EInvoiceStatus, number>> };
  /** Returns of the last two months that are not filed yet. */
  returns: GstReturnRow[];
  last_period: string;
  gstr2b: { latest_period: string | null; counts: Partial<Record<Gstr2bStatus, number>>; at_risk_count: number; at_risk_itc: Money };
  tds: { fy_total: Money };
}

/* ------------------------------------------------------------------ configuration: setup */

export interface PackInfo {
  name: string;
  version: string;
  description: string;
  industry: string;
}

/** One setting the planner read from the description. `value` and `current` can be any JSON value. */
export interface SetupChoice {
  key: string;
  label: string;
  value: unknown;
  reason: string;
  evidence: string | null;
  confidence: number;
  current: unknown;
  changes: boolean;
}

export interface SetupPlan {
  pack: string;
  overrides: Record<string, unknown>;
  choices: SetupChoice[];
  /** What the planner could not decide from the description. */
  questions: string[];
  confidence: number;
  /** The books already have entries, so the pack can no longer change. */
  pack_locked: boolean;
  packs: PackInfo[];
}

export interface AppliedSetup {
  id: UUID;
  status: "applied";
  pack: string;
  pack_before: string;
  accounts_added: number;
  warehouses_added: number;
}

export interface ApprovalRuleIn {
  id: string;
  command: string;
  when: string;
  require_roles: string[];
  count?: number;
  message?: string;
}

export interface ApprovalRuleChange {
  id: string;
  status: "added" | "changed" | "removed";
  rules?: number;
}

export type CustomFieldDoc = "customer" | "item";
export const CUSTOM_FIELD_DOCS: CustomFieldDoc[] = ["customer", "item"];
export type CustomFieldType = "text" | "number" | "yes_no" | "choice" | "date";
export const CUSTOM_FIELD_TYPES: CustomFieldType[] = ["text", "number", "yes_no", "choice", "date"];

export interface CustomFieldsSchema {
  type?: string;
  additionalProperties?: boolean;
  properties?: Record<string, JsonSchema>;
  [key: string]: unknown;
}

export interface CustomFieldChange {
  id: string;
  status: "added" | "changed" | "removed";
  schema?: JsonSchema;
}

/* ------------------------------------------------------------------ configuration: trust */

export interface EvalPoint {
  run_at: ISODateTime;
  score: number;
  cases: number;
  passed: number;
  suite: string;
}

export interface TrustWindow {
  days: number;
  runs: number;
  shadow_runs: number;
  actions: number;
  by_decision: Record<string, number>;
  flags: number;
  reviewed: number;
  approved: number;
  edited: number;
  rejected: number;
  approval_rate: number | null;
  llm_calls: number;
  tokens: number;
  cost_inr: number;
}

export interface TrustAgent {
  name: string;
  description: string;
  enabled: boolean;
  actions: Record<string, ActionConfig>;
  highest_autonomy: Level;
  week: TrustWindow;
  all_time: { real_cases: number; reviewed: number; approval_rate: number | null; override_rate: number };
  eval: EvalResult | null;
  /** Oldest first. */
  eval_trend: EvalPoint[];
}

export interface TrustOverview {
  agents: TrustAgent[];
  totals: { actions: number; executed: number; waited: number; blocked: number; flags: number; tokens: number; cost_inr: number };
  kill_switch: boolean;
  inr_per_million_tokens: number;
}

export interface TrustDecision {
  id: UUID;
  at: ISODateTime;
  run_id: UUID;
  command: string;
  decision: string;
  autonomy: Level | string;
  confidence: Decimal | number;
  reason: string;
  outcome: string | null;
  payload: Record<string, unknown>;
  inbox: {
    id: UUID;
    title: string;
    summary: string;
    status: string;
    evidence: Evidence;
    decided_by: string | null;
    decision_note: string | null;
  } | null;
}

export interface TrustFlag {
  id: UUID;
  title: string;
  summary: string;
  status: string;
  at: ISODateTime;
  confidence: Decimal | number | null;
  evidence: Evidence;
}

export interface TrustDetail extends TrustAgent {
  month: TrustWindow;
  decisions: TrustDecision[];
  flags: TrustFlag[];
}

/* ------------------------------------------------------------------ agent studio */

export interface SetLimitsIn {
  agent: string;
  action: string;
  /** null removes the limit. */
  max_amount?: string | null;
  min_confidence?: number;
  /** null removes the cap. */
  daily_cap?: number | null;
  reason: string;
}

export interface LimitsChange {
  id: string;
  status: "changed";
  before: ActionConfig;
  after: ActionConfig;
}

export interface ShadowRequest extends RunRequest {
  levels: Record<string, Level>;
}

export type ShadowVerdict = "would_run" | "would_wait" | "blocked" | "skipped" | "would_flag";

export interface ShadowDecision {
  command: string;
  decision: ShadowVerdict | string;
  reason: string;
  autonomy: Level | string;
  confidence: number;
  inbox_item_id: UUID | null;
  result: Record<string, unknown> | null;
}

export interface ShadowResult {
  run_id: UUID;
  agent: string;
  /** "shadow", or "skipped" when the run stopped before planning. */
  status: string;
  decisions: ShadowDecision[];
  answer: unknown;
  summary: string | null;
}

export interface EvalCase {
  id: string;
  today: ISODate | null;
  input: string | null;
  subject: string | null;
  sender: string | null;
  setup_steps: string[];
  expect: Record<string, unknown>;
}

export interface EvalSuite {
  suite: string;
  file: string;
  cases: EvalCase[];
}

export interface EvalHistoryRow {
  suite: string;
  score: number;
  cases: number;
  passed: number;
  run_at: ISODateTime;
  failures: { case: string; problem: string }[];
}

export interface AgentEvals {
  agent: string;
  suites: EvalSuite[];
  history: EvalHistoryRow[];
}

/* ------------------------------------------------------------------ manufacturing */

export type WorkOrderStatus = "draft" | "released" | "in_progress" | "completed" | "closed" | "cancelled";
/** What the work order list filters by: "open" is draft, released and in progress together. */
export type WorkOrderFilter = "open" | WorkOrderStatus;

export interface MfgItemRef {
  sku: string;
  name: string;
  uom: string;
}

export interface BomSummary {
  id: UUID;
  code: string;
  item: MfgItemRef;
  output_qty: Decimal;
  /** Number of component lines. */
  components: number;
  /** Labour and overhead for one batch of output_qty. */
  conversion_cost: Money;
  /** Null when a component has no cost yet. */
  unit_cost: Money | null;
  /** SKUs of components with no cost: never in stock and no BOM of their own. */
  missing_costs: string[];
  is_default: boolean;
  is_active: boolean;
  /** Work orders raised on this BOM, cancelled ones left out. */
  work_orders: number;
  conversion_per_unit?: Money;
  /** Routing steps; conversion then comes from their hours. */
  operations?: number;
}

export interface BomLine {
  line_no: number;
  sku: string;
  name: string;
  uom: string;
  qty: Decimal;
  scrap_pct: Decimal;
  /** The component is itself made here from a default BOM. */
  has_bom: boolean;
}

/** Where a cost in the roll-up came from: stock on hand, the component's own BOM, or nowhere. */
export type CostSource = "stock" | "bom" | "none";

export interface CostNode {
  sku: string;
  name: string;
  /** Quantity for one batch of the parent, scrap included. */
  qty: Decimal;
  unit_cost: Money | null;
  cost: Money | null;
  source: CostSource | string;
  children: CostNode[];
}

export interface BomDetail {
  id: UUID;
  code: string;
  item: MfgItemRef & { rate: Money };
  output_qty: Decimal;
  conversion_cost: Money;
  is_default: boolean;
  is_active: boolean;
  notes: string;
  created_by: string;
  created_at: ISODateTime;
  lines: BomLine[];
  cost: {
    material_per_unit: Money;
    conversion_per_unit: Money;
    unit_cost: Money | null;
    selling_price: Money;
    /** Percent, e.g. "32.5". Null without a cost or a price. */
    margin_pct: Decimal | null;
    missing: string[];
    tree: CostNode[];
  };
  where_used: { code: string; sku: string; is_default: boolean }[];
  operations: BomOperationRow[];
}

export interface WorkOrderSummary {
  id: UUID;
  number: string;
  item: MfgItemRef;
  qty: Decimal;
  qty_done: Decimal;
  status: WorkOrderStatus;
  date: ISODate;
  due_date: ISODate | null;
  late: boolean;
  /** Sales order number, when made for one. */
  sales_order: string | null;
  wip: Money;
  finished_value: Money;
  variance: Money;
  /** Costed from routing operations and their confirmations, not the BOM's flat conversion cost. */
  routed: boolean;
  scrap_qty: Decimal;
  /** Where a routed open order stands, e.g. "20 Check and label". */
  operation: string | null;
}

export interface WorkOrderMaterial {
  sku: string;
  name: string;
  uom: string;
  required_qty: Decimal;
  issued_qty: Decimal;
  issued_value: Money;
  left_qty: Decimal;
  /** Available in the materials warehouse. */
  available: Decimal;
  has_batch: boolean;
}

export interface WorkOrderShortage {
  sku: string;
  name: string;
  needed: Decimal;
  available: Decimal;
  short: Decimal;
}

export type ProductionLogKind = "issue" | "return" | "confirm" | "finish" | "close";

export interface ProductionLogRow {
  kind: ProductionLogKind | string;
  date: ISODate;
  sku: string | null;
  qty: Decimal | null;
  value: Money;
  batch_no: string | null;
  journal_entry_id: UUID | null;
  note: string;
  by: string;
  at: ISODateTime;
}

export interface WorkOrderCost {
  planned_material: Money;
  planned_conversion: Money;
  planned_total: Money;
  material_issued: Money;
  material_absorbed: Money;
  /** Hours confirmed on operations, charged to work in progress. */
  conversion_confirmed: Money;
  conversion_absorbed: Money;
  wip: Money;
  variance: Money;
  unit_cost: Money | null;
}

export type OperationStatus = "pending" | "started" | "done";

export interface WorkOrderOperation {
  id: UUID;
  seq: number;
  work_centre: string;
  work_centre_name: string;
  description: string;
  status: OperationStatus;
  planned_setup_hours: Decimal;
  planned_run_hours: Decimal;
  planned_hours: Decimal;
  /** Labour and overhead an hour. */
  rate: Money;
  planned_cost: Money;
  qty_good: Decimal;
  qty_scrap: Decimal;
  /** Good units the step before has passed on and this one has not reported yet. */
  ready_qty: Decimal;
  actual_setup_hours: Decimal;
  actual_run_hours: Decimal;
  actual_hours: Decimal;
  cost: Money;
  remaining_hours: Decimal;
  standard_run_hours_per_unit: Decimal;
}

export interface OperationConfirmationRow {
  id: UUID;
  seq: number | null;
  date: ISODate;
  qty_good: Decimal;
  qty_scrap: Decimal;
  scrap_reason: string | null;
  hours: Decimal;
  setup_hours: Decimal;
  run_hours: Decimal;
  cost: Money;
  final: boolean;
  operator: string | null;
  note: string;
  /** This row takes back an earlier one. */
  is_cancellation: boolean;
  /** A later row took this one back. */
  cancelled: boolean;
  journal_entry_id: UUID | null;
  by: string;
  at: ISODateTime;
}

export interface CostComparisonRow {
  kind: "material" | "operation" | "conversion";
  label: string;
  uom: string | null;
  planned_qty: Decimal | null;
  target_qty: Decimal | null;
  actual_qty: Decimal | null;
  planned: Money;
  target: Money;
  actual: Money;
  variance: Money;
  quantity_variance?: Money;
  price_variance?: Money;
  efficiency_variance?: Money;
}

export interface CostComparison {
  qty: Decimal;
  qty_done: Decimal;
  scrap_qty: Decimal;
  rows: CostComparisonRow[];
  planned: Money;
  /** Planned cost of what has been finished so far. */
  target: Money;
  actual: Money;
  variance: Money;
  planned_unit_cost: Money | null;
  actual_unit_cost: Money | null;
}

export interface WorkOrderDetail extends WorkOrderSummary {
  bom: string | null;
  materials_warehouse: string | null;
  finished_warehouse: string | null;
  sales_order_id: UUID | null;
  customer: string | null;
  notes: string;
  created_by: string;
  created_at: ISODateTime;
  closed_at: ISODateTime | null;
  has_batch: boolean;
  materials: WorkOrderMaterial[];
  shortages: WorkOrderShortage[];
  cost: WorkOrderCost;
  operations: WorkOrderOperation[];
  confirmations: OperationConfirmationRow[];
  comparison: CostComparison;
  log: ProductionLogRow[];
  activity: AuditEvent[];
}

export interface WorkCentre {
  code: string;
  name: string;
  cost_centre: string | null;
  hours_per_day: Decimal;
  days_per_week: number;
  weekly_hours: Decimal;
  labour_rate: Money;
  overhead_rate: Money;
  rate: Money;
  is_active: boolean;
  notes: string;
  hours_this_month: Decimal;
  absorbed_this_month: Money;
  open_load_hours: Decimal;
  /** Active BOMs that route through it. */
  boms: number;
}

export interface WorkCentreList {
  as_of: ISODate;
  rows: WorkCentre[];
}

export interface CapacityCell {
  week: ISODate;
  capacity: Decimal;
  /** Released and started work orders. */
  firm: Decimal;
  draft: Decimal;
  load_pct: number | null;
}

export interface CapacityRow {
  code: string;
  name: string;
  weekly_hours: Decimal;
  weeks: CapacityCell[];
  late_hours: Decimal;
  later_hours: Decimal;
  overloaded: ISODate[];
}

export interface CapacityPlan {
  as_of: ISODate;
  weeks: ISODate[];
  rows: CapacityRow[];
}

export interface DispatchRow {
  work_order_id: UUID;
  number: string;
  item: MfgItemRef;
  seq: number;
  description: string;
  status: OperationStatus;
  qty: Decimal;
  qty_good: Decimal;
  qty_scrap: Decimal;
  ready_qty: Decimal;
  remaining_hours: Decimal;
  due_date: ISODate | null;
  late: boolean;
}

export interface DispatchQueue {
  code: string;
  name: string;
  rows: DispatchRow[];
}

export interface BomOperationRow {
  seq: number;
  work_centre: string;
  work_centre_name: string;
  description: string;
  setup_minutes: Decimal;
  /** Minutes for one unit. */
  run_minutes: Decimal;
  rate: Money;
  /** Hours for one batch of output_qty. */
  hours: Decimal;
  cost: Money;
}

export interface PlanMake {
  /** order: short for an open sales order; stock: below the reorder level. */
  kind: "order" | "stock";
  item_id: UUID;
  sku: string;
  name: string;
  uom: string;
  qty: Decimal;
  bom: string;
  sales_order_id: UUID | null;
  sales_order: string | null;
  customer: string | null;
  due_date: ISODate | null;
  ordered?: Decimal;
  covered?: Decimal;
  on_hand?: Decimal;
  reorder_level?: Decimal;
}

export interface PlanBuy {
  sku: string;
  name: string;
  uom: string;
  /** Still to issue to open work orders. */
  needed_open: Decimal;
  /** What the suggested work orders would need. */
  needed_planned: Decimal;
  on_hand: Decimal;
  short: Decimal;
  /** Short against open work orders alone. */
  short_now: Decimal;
  lead_time_days: number | null;
  made_here: boolean;
}

export interface MfgPlan {
  as_of: ISODate;
  horizon_days: number;
  make: PlanMake[];
  buy: PlanBuy[];
}

export interface WipCheck {
  account: string | null;
  ledger: Money;
  work_orders: Money;
  difference: Money;
}

export interface MfgOverview {
  as_of: ISODate;
  enabled: boolean;
  work_orders: Record<"draft" | "released" | "in_progress" | "completed" | "closed", number>;
  late: number;
  finished_this_month: { value: Money; receipts: number };
  variance_this_month: Money;
  wip: WipCheck;
  to_make: number;
  to_buy: number;
  boms: number;
}

/** What the work order commands return. */
export interface WorkOrderRef {
  id?: UUID;
  number: string;
  status?: WorkOrderStatus;
  item?: string;
  qty?: Decimal;
  qty_done?: Decimal;
  bom?: string;
  shortages?: WorkOrderShortage[];
  issued_value?: Money;
  returned_value?: Money;
  value?: Money;
  unit_cost?: Money;
  variance?: Money;
  wip?: Money;
}

export interface BomRef {
  id?: UUID;
  code: string;
  item?: string;
  is_default: boolean;
  is_active?: boolean;
  unit_cost?: Money | null;
  missing_costs?: string[];
}

/* ------------------------------------------------------------------ HR and payroll */
// Pay figures only arrive for people who can see pay (read:pay.salaries). Fields marked
// optional below are simply missing for everyone else: never fill them with a placeholder.

export type EmployeeStatus = "active" | "exited" | string;
export type LeaveStatus = "requested" | "approved" | "rejected" | "cancelled";
export type PayrollRunStatus = "draft" | "submitted" | "paid" | "cancelled";
export type StatutoryKind = "pf" | "esi" | "pt" | "tds";
export type StatutoryStatus = "open" | "overdue" | "paid";

export interface PersonRef {
  code: string;
  name: string;
}

export interface EmployeeSummary {
  id: UUID;
  code: string;
  name: string;
  email: string | null;
  department: string;
  /** Where their pay is charged. */
  cost_centre?: string | null;
  designation: string;
  manager: PersonRef | null;
  join_date: ISODate;
  exit_date: ISODate | null;
  status: EmployeeStatus;
  state_code: string | null;
  /** Only for pay viewers; null when no salary is set. */
  monthly_gross?: Money | null;
}

export interface LeaveBalance {
  label: string;
  paid: boolean;
  entitled: Decimal;
  taken: Decimal;
  pending: Decimal;
  left: Decimal;
}

export interface LeaveEntry {
  id: UUID;
  employee: PersonRef;
  kind: string;
  label: string;
  paid: boolean;
  from_date: ISODate;
  to_date: ISODate;
  half_day: boolean;
  days: Decimal;
  status: LeaveStatus;
  reason: string;
  decided_by: string | null;
  decision_note: string | null;
  requested_at: ISODateTime;
}

export interface SalaryRow {
  effective_from: ISODate;
  basic: Money;
  hra: Money;
  special: Money;
  other: Money;
  gross: Money;
  reason: string;
}

/** One person's figures for one month. */
export interface PayslipFigures {
  days_in_month: number;
  payable_days: Decimal;
  lop_days: Decimal;
  basic: Money;
  hra: Money;
  special: Money;
  other: Money;
  gross: Money;
  pf_wage: Money;
  pf_employee: Money;
  esi_employee: Money;
  pt: Money;
  tds: Money;
  deductions: Money;
  net: Money;
  pf_employer_eps: Money;
  pf_employer_epf: Money;
  pf_admin: Money;
  esi_employer: Money;
  employer: Money;
  /** Salary advance instalment taken from this month's pay. */
  loan_recovery?: Money;
  cost_centre?: string | null;
  notes: string;
}

export interface Payslip extends PayslipFigures {
  run: string;
  month: string;
  status: PayrollRunStatus;
}

export interface EmployeeDetail extends EmployeeSummary {
  gender: "female" | "male" | "other" | null;
  pf_member: boolean;
  esi_member: boolean;
  /** Masked like ••••••234F for people who can't see pay. */
  uan: string | null;
  pan: string | null;
  esic_no: string | null;
  exit_reason: string | null;
  notes: string;
  leave_balances: Record<string, LeaveBalance>;
  leave: LeaveEntry[];
  activity?: AuditEvent[];
  salary_history?: SalaryRow[];
  payslips?: Payslip[];
  advances?: AdvanceRow[];
  full_final?: FullFinalRow | null;
  /** Only for someone who has left and is not settled yet. */
  full_final_preview?: FullFinalPreview | { error: string };
  last_payroll_posted?: boolean;
}

export type AdvanceStatus = "open" | "closed" | "cancelled";
export type AdvanceKind = "advance" | "loan";

export interface AdvanceRow {
  id: UUID;
  number: string;
  kind: AdvanceKind;
  amount: Money;
  emi: Money;
  given_on: ISODate;
  start_period: ISODate;
  start_month: string;
  recovered: Money;
  balance: Money;
  months_left: number;
  status: AdvanceStatus;
  reason: string;
  journal_entry_id: UUID | null;
  recoveries: { run: string; run_id: UUID | null; month: string; amount: Money }[];
  employee?: PersonRef & { department: string };
}

export interface FullFinalPreview {
  employee: PersonRef & { exit_date: ISODate; join_date: ISODate };
  last_basic: Money;
  monthly_gross: Money;
  leave_days: Decimal;
  leave_encashment: Money;
  service_years: number;
  service_days: number;
  gratuity: Money;
  notice_short_days: number;
  notice_recovery: Money;
  loan: { id: UUID; number: string; balance: Money } | null;
  loan_recovery: Money;
  net: Money;
  notes: string[];
}

export interface FullFinalRow {
  id: UUID;
  number: string;
  date: ISODate;
  status: "settled" | "paid";
  last_basic: Money;
  leave_days: Decimal;
  leave_encashment: Money;
  service_years: number;
  gratuity: Money;
  notice_short_days: number;
  notice_recovery: Money;
  loan_recovery: Money;
  net: Money;
  paid_on: ISODate | null;
  notes: string;
  journal_entry_id: UUID | null;
  paid_journal_id: UUID | null;
  employee?: PersonRef;
}

export interface AdvancesReport {
  outstanding: Money;
  open: number;
  due_this_month: Money;
  rows: AdvanceRow[];
  settlements: FullFinalRow[];
  to_settle: (PersonRef & { exit_date: ISODate })[];
}

export interface CentreCost {
  code: string | null;
  name: string;
  people: number;
  gross: Money;
  employer: Money;
  cost: Money;
}

export interface PayrollRunSummary {
  id: UUID;
  number: string;
  period: ISODate;
  month: string;
  status: PayrollRunStatus;
  people: number;
  gross: Money;
  deductions: Money;
  net: Money;
  employer_cost: Money;
  total_cost: Money;
  paid_on: ISODate | null;
  created_by: string;
}

export interface PayrollLine extends PayslipFigures {
  line_no: number;
  employee: PersonRef & { department: string };
  previous_gross: Money | null;
}

export type PayrollTotals = Record<
  "basic" | "hra" | "special" | "other" | "gross" | "pf_employee" | "esi_employee" | "pt" | "tds" | "net" | "pf_employer_eps" | "pf_employer_epf" | "pf_admin" | "esi_employer",
  Money
>;

export interface PayrollRunDetail extends PayrollRunSummary {
  notes: string;
  pay_by: ISODate;
  previous: { number: string; gross: Money } | null;
  /** Percent change in gross against the last posted run; "0" when there is none. */
  change_pct: Decimal;
  journal_entry_id: UUID | null;
  paid_journal_id: UUID | null;
  lines: PayrollLine[];
  totals: PayrollTotals & { loan_recovery?: Money };
  by_cost_centre?: CentreCost[];
  activity?: AuditEvent[];
}

export interface StatutoryPaymentRow {
  amount: Money;
  paid_on: ISODate;
  reference: string;
}

export interface StatutoryDue {
  kind: StatutoryKind;
  label: string;
  period: ISODate;
  month: string;
  due: Money;
  paid: Money;
  left: Money;
  due_date: ISODate;
  days_to_due: number;
  status: StatutoryStatus;
  payments: StatutoryPaymentRow[];
}

export interface StatutoryReport {
  as_of: ISODate;
  open: Money;
  overdue: Money;
  rows: StatutoryDue[];
}

export interface PayrollCheckRow {
  key: string;
  account: string;
  ledger: Money;
  owed: Money;
  difference: Money;
}

export interface PayrollCheck {
  enabled: boolean;
  ok: boolean;
  rows: PayrollCheckRow[];
}

export interface HrOverview {
  as_of: ISODate;
  enabled: boolean;
  headcount: number;
  departments: Record<string, number>;
  joining_this_month: number;
  leaving_this_month: number;
  on_leave_today: number;
  leave_pending: number;
  no_salary: PersonRef[];
  /** The rest only for pay viewers. */
  latest_run?: PayrollRunSummary | null;
  due_run?: { month: string; status: "not started" | PayrollRunStatus; number: string | null };
  statutory?: StatutoryReport;
  check?: PayrollCheck;
}

/** What the employee commands return. */
export interface EmployeeRef {
  id: UUID;
  code: string;
  name: string;
  status: EmployeeStatus;
  effective_from?: ISODate;
  change_pct?: Decimal;
  monthly_gross?: Money;
  exit_date?: ISODate;
}

export interface LeaveRef {
  id: UUID;
  status: LeaveStatus;
  days: Decimal;
  employee?: string;
  kind?: string;
}

/** What the payroll run commands return. */
export interface PayrollRunRef {
  id: UUID;
  number: string;
  status: PayrollRunStatus;
  period?: ISODate;
  month?: string;
  people?: number;
  gross?: Money;
  deductions?: Money;
  net?: Money;
  employer_cost?: Money;
  skipped?: (PersonRef & { reason: string })[];
  change_pct?: Decimal;
  previous?: string | null;
  journal_entry?: string;
  pay_by?: ISODate;
  paid_on?: ISODate;
}

export interface StatutoryPaymentRef {
  kind: StatutoryKind;
  month: string;
  paid: Money;
  left: Money;
  journal_entry: string;
}

export interface SalaryIn {
  basic: string;
  hra: string;
  special: string;
  other: string;
}

/* ------------------------------------------------------------------ projects */
// Costs, cost rates and margins come from salaries, so they only arrive for people who can
// see pay (read:pay.salaries). Fields marked optional below are missing for everyone else.

export type ProjectStatus = "active" | "on_hold" | "completed" | "cancelled";
export type ProjectFilter = "open" | ProjectStatus;
export type ProjectBilling = "time_material" | "fixed" | "internal";
export type TimeStatus = "submitted" | "approved" | "rejected";

export interface ProjectCustomer {
  id: UUID;
  code: string;
  name: string;
}

export interface ProjectSummary {
  id: UUID;
  code: string;
  name: string;
  customer: ProjectCustomer | null;
  billing: ProjectBilling;
  status: ProjectStatus;
  start_date: ISODate;
  end_date: ISODate | null;
  /** Active and past its end date. */
  overdue: boolean;
  manager: PersonRef | null;
  /** Fixed-price projects only. */
  contract_value: Money | null;
  budget_hours: Decimal;
  late_milestones: number;
  hours: Decimal;
  hours_waiting: Decimal;
  billed: Money;
  unbilled: Money;
  /** 0 to 100 and beyond; null without a budget. */
  budget_hours_used_pct: Decimal | null;
  contract_left: Money | null;
  budget_cost?: Money;
  cost?: Money;
  margin?: Money;
  margin_pct?: Decimal | null;
  budget_cost_used_pct?: Decimal | null;
}

export interface ProjectMember {
  code: string;
  name: string;
  role: string;
  bill_rate: Money;
  active: boolean;
  /** Approved hours. */
  hours: Decimal;
  cost_rate?: Money | null;
}

export interface ProjectMilestone {
  id: UUID;
  line_no: number;
  name: string;
  due_date: ISODate | null;
  amount: Money;
  status: "open" | "done";
  done_on: ISODate | null;
  late: boolean;
  invoice: { id: UUID; number: string } | null;
}

export interface TimeEntry {
  id: UUID;
  date: ISODate;
  employee: PersonRef | null;
  hours: Decimal;
  task: string;
  billable: boolean;
  bill_rate: Money;
  value: Money;
  status: TimeStatus;
  written_off: boolean;
  decision_note: string | null;
  invoice: { id: UUID; number: string; status: string } | null;
  cost_rate?: Money | null;
  cost?: Money | null;
  /** On the time list only. */
  project?: { code: string; name: string };
}

export interface ProjectExpense {
  id: UUID;
  number: string;
  date: ISODate;
  description: string;
  amount: Money;
  billable: boolean;
  employee: PersonRef | null;
  reference: string;
  invoice: { id: UUID; number: string } | null;
}

export interface ProjectInvoice {
  id: UUID;
  number: string;
  date: ISODate;
  status: string;
  total: Money;
}

export interface ProjectDetail extends ProjectSummary {
  notes: string;
  item: { sku: string; name: string; gst_rate: Decimal } | null;
  closed_on: ISODate | null;
  members: ProjectMember[];
  milestones: ProjectMilestone[];
  time: TimeEntry[];
  expenses: ProjectExpense[];
  ready_to_bill: { hours: Decimal; time: Money; milestones: Money; expenses: Money; total: Money };
  written_off_hours: Decimal;
  billable_hours: Decimal;
  expense_cost: Money;
  invoices: ProjectInvoice[];
  labour_cost?: Money;
  no_cost_hours?: Decimal;
  activity?: AuditEvent[];
}

export type ProjectsOverview =
  | { enabled: false; as_of: ISODate }
  | {
      enabled: true;
      as_of: ISODate;
      active: number;
      on_hold: number;
      hours_this_month: Decimal;
      waiting_entries: number;
      waiting_hours: Decimal;
      unbilled: Money;
      over_budget: { code: string; name: string; used_pct: Decimal }[];
      late_milestones: { project: string; name: string; due_date: ISODate; amount: Money }[];
      projects: ProjectSummary[];
      cost?: Money;
      margin?: Money;
    };

/** What the project commands return. */
export interface ProjectRef {
  id: UUID;
  code: string;
  name: string;
  status: ProjectStatus;
  billing: ProjectBilling;
  members?: number;
  milestones?: number;
  note?: string;
  was?: ProjectStatus;
  milestone_id?: UUID;
  amount?: Money;
  ready_to_bill?: boolean;
}

export interface TimeEntryRef {
  id: UUID;
  project: string;
  employee: string;
  date: ISODate;
  hours: Decimal;
  billable: boolean;
  status: TimeStatus;
}

export interface TimeDecision {
  entries: number;
  hours: Decimal;
  status: TimeStatus;
  note?: string;
}

export interface ProjectExpenseRef {
  id: UUID;
  number: string;
  project: string;
  amount: Money;
  journal_entry: string;
}

export interface ProjectInvoiceRef {
  id: UUID;
  number?: string;
  status?: string;
  project: string;
  hours: Decimal;
  milestones: number;
  expenses: number;
  before_gst: Money;
  [key: string]: unknown;
}

/* ------------------------------------------------------------------ banking and imports (connectors) */

export type BankLineStatus = "open" | "matched" | "ignored";
export type BankMatchHow = "auto" | "manual";
export type DateOrder = "dmy" | "mdy";

/** A bank or cash account that statements are imported into. */
export interface BankAccount {
  code: string;
  name: string;
  last_statement_to: ISODate | null;
  last_closing_balance: Money | null;
  open_lines: number;
}

export interface BankStatementSummary {
  id: UUID;
  account: string;
  filename: string;
  from: ISODate;
  to: ISODate;
  closing_balance: Money | null;
  money_in: Money;
  money_out: Money;
  lines: number;
  open: number;
  matched: number;
  ignored: number;
  /** How many places the running balance did not follow from the line before. */
  balance_breaks: number;
  imported_at: ISODateTime;
}

/** A journal line that could explain a bank line, best first. */
export interface BankCandidate {
  journal_line_id: UUID;
  entry_id: UUID;
  number: string;
  date: ISODate;
  memo: string;
  source_type: string | null;
  /** Days between the bank line and the entry; older servers send days_apart. */
  days?: number;
  days_apart?: number;
  score?: number;
}

export interface BankLine {
  id: UUID;
  line_no: number;
  date: ISODate;
  narration: string;
  reference: string;
  in: Money;
  out: Money;
  balance: Money | null;
  status: BankLineStatus;
  matched_how: BankMatchHow | null;
  note: string;
  entry: { entry_id: UUID; number: string; date: ISODate; memo: string } | null;
  /** Only on open lines. */
  candidates?: BankCandidate[];
}

export interface BookEntryNotInBank {
  journal_line_id: UUID;
  number: string;
  date: ISODate;
  memo: string;
  in: Money;
  out: Money;
}

export interface BankReconciliation {
  as_of: ISODate;
  book_balance: Money;
  bank_balance: Money | null;
  in_bank_not_in_books: { in: Money; out: Money };
  in_books_not_in_bank: { in: Money; out: Money };
  book_entries_not_in_bank: BookEntryNotInBank[];
  difference: Money | null;
  reconciled: boolean;
}

export interface BankStatementDetail {
  id: UUID;
  account: string;
  filename: string;
  from: ISODate;
  to: ISODate;
  opening_balance: Money | null;
  closing_balance: Money | null;
  money_in: Money;
  money_out: Money;
  balance_breaks: number;
  activity?: AuditEvent[];
  lines: BankLine[];
  reconciliation: BankReconciliation;
}

export type ImportKind = "bank_statement" | "tally";

export interface ImportRecord {
  id: UUID;
  kind: ImportKind | string;
  filename: string;
  summary: Record<string, unknown>;
  at: ISODateTime;
  by: string;
}

/** What conn.import_bank_statement returns. */
export interface BankStatementImported {
  id: UUID;
  account: string;
  from: ISODate;
  to: ISODate;
  lines: number;
  already_imported: number;
  money_in: Money;
  money_out: Money;
  closing_balance: Money | null;
  /** Line numbers where the running balance breaks. */
  balance_breaks: number[];
  columns: Record<string, string>;
}

export interface BankAutoMatch {
  id: UUID;
  matched: number;
  open: number;
  matches: unknown[];
}

export interface TallyCustomer {
  name: string;
  gstin: string | null;
  state_code: string | null;
  email: string | null;
  address: string | null;
  aliases: string[];
  opening: Money | null;
  exists: boolean;
  problem: string | null;
}

export interface TallyItem {
  name: string;
  sku: string;
  unit: string | null;
  hsn: string | null;
  gst_rate: Decimal | null;
  opening_qty: Decimal | null;
  opening_rate: Money | null;
  opening_value: Money | null;
  exists: boolean;
  problem: string | null;
}

export interface TallyLedger {
  name: string;
  group: string;
  primary: string;
  opening: Money | null;
  /** Why the ledger is left out of the import, when it is. */
  left_out?: string | null;
  account?: string | null;
  problem?: string | null;
}

export interface TallyPreview {
  customers: TallyCustomer[];
  items: TallyItem[];
  ledgers: TallyLedger[];
  opening_journal: { account: string; debit: Money; credit: Money }[];
  ledgers_needing_an_account: string[];
  warnings: string[];
  counts: { customers_new: number; items_new: number; groups: number; ledgers: number };
}

/** What conn.import_tally returns. */
export interface TallyImported {
  /** How many customers and items were created. */
  customers: number;
  items: number;
  skipped: string[];
  opening_stock: { entry_id: UUID; number: string; lines: number } | null;
  opening_journal: { status: string; number: string | null; inbox_item_id: UUID | null } | null;
  warnings: string[];
}

/* ------------------------------------------------------------------ procure to pay */

export interface SupplierRef {
  id: UUID;
  code: string;
  name: string;
  msme: boolean;
}

interface SupplierBase {
  id: UUID;
  code: string;
  name: string;
  gstin: string | null;
  state_code: string | null;
  pan: string | null;
  email: string | null;
  phone: string | null;
  payment_terms_days: number;
  msme: boolean;
  udyam_no: string | null;
  tds_section: string | null;
  /** Bank name, the account masked to its last four digits, and the IFSC. Empty when none is on record. */
  paid_to: string;
  bank_changed_on: ISODate | null;
  /** Changed inside the cooling period: payments now need a second look. */
  bank_changed_recently: boolean;
  bank_changed_days: number | null;
  is_active: boolean;
}

export interface SupplierSummary extends SupplierBase {
  outstanding: Money;
  /** Advances paid and debit notes not yet set against a bill. */
  unapplied_credit?: Money;
}

export interface SupplierDetail extends SupplierBase {
  address: string;
  aliases: string[];
  /** One sentence per change, newest last. Account numbers inside are masked. */
  bank_history: string[];
  bills: PurchaseBillSummary[];
  orders: PurchaseOrderSummary[];
  debit_notes: SupplierDebitNoteSummary[];
  returns: PurchaseReturnSummary[];
  /** What open bills still owe the supplier. */
  outstanding: Money;
  /** Advances and debit notes not yet set against a bill. */
  open_credits: SupplierCredit[];
  unapplied_credit: Money;
  refunds?: RefundRow[];
  open_bills: { id: UUID; number: string; invoice: string; due_date: ISODate; outstanding: Money }[];
  activity?: AuditEvent[];
}

export interface SupplierCredit {
  kind: "payment" | "debit_note";
  id: UUID;
  number: string;
  date: ISODate;
  amount: Money;
}

export type PurchaseOrderStatus = "draft" | "open" | "partly_received" | "received" | "closed" | "cancelled";
export type PurchaseOrderFilter = "open" | Exclude<PurchaseOrderStatus, "open">;

export interface PurchaseOrderSummary {
  id: UUID;
  number: string;
  date: ISODate;
  status: PurchaseOrderStatus;
  supplier: SupplierRef | null;
  expected_date: ISODate | null;
  late: boolean;
  grand_total: Money;
  /** Share of the ordered quantity received, 0 to 100. */
  received_pct: Decimal;
  source: string;
}

export interface PurchaseOrderLine {
  id: UUID;
  line_no: number;
  sku: string | null;
  description: string;
  hsn: string;
  qty: Decimal;
  rate: Decimal;
  gst_rate: Decimal;
  taxable: Money;
  received_qty: Decimal;
  billed_qty: Decimal;
  /** Sent back to the supplier after it was billed. */
  returned_qty: Decimal;
  /** A stock item while inventory is on: it has to be received before it is billed. */
  stocked: boolean;
}

export interface PurchaseOrderDetail extends PurchaseOrderSummary {
  notes: string;
  subtotal: Money;
  cgst: Money;
  sgst: Money;
  igst: Money;
  round_off: Money;
  created_by: string;
  lines: PurchaseOrderLine[];
  receipts: GoodsReceiptOnOrder[];
  returns: PurchaseReturnSummary[];
  bills: { id: UUID; number: string; invoice: string; status: PurchaseBillStatus }[];
  activity?: AuditEvent[];
}

export type PurchaseBillStatus = "draft" | "unpaid" | "partly_paid" | "paid" | "cancelled";
export type PurchaseBillFilter = "open" | PurchaseBillStatus;
export type BillMatchStatus = "matched" | "exceptions" | "no_order";
export type MatchExceptionKind = "not_on_order" | "no_receipt" | "qty" | "price" | "gst_rate" | "total";

export interface MatchException {
  /** The bill line, or null for the bill as a whole. */
  line: number | null;
  kind: MatchExceptionKind | string;
  text: string;
  billed?: Decimal;
  billable?: Decimal;
  order_rate?: Decimal;
  bill_rate?: Decimal;
  pct?: Decimal;
}

export interface MatchDetail {
  status?: BillMatchStatus | string;
  exceptions?: MatchException[];
  checked_on?: ISODate;
  stated_total?: Money;
}

export interface PurchaseBillSummary {
  id: UUID;
  number: string;
  supplier: SupplierRef | null;
  supplier_invoice_no: string;
  supplier_invoice_date: ISODate;
  date: ISODate;
  due_date: ISODate;
  overdue_days: number;
  status: PurchaseBillStatus;
  grand_total: Money;
  tds_amount: Money;
  payable: Money;
  outstanding: Money;
  match: BillMatchStatus | string | null;
  /** How many exceptions the three-way match found. */
  exceptions: number;
  reverse_charge: boolean;
  source: string;
}

export interface GoodsReceiptOnOrder {
  id: UUID;
  number: string;
  date: ISODate;
  value: Money;
  challan: string;
  lines: { id: UUID; sku: string | null; description: string; qty: Decimal; returned_qty: Decimal; rate: Decimal; batch_no: string | null }[];
}

export interface GoodsReceiptRow {
  id: UUID;
  number: string;
  date: ISODate;
  supplier: SupplierRef | null;
  order: string | null;
  po_id: UUID;
  value: Money;
  challan: string;
}

export interface LandedCost {
  receipt: string;
  lines: { item: string; share: Money; on_hand: Money; sold: Money }[];
}

export interface PurchaseBillLine {
  id: UUID;
  line_no: number;
  debited_qty: Decimal;
  debited_value: Money;
  /** Taxable value a debit note can still take off this line. */
  left_to_reduce: Money;
  landed: LandedCost | null;
  description: string;
  account: string | null;
  on_order: boolean;
  hsn: string | null;
  qty: Decimal;
  rate: Decimal;
  gst_rate: Decimal;
  taxable: Money;
  tax: Money;
  cost_centre?: string | null;
}

export interface PurchaseBillDetail extends PurchaseBillSummary {
  order: { id: UUID; number: string } | null;
  subtotal: Money;
  cgst: Money;
  sgst: Money;
  igst: Money;
  round_off: Money;
  itc_eligible: boolean;
  tds: { section: string; rate: Decimal; base: Money; note: string } | null;
  tds_paid: boolean;
  match_detail: MatchDetail;
  /** For an MSME supplier, the last day it can be paid within the legal limit. */
  msme_deadline: ISODate | null;
  notes: string;
  created_by: string;
  lines: PurchaseBillLine[];
  debit_notes: SupplierDebitNoteSummary[];
  /** Payments and debit notes set against this bill. */
  applied: SupplierCredit[];
  activity?: AuditEvent[];
}

export type PurchaseReturnReason = "damaged" | "wrong_item" | "excess" | "quality" | "other";
export type DebitNoteReason = "price" | "discount" | "other";

export interface PurchaseReturnSummary {
  id: UUID;
  number: string;
  date: ISODate;
  status: string;
  supplier: SupplierRef | null;
  reason: PurchaseReturnReason | string;
  value: Money;
  qty: Decimal;
}

export interface PurchaseReturnDetail extends PurchaseReturnSummary {
  receipt: { id: UUID; number: string } | null;
  order: { id: UUID; number: string } | null;
  transporter: string;
  vehicle_no: string;
  notes: string;
  created_by: string;
  lines: { line_no: number; sku: string | null; description: string; qty: Decimal; unbilled_qty: Decimal; billed_qty: Decimal; cost: Money }[];
  debit_notes: SupplierDebitNoteSummary[];
  activity?: AuditEvent[];
}

export interface SupplierDebitNoteSummary {
  id: UUID;
  number: string;
  date: ISODate;
  status: "open" | "applied" | string;
  supplier: SupplierRef | null;
  bill: { id: UUID; number: string; invoice: string } | null;
  reason: string;
  supplier_note_no: string;
  subtotal: Money;
  tax: Money;
  amount: Money;
  unapplied: Money;
}

export interface SupplierDebitNoteDetail extends SupplierDebitNoteSummary {
  cgst: Money;
  sgst: Money;
  igst: Money;
  reverse_charge: boolean;
  return: { id: UUID; number: string } | null;
  in_purchase_register: boolean;
  notes: string;
  created_by: string;
  lines: { line_no: number; description: string; hsn: string; qty: Decimal; rate: Decimal; gst_rate: Decimal; taxable: Money; tax: Money; cost: Money }[];
  allocations: { bill: { id: UUID; number: string } | null; date: ISODate; amount: Money }[];
  activity?: AuditEvent[];
}

export interface DebitNoteRef {
  id: UUID;
  number: string;
  status: string;
  amount: Money;
  applied: Money;
  unapplied: Money;
}

export interface PurchaseReturnRef {
  id: UUID;
  number: string;
  value: Money;
  order: string;
  order_status: PurchaseOrderStatus;
  debit_notes: DebitNoteRef[];
}

export interface SupplierCreditApplied {
  source: string;
  applied: { bill: string; amount: Money; bill_status: PurchaseBillStatus }[];
  left: Money;
}

export type PayablesBucket = "not_due" | "1_30" | "31_60" | "61_90" | "over_90";
export const PAYABLES_BUCKETS: PayablesBucket[] = ["not_due", "1_30", "31_60", "61_90", "over_90"];

export type PayablesSupplier = {
  supplier: SupplierRef;
  outstanding: Money;
  overdue: Money;
  bills: number;
} & Record<PayablesBucket, Money>;

export interface ReceivedNotBilled {
  po_id: UUID;
  po: string;
  supplier_id: UUID;
  po_line_id: UUID;
  description: string;
  qty: Decimal;
  rate: Decimal;
  value: Money;
  received_on: ISODate;
  days: number;
}

export interface Payables {
  as_of: ISODate;
  total: Money;
  buckets: Record<PayablesBucket, Money>;
  suppliers: PayablesSupplier[];
  due_soon: PurchaseBillSummary[];
  msme_at_risk: (PurchaseBillSummary & { days_left: number })[];
  received_not_billed: ReceivedNotBilled[];
}

export type SupplierPaymentMode = "bank" | "neft" | "rtgs" | "imps" | "upi" | "cheque" | "cash";

export interface SupplierPayment {
  id: UUID;
  number: string;
  date: ISODate;
  supplier: SupplierRef | null;
  amount: Money;
  unallocated: Money;
  mode: SupplierPaymentMode | string;
  reference: string;
  paid_to: string;
  /** How many bills it settled. */
  bills: number;
}

export interface SupplierTdsMonth {
  period: string;
  deducted: Money;
  unpaid: Money;
  bills: number;
  by_section: Record<string, Money>;
  due: ISODate;
  late: boolean;
}

export interface SupplierTdsDeposit {
  id: UUID;
  number: string;
  period: string;
  date: ISODate;
  amount: Money;
  challan: string;
  by_section: Record<string, Money>;
  late: boolean;
}

export interface SupplierTdsReport {
  months: SupplierTdsMonth[];
  deposits: SupplierTdsDeposit[];
  sections: Record<string, { label: string; rate: Decimal; enabled: boolean }>;
}

/* what the procure-to-pay commands return */

export interface SupplierCreated {
  id: UUID;
  code: string;
  name: string;
}

export interface SupplierBankChanged {
  id: UUID;
  code: string;
  before: string;
  now: string;
}

export interface PurchaseOrderRef {
  id: UUID;
  number: string;
  status: PurchaseOrderStatus;
  grand_total?: Money;
}

export interface GoodsReceiptRef {
  id: UUID;
  number: string;
  order: string;
  order_status: PurchaseOrderStatus;
  stock_entry: string;
  value: Money;
}

export interface PurchaseBillRef {
  id: UUID;
  number: string;
  status: PurchaseBillStatus;
  grand_total: Money;
  tds_amount: Money;
  payable: Money;
  due_date: ISODate;
  match: BillMatchStatus | string | null;
  exceptions: string[];
  journal_entry?: string;
}

export interface PurchaseBillCancelled {
  id: UUID;
  number: string;
  status: PurchaseBillStatus;
  reversal: string | null;
}

export interface SupplierPaymentRef {
  id: UUID;
  number: string;
  status: string;
  allocated: Money;
  unallocated: Money;
  paid_to: string;
}

export interface PayBillsResult {
  status: string;
  payments: { number: string; supplier: string; amount: Money; paid_to: string }[];
  total: Money;
}

export interface TdsDeposited {
  id: UUID;
  number: string;
  amount: Money;
  by_section: Record<string, Money>;
  bills: number;
  due: ISODate;
  late: boolean;
  journal_entry: string;
}

export interface DashboardMonth {
  month: string;
  start: ISODate;
  end: ISODate;
  income: Money;
  expenses: Money;
  net_profit: Money;
  invoiced: Money;
  collected: Money;
  cash: Money;
}

export interface Dashboard {
  as_of: ISODate;
  months: DashboardMonth[];
  fy_start: ISODate;
  expense_mix: { name: string; amount: Money }[];
  cash_now: Money;
  receivables_now: Money;
  payables_now: Money;
  monthly_spend: Money;
  cover_months: Money | null;
}

/* ------------------------------------------------------------------ controlling */

export type CentreKind = "cost" | "profit";

export interface CostCentreRow {
  code: string;
  name: string;
  kind: CentreKind;
  parent: string | null;
  manager: string;
  is_active: boolean;
  income: Money;
  expense: Money;
  net: Money;
  /** Expense budgeted on this centre up to the current month, or null with no approved budget. */
  budget_expense: Money | null;
  /** This year's spend on the account and centre pairs that budget covers. */
  budget_actual: Money | null;
  postings: number;
  children: string[];
  rollup_income: Money;
  rollup_expense: Money;
}

export interface CostCentreList {
  enabled: boolean;
  fy_start: ISODate;
  fy_label: string;
  as_of: ISODate;
  rows: CostCentreRow[];
  unassigned: { income: Money; expense: Money };
}

export interface CostCentrePnl {
  start: ISODate;
  end: ISODate;
  centres: { code: string; name: string; kind: CentreKind }[];
  rows: { account: string; name: string; type: "income" | "expense"; by_centre: Record<string, Money>; unassigned: Money; total: Money }[];
  /** centre null is what sits on no centre. */
  summary: { centre: string | null; income: Money; expense: Money; profit: Money }[];
}

export type BudgetStatus = "draft" | "approved" | "superseded";

export interface BudgetRow {
  id: UUID;
  name: string;
  fy_start: ISODate;
  fy_label: string;
  version: number;
  status: BudgetStatus;
  total: Money;
  lines: number;
  prepared_by: string;
  approved_by: string | null;
  approved_at: ISODateTime | null;
  created_at: ISODateTime;
  notes: string;
}

export interface BudgetLineDetail {
  line_no: number;
  account: string;
  name: string;
  type: "income" | "expense";
  cost_centre: string | null;
  months: Money[];
  total: Money;
}

export interface BudgetDetail extends Omit<BudgetRow, "lines"> {
  months: ISODate[];
  lines: BudgetLineDetail[];
  activity: AuditEvent[];
}

export type VarianceStatus = "ok" | "near" | "over" | "behind" | "unbudgeted";

export interface BudgetVsActualRow {
  account: string;
  name: string;
  type: "income" | "expense";
  cost_centre: string | null;
  budget_ytd: Money;
  actual_ytd: Money;
  /** Positive is in the company's favour: spent under budget, or earned over it. */
  variance: Money;
  used_pct: Decimal | null;
  budget_year: Money;
  status: VarianceStatus;
  months_budget: Money[];
  months_actual: Money[];
}

export interface BudgetVsActual {
  fy_start: ISODate;
  fy_end: ISODate;
  fy_label: string;
  through: ISODate;
  months_elapsed: number;
  centre: string | null;
  warn_at_pct: number;
  budget: Omit<BudgetRow, "lines"> & { lines: number } | null;
  draft: Omit<BudgetRow, "lines"> & { lines: number } | null;
  rows: BudgetVsActualRow[];
  monthly: { month: ISODate; closed: boolean; budget_income: Money; budget_expense: Money; actual_income: Money | null; actual_expense: Money | null }[];
  totals: Record<"income" | "expense", { budget_ytd: Money; actual_ytd: Money; budget_year: Money }>;
  profit: { budget_ytd: Money; actual_ytd: Money };
  flags: { over: number; near: number; unbudgeted: number };
}

export interface BudgetSuggest {
  fy_start: ISODate;
  fy_label: string;
  based_on: string;
  uplift_pct: Decimal;
  lines: { account: string; name: string; type: "income" | "expense"; cost_centre: string | null; months: Money[]; total: Money }[];
}

/* ------------------------------------------------------------------ GST: e-way bills and GSTR-3B */

export type EWayStatus = "part_a" | "active" | "expired" | "cancelled";
export const EWAY_STATUSES: EWayStatus[] = ["part_a", "active", "expired", "cancelled"];
export type TransportMode = "road" | "rail" | "air" | "ship";
export type VehicleReason = "first_time" | "breakdown" | "transhipment" | "others";
export type ExtendReason = "natural_calamity" | "law_and_order" | "transhipment" | "accident" | "others";
export type EWayCancelReason = "duplicate" | "order_cancelled" | "data_entry_mistake" | "others";

export interface EWayRef {
  id: UUID;
  number: string;
  invoice_id: UUID;
  invoice: string | null;
  status: EWayStatus;
  valid_from: ISODateTime | null;
  valid_until: ISODateTime | null;
  vehicle_no: string | null;
}

export interface EWayRow {
  id: UUID;
  number: string;
  status: EWayStatus;
  invoice_id: UUID;
  invoice: string;
  customer: string;
  value: Money;
  distance_km: number;
  transport_mode: TransportMode;
  vehicle_no: string | null;
  to_place: string;
  generated_at: ISODateTime;
  valid_until: ISODateTime | null;
  hours_left: number | null;
}

export interface EWayPending {
  invoice_id: UUID;
  number: string;
  date: ISODate;
  customer: string;
  place_of_supply: string;
  grand_total: Money;
}

export interface EWayList {
  enabled: boolean;
  mode: string;
  threshold: Money;
  km_per_day: number;
  counts: Record<EWayStatus, number>;
  bills: EWayRow[];
  pending: EWayPending[];
}

export interface EWayVehicle {
  vehicle_no: string;
  reason: VehicleReason;
  place: string;
  remark?: string;
  at: ISODateTime;
}

export interface EWayExtension {
  at: ISODateTime;
  remaining_km: number;
  place: string;
  reason: ExtendReason;
  remark?: string;
  from: ISODateTime;
  to: ISODateTime;
}

export interface EWayDetail {
  id: UUID;
  number: string;
  status: EWayStatus;
  mode: string;
  invoice_id: UUID;
  invoice: string | null;
  invoice_date: ISODate | null;
  customer: string | null;
  customer_gstin: string | null;
  value: Money;
  distance_km: number;
  transport_mode: TransportMode;
  transporter_gstin: string | null;
  transporter_name: string;
  transport_doc_no: string | null;
  transport_doc_date: ISODate | null;
  vehicle_no: string | null;
  from_place: string;
  to_place: string;
  to_pincode: string;
  generated_at: ISODateTime;
  valid_from: ISODateTime | null;
  valid_until: ISODateTime | null;
  vehicles: EWayVehicle[];
  extensions: EWayExtension[];
  payload: Record<string, unknown> | null;
  cancelled_at: ISODateTime | null;
  cancel_reason: string | null;
  created_by: string;
  can_extend: boolean;
  extend_opens: ISODateTime | null;
  cancel_until: ISODateTime | null;
}

export interface Gstr3bHeads {
  txval: Money;
  iamt: Money;
  camt: Money;
  samt: Money;
  csamt: Money;
}

export interface Gstr3bTax {
  igst?: Money;
  cgst?: Money;
  sgst?: Money;
}

export interface Gstr3b {
  period: string;
  due_on: ISODate;
  filed: { on: ISODate; arn: string } | null;
  documents: number;
  outward: Gstr3bHeads;
  nil_rated: Money;
  reverse_charge_inward: Gstr3bHeads;
  unregistered_inter_state: { pos: string; txval: Money; iamt: Money }[];
  itc: { reverse_charge: Gstr3bHeads; other: Gstr3bHeads; reversed: Gstr3bHeads; net: Gstr3bHeads };
  payment: {
    status: "paid" | "due";
    entry: { id: UUID; number: string; date: ISODate } | null;
    tax: Gstr3bTax;
    itc_used: Gstr3bTax;
    reverse_charge_cash: Money;
    cash: Money;
    carry_forward?: Gstr3bTax;
    /** Table 6.1: each tax head, what each credit head paid of it, and the cash left. */
    rows?: { head: keyof Gstr3bTax; payable: Money; by: Gstr3bTax; cash: Money }[];
    /** Only while unpaid: the credit the ledger holds at month end. */
    credit_in_books?: Gstr3bTax;
  };
}

/* ------------------------------------------------------------------ organisation and controls */

export interface SodClash {
  rule_id: string;
  name: string;
  risk: "high" | "medium";
  why: string;
  left_label: string;
  left: string[];
  right_label: string;
  right: string[];
  accepted: { id: UUID; mitigation: string; review_by: ISODate; accepted_by: string; overdue: boolean } | null;
}

export interface AccessPerson {
  subject: string;
  id: UUID;
  name: string;
  email: string;
  active: boolean;
  roles: string[];
  scope: string[];
  admin: boolean;
  approves: boolean;
  last_seen: ISODateTime | null;
  conflicts: SodClash[];
  open_conflicts: number;
}

export interface AccessAgent {
  subject: string;
  name: string;
  description: string;
  scope: string[];
  permissions: string[];
  conflicts: SodClash[];
  open_conflicts: number;
}

export interface SodRuleRow {
  id: string;
  name: string;
  risk: "high" | "medium";
  why: string;
  left_label: string;
  left: string[];
  right_label: string;
  right: string[];
  holders: number;
}

export interface AccessReview {
  as_of: ISODate;
  people: AccessPerson[];
  agents: AccessAgent[];
  roles: { key: string; description: string; scope: string[]; members: number; conflicts: string[] }[];
  rules: SodRuleRow[];
  summary: {
    people: number;
    admins: number;
    max_admins: number;
    open_conflicts: number;
    accepted: number;
    overdue_reviews: number;
    review_every_days: number;
    last_change: ISODateTime | null;
  };
}

export interface OrgStructure {
  company: {
    legal_name: string;
    gstin: string | null;
    pan: string | null;
    state_code: string;
    address: string;
    currency: string;
    email: string | null;
    fiscal_year: string;
    fiscal_year_start_month: number;
    pack: string;
    industry: string;
  };
  books: { locked_through: ISODate | null; accounts: number };
  modules: { name: string; on: boolean }[];
  warehouses: { code: string; name: string; address: string; active: boolean }[];
  cost_centres: { code: string; name: string; kind: "cost" | "profit"; parent: string | null; active: boolean }[];
  departments: { name: string; people: number; cost_centre: string }[];
  roles: { key: string; description: string }[];
  approval_rules: number;
  number_series: { key: string; label: string; pattern: string; yearly: boolean; issued: number; last: string | null; next: string }[];
}

export type ControlStatus = "ok" | "attention" | "fail";

export interface KeyControls {
  as_of: ISODate;
  rows: { id: string; area: string; name: string; status: ControlStatus; detail: string; href: string }[];
  ok: number;
  attention: number;
  fail: number;
}
