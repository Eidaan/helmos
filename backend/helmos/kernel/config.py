"""Industry packs and company configuration.

Three layers: code defines behaviour, an industry pack (versioned YAML in ``packs/``)
defines defaults, and each company overrides the pack in the database. The effective
config is the pack deep-merged with the company overrides, validated by these models.
"""

from __future__ import annotations

import copy
import fnmatch
import re
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..config import get_settings
from .expr import compile_expr

Autonomy = Literal["L0", "L1", "L2", "L3", "L4"]
LEVELS: tuple[str, ...] = ("L0", "L1", "L2", "L3", "L4")
PACK_FILES = (
    "pack.yaml",
    "company.yaml",
    "roles.yaml",
    "approvals.yaml",
    "agents.yaml",
    "numbering.yaml",
    "coa.yaml",
    "fields.yaml",
    "gst.yaml",
    "inventory.yaml",
    "manufacturing.yaml",
    "hr.yaml",
    "projects.yaml",
    "purchasing.yaml",
    "assets.yaml",
    "controlling.yaml",
    "controls.yaml",
)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PackInfo(_Strict):
    name: str
    version: str
    description: str = ""
    industry: str = ""


class CompanyInfo(_Strict):
    legal_name: str = "Unnamed company"
    gstin: str | None = None
    state_code: str = Field(default="27", pattern=r"^\d{2}$")
    address: str = ""
    currency: str = "INR"
    fiscal_year_start_month: int = Field(default=4, ge=1, le=12)
    email: str | None = None


class EInvoiceConfig(_Strict):
    """E-invoicing through the Invoice Registration Portal (IRP).

    ``sandbox`` builds the real schema JSON and gives each invoice a simulated IRN, so the flow
    can be tried end to end. ``live`` needs a GSP or IRP connection, which is not built yet.
    """

    enabled: bool = False
    mode: Literal["sandbox", "live"] = "sandbox"
    report_within_days: int | None = Field(default=30, ge=1)  # None: no reporting window
    cancel_within_hours: int = Field(default=24, ge=1)


class EWayBillConfig(_Strict):
    """E-way bills for moving goods (rule 138). ``sandbox`` gives simulated 12-digit numbers."""

    enabled: bool = True
    mode: Literal["sandbox", "live"] = "sandbox"
    # A consignment above this value (tax included) needs an e-way bill before it moves.
    threshold: Decimal = Decimal("50000")
    km_per_day: int = Field(default=200, ge=1)  # 20 for over-dimensional cargo
    cancel_within_hours: int = Field(default=24, ge=1)
    extend_window_hours: int = Field(default=8, ge=0)  # before and after expiry


class GstConfig(_Strict):
    rates: list[Decimal] = Field(default_factory=lambda: [Decimal(x) for x in ("0", "5", "18", "40")])
    round_grand_total: bool = True
    default_rate: Decimal = Decimal("18")
    einvoice: EInvoiceConfig = EInvoiceConfig()
    eway_bill: EWayBillConfig = EWayBillConfig()
    # Inter-state sales to unregistered buyers above this invoice value are reported one by one (B2CL).
    b2cl_threshold: Decimal = Decimal("100000")
    # GSTR-2B lines within this many rupees of the register (taxable and each tax head) count as matched.
    recon_tolerance: Decimal = Decimal("1")
    gstr1_due_day: int = Field(default=11, ge=1, le=28)
    gstr3b_due_day: int = Field(default=20, ge=1, le=28)


class RoleDef(_Strict):
    description: str = ""
    permissions: list[str] = Field(default_factory=list)


class ApprovalRule(_Strict):
    id: str
    command: str
    when: str
    require_roles: list[str]
    count: int = Field(default=1, ge=1, le=5)
    message: str = ""
    protected: bool = False  # guards money or access: loosening it needs a second person
    locked: bool = False  # part of that guard itself: no company can change or remove it

    @field_validator("when")
    @classmethod
    def _parses(cls, v: str) -> str:
        compile_expr(v)
        return v


class AgentActionConfig(_Strict):
    autonomy: Autonomy = "L1"
    max_amount: Decimal | None = None
    min_confidence: float = Field(default=0.8, ge=0, le=1)
    daily_cap: int | None = Field(default=None, ge=0)


class AgentConfig(_Strict):
    enabled: bool = True
    description: str = ""
    permissions: list[str] = Field(default_factory=list)
    actions: dict[str, AgentActionConfig] = Field(default_factory=dict)
    settings: dict[str, Any] = Field(default_factory=dict)


class PromotionBar(_Strict):
    min_eval_score: float
    min_real_cases: int = 0
    max_override_rate: float = 1.0


class Promotion(_Strict):
    L2: PromotionBar = PromotionBar(min_eval_score=0.8)
    L3: PromotionBar = PromotionBar(min_eval_score=0.95, min_real_cases=20, max_override_rate=0.1)
    L4: PromotionBar = PromotionBar(min_eval_score=0.98, min_real_cases=50, max_override_rate=0.05)


class AccountDef(_Strict):
    code: str
    name: str
    type: Literal["asset", "liability", "equity", "income", "expense"]
    parent: str | None = None


class CoaConfig(_Strict):
    accounts: list[AccountDef]
    mapping: dict[str, str]

    @model_validator(mode="after")
    def _mapping_known(self) -> CoaConfig:
        codes = {a.code for a in self.accounts}
        missing = {k: v for k, v in self.mapping.items() if v not in codes}
        if missing:
            raise ValueError(f"coa mapping points to unknown accounts: {missing}")
        return self


INVENTORY_ACCOUNTS = ("inventory", "cogs", "stock_adjustment", "grni", "opening_balance")
MANUFACTURING_ACCOUNTS = ("wip", "conversion_absorbed", "production_variance")


class WarehouseDef(_Strict):
    code: str = Field(pattern=r"^[A-Z0-9][A-Z0-9_-]{0,19}$")
    name: str = Field(min_length=2, max_length=120)
    address: str = ""


class InventoryConfig(_Strict):
    """Stock keeping. Off for companies that sell only services."""

    enabled: bool = False
    valuation: Literal["moving_average", "fifo"] = "moving_average"
    warehouses: list[WarehouseDef] = Field(default_factory=list)
    default_warehouse: str | None = None

    @model_validator(mode="after")
    def _default_known(self) -> InventoryConfig:
        codes = [w.code for w in self.warehouses]
        if len(codes) != len(set(codes)):
            raise ValueError("warehouse codes must be unique")
        if self.default_warehouse and self.default_warehouse not in codes:
            raise ValueError(f"default warehouse {self.default_warehouse} is not in the warehouse list")
        return self


class WorkCentreSeed(_Strict):
    """A machine, line or desk where operations run, with what an hour there costs."""

    code: str = Field(pattern=r"^[A-Z0-9][A-Z0-9_-]{0,19}$")
    name: str
    cost_centre: str | None = None  # whose cost the hours absorb
    hours_per_day: Decimal = Field(default=Decimal("8"), gt=0, le=24)
    days_per_week: int = Field(default=6, ge=1, le=7)
    labour_rate: Decimal = Field(default=Decimal("0"), ge=0)  # rupees an hour
    overhead_rate: Decimal = Field(default=Decimal("0"), ge=0)  # rupees an hour


class ManufacturingConfig(_Strict):
    """Making goods from components with bills of materials and work orders. Needs inventory."""

    enabled: bool = False
    work_centres: list[WorkCentreSeed] = Field(default_factory=list)  # created when manufacturing starts
    materials_warehouse: str | None = None  # where components are issued from by default
    finished_warehouse: str | None = None  # where finished goods are received by default
    backflush: bool = True  # completing a work order issues whatever its output still needs
    over_issue_pct: Decimal = Field(default=Decimal("10"), ge=0, le=100)  # issue above the BOM, as a share


HR_ACCOUNTS = (
    "salaries",
    "employer_contributions",
    "salary_payable",
    "pf_payable",
    "esi_payable",
    "pt_payable",
    "tds_salary_payable",
    "employee_advances",
    "gratuity",
)


class PfConfig(_Strict):
    """Provident fund (EPF Act). Rates are shares of the PF wage (basic, capped when asked)."""

    enabled: bool = True
    employee_pct: Decimal = Decimal("12")
    employer_pct: Decimal = Decimal("12")  # of which EPS below goes to the pension scheme
    eps_pct: Decimal = Decimal("8.33")
    wage_ceiling: Decimal = Decimal("15000")
    cap_at_ceiling: bool = True  # contribute on the ceiling, not the full basic, above it
    admin_pct: Decimal = Decimal("0.5")
    edli_pct: Decimal = Decimal("0.5")


class EsiConfig(_Strict):
    """Employees' State Insurance, for people earning up to the gross limit."""

    enabled: bool = True
    employee_pct: Decimal = Decimal("0.75")
    employer_pct: Decimal = Decimal("3.25")
    gross_limit: Decimal = Decimal("21000")


class PtSlab(_Strict):
    upto: Decimal | None = None  # monthly gross up to and including this; None for the top slab
    amount: Decimal = Decimal("0")
    february: Decimal | None = None  # a different amount in February, where the state asks for it


class PtState(_Strict):
    slabs: list[PtSlab]
    women: list[PtSlab] | None = None  # some states exempt women below a higher threshold


class TaxSlab(_Strict):
    upto: Decimal | None = None
    rate: Decimal


class TdsConfig(_Strict):
    """Tax deducted from salary, projected over the year (new regime by default)."""

    enabled: bool = True
    standard_deduction: Decimal = Decimal("75000")
    slabs: list[TaxSlab] = Field(default_factory=list)
    rebate_upto: Decimal = Decimal("1200000")  # no tax up to this taxable income, with marginal relief
    cess_pct: Decimal = Decimal("4")


class LeavePolicy(_Strict):
    label: str
    days_per_year: Decimal = Field(default=Decimal("0"), ge=0, le=365)
    paid: bool = True


class HrConfig(_Strict):
    """People, salaries, leave and monthly payroll with PF, ESI, professional tax and TDS."""

    enabled: bool = False
    pay_day: int = Field(default=7, ge=1, le=28)  # salaries for a month are paid on this day of the next
    pf: PfConfig = PfConfig()
    esi: EsiConfig = EsiConfig()
    professional_tax: dict[str, PtState] = Field(default_factory=dict)  # by GST state code
    tds: TdsConfig = TdsConfig()
    leave: dict[str, LeavePolicy] = Field(default_factory=dict)


PROJECT_ACCOUNTS = ("project_expenses",)


class ProjectsConfig(_Strict):
    """Client projects: teams, timesheets, milestones, expenses, billing and profitability.

    Labour cost is the person's monthly salary plus the employer's PF and ESI, spread over
    ``hours_per_day`` times ``days_per_month`` hours. It is pay data, so only people who can
    see pay see costs and margins."""

    enabled: bool = False
    hours_per_day: Decimal = Field(default=Decimal("8"), gt=0, le=24)
    days_per_month: Decimal = Field(default=Decimal("22"), gt=0, le=31)
    max_hours_per_day: Decimal = Field(default=Decimal("16"), gt=0, le=24)  # one person, all projects
    lock_after_days: int = Field(default=45, ge=1, le=366)  # time older than this cannot be logged
    billing_sku: str | None = None  # the service item invoices use when a project names none


PURCHASING_ACCOUNTS = ("payable", "purchases", "price_variance", "tds_payable", "rcm_payable", "gst_not_claimable")


class TdsSection(_Strict):
    """One section of tax deducted at source on payments to suppliers.

    ``single`` is the limit for one bill and ``annual`` the limit for a supplier's bills in a
    financial year; crossing either makes the tax due. With ``excess_only`` (purchase of
    goods) the tax is due only on the part of the year's purchases above ``annual``."""

    label: str
    rate: Decimal = Field(ge=0, le=100)
    rate_individual: Decimal | None = Field(default=None, ge=0, le=100)  # PAN of a person or HUF
    single: Decimal | None = Field(default=None, ge=0)
    annual: Decimal | None = Field(default=None, ge=0)
    excess_only: bool = False
    enabled: bool = True


class PurchasingConfig(_Strict):
    """Suppliers, purchase orders, goods receipts, supplier bills with three-way match,
    TDS on bills, supplier payments and MSME payment limits."""

    enabled: bool = False
    price_tolerance_pct: Decimal = Field(default=Decimal("2"), ge=0, le=100)  # bill rate vs order rate
    qty_tolerance_pct: Decimal = Field(default=Decimal("0"), ge=0, le=100)  # receipt above the order
    msme_max_days: int = Field(default=45, ge=1, le=365)  # MSMED Act: pay registered micro and small units in time
    bank_cooling_days: int = Field(default=30, ge=0, le=365)  # payments soon after a bank change need a second look
    no_pan_rate: Decimal = Field(default=Decimal("20"), ge=0, le=100)
    tds: dict[str, TdsSection] = Field(default_factory=dict)
    tds_due_day: int = Field(default=7, ge=1, le=28)  # deposit by this day of the next month (March: 30 April)


ASSET_ACCOUNTS = ("asset_clearing", "depreciation", "asset_disposal_gain", "asset_disposal_loss")


class AssetClass(_Strict):
    """A class of fixed assets: where its cost and depreciation sit in the books and how it
    wears out. Useful lives follow Schedule II of the Companies Act, 2013 by default; the
    written-down-value rate is the one that reaches the residual value over the same life."""

    label: str
    asset_account: str
    depreciation_account: str  # accumulated depreciation, shown against the asset account
    method: Literal["slm", "wdv"] = "slm"
    life_years: Decimal = Field(gt=0, le=100)
    wdv_rate: Decimal = Field(default=Decimal("0"), ge=0, le=100)  # percent a year, on the opening book value
    residual_pct: Decimal = Field(default=Decimal("5"), ge=0, le=100)


class AssetsConfig(_Strict):
    """The fixed asset register: classes, monthly depreciation, capitalisation and disposal."""

    enabled: bool = False
    capitalise_above: Decimal = Field(default=Decimal("5000"), ge=0)  # cheaper items are usually expensed
    classes: dict[str, AssetClass] = Field(default_factory=dict)


class CostCentreSeed(_Strict):
    code: str = Field(pattern=r"^[A-Z0-9]{2,12}$")
    name: str
    kind: Literal["cost", "profit"] = "cost"
    parent: str | None = None


class ControllingConfig(_Strict):
    """Cost centres on income and expense lines, and yearly budgets checked against actuals."""

    enabled: bool = False
    cost_centres: list[CostCentreSeed] = Field(default_factory=list)  # created when the company starts
    warn_at_pct: Decimal = Field(default=Decimal("90"), ge=0, le=1000)  # budget use that earns a warning


class SodRule(_Strict):
    """Two sets of commands one person should not hold together (segregation of duties)."""

    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,40}$")
    name: str
    risk: Literal["high", "medium"] = "high"
    why: str = ""
    left_label: str
    left: list[str] = Field(min_length=1)
    right_label: str
    right: list[str] = Field(min_length=1)


class ControlsConfig(_Strict):
    """Access controls: duties that clash, and how often access is reviewed."""

    sod: list[SodRule] = Field(default_factory=list)
    review_every_days: int = Field(default=90, ge=7, le=366)
    max_admins: int = Field(default=2, ge=1, le=20)


class CompanyConfig(_Strict):
    pack: PackInfo
    company: CompanyInfo = CompanyInfo()
    gst: GstConfig = GstConfig()
    roles: dict[str, RoleDef]
    approvals: list[ApprovalRule] = Field(default_factory=list)
    agents: dict[str, AgentConfig] = Field(default_factory=dict)
    promotion: Promotion = Promotion()
    numbering: dict[str, str]
    coa: CoaConfig
    fields: dict[str, dict[str, Any]] = Field(default_factory=dict)
    inventory: InventoryConfig = InventoryConfig()
    manufacturing: ManufacturingConfig = ManufacturingConfig()
    hr: HrConfig = HrConfig()
    projects: ProjectsConfig = ProjectsConfig()
    purchasing: PurchasingConfig = PurchasingConfig()
    assets: AssetsConfig = AssetsConfig()
    controlling: ControllingConfig = ControllingConfig()
    controls: ControlsConfig = ControlsConfig()

    @model_validator(mode="after")
    def _inventory_accounts(self) -> CompanyConfig:
        if self.inventory.enabled:
            missing = [k for k in INVENTORY_ACCOUNTS if k not in self.coa.mapping]
            if missing:
                raise ValueError(f"inventory is on but the chart of accounts maps no account for: {missing}")
        m = self.manufacturing
        if m.enabled:
            if not self.inventory.enabled:
                raise ValueError("manufacturing needs inventory switched on")
            missing = [k for k in MANUFACTURING_ACCOUNTS if k not in self.coa.mapping]
            if missing:
                raise ValueError(f"manufacturing is on but the chart of accounts maps no account for: {missing}")
            codes = {w.code for w in self.inventory.warehouses}
            for label, code in (("materials", m.materials_warehouse), ("finished", m.finished_warehouse)):
                if code and code not in codes:
                    raise ValueError(f"the {label} warehouse {code} is not in the warehouse list")
        if self.hr.enabled:
            missing = [k for k in HR_ACCOUNTS if k not in self.coa.mapping]
            if missing:
                raise ValueError(f"payroll is on but the chart of accounts maps no account for: {missing}")
            if "unpaid" in self.hr.leave and self.hr.leave["unpaid"].paid:
                raise ValueError("unpaid leave cannot be paid")
        if self.projects.enabled:
            if not self.hr.enabled:
                raise ValueError("projects need HR switched on: teams and timesheets are kept against employees")
            missing = [k for k in PROJECT_ACCOUNTS if k not in self.coa.mapping]
            if missing:
                raise ValueError(f"projects are on but the chart of accounts maps no account for: {missing}")
        if self.purchasing.enabled:
            missing = [k for k in PURCHASING_ACCOUNTS if k not in self.coa.mapping]
            if missing:
                raise ValueError(f"purchasing is on but the chart of accounts maps no account for: {missing}")
        if self.assets.enabled:
            missing = [k for k in ASSET_ACCOUNTS if k not in self.coa.mapping]
            if missing:
                raise ValueError(f"fixed assets are on but the chart of accounts maps no account for: {missing}")
            codes = {a.code for a in self.coa.accounts}
            for key, cls in self.assets.classes.items():
                for acc in (cls.asset_account, cls.depreciation_account):
                    if acc not in codes:
                        raise ValueError(f"asset class {key} uses account {acc}, which is not in the chart")
                if cls.method == "wdv" and cls.wdv_rate <= 0:
                    raise ValueError(f"asset class {key} is written-down value but has no rate")
        seen: set[str] = set()
        for cc in self.controlling.cost_centres:
            if cc.code in seen:
                raise ValueError(f"cost centre {cc.code} is listed twice")
            if cc.parent and cc.parent not in seen:
                raise ValueError(f"cost centre {cc.code} names parent {cc.parent}, which must be listed before it")
            seen.add(cc.code)
        return self

    @field_validator("numbering")
    @classmethod
    def _patterns(cls, v: dict[str, str]) -> dict[str, str]:
        for key, pat in v.items():
            if "{seq" not in pat:
                raise ValueError(f"numbering pattern for {key} needs a {{seq}} placeholder")
        return v

    def role_permissions(self, roles: list[str]) -> list[str]:
        perms: list[str] = []
        for r in roles:
            if r in self.roles:
                perms.extend(self.roles[r].permissions)
        return perms

    def rules_for(self, command: str) -> list[ApprovalRule]:
        return [r for r in self.approvals if fnmatch.fnmatchcase(command, r.command)]

    def account(self, key: str) -> str:
        return self.coa.mapping[key]


def deep_merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    """Merge ``over`` into a copy of ``base``. Dicts merge, everything else replaces."""
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


_PACK_NAME = re.compile(r"^[a-z][a-z0-9_-]{1,62}$")


def pack_dir(name: str, root: Path | None = None) -> Path:
    if not _PACK_NAME.match(name):
        raise ValueError(f"invalid pack name {name!r}")
    d = (root or get_settings().packs_dir) / name
    if not d.is_dir():
        raise FileNotFoundError(f"industry pack {name!r} not found in {d.parent}")
    return d


@lru_cache(maxsize=32)
def load_pack_raw(name: str, root: str | None = None) -> dict[str, Any]:
    d = pack_dir(name, Path(root) if root else None)
    raw: dict[str, Any] = {}
    for fname in PACK_FILES:
        f = d / fname
        if f.exists():
            data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
            if not isinstance(data, dict):
                raise ValueError(f"{f} must hold a mapping")
            raw = deep_merge(raw, data)
    return raw


def list_packs(root: Path | None = None) -> list[PackInfo]:
    base = root or get_settings().packs_dir
    out = []
    for d in sorted(p for p in base.iterdir() if p.is_dir()):
        info = d / "pack.yaml"
        if info.exists():
            out.append(PackInfo.model_validate((yaml.safe_load(info.read_text()) or {})["pack"]))
    return out


def effective_config(pack: str, overrides: dict[str, Any] | None = None) -> CompanyConfig:
    raw = load_pack_raw(pack)
    merged = deep_merge(raw, overrides or {})
    # A company's own approval matrix replaces the pack's as a whole. The locked rules stay, also
    # for a matrix saved before they existed, and the pack alone says which rules are protected.
    base = {r["id"]: r for r in raw.get("approvals", [])}
    own = [r for r in merged.get("approvals", []) if not (base.get(r.get("id")) or {}).get("locked")]
    merged["approvals"] = [
        {**r, "protected": bool((base.get(r.get("id")) or {}).get("protected")), "locked": False} for r in own
    ] + [r for r in base.values() if r.get("locked")]
    return CompanyConfig.model_validate(merged)


def loosened(before: CompanyConfig, after: CompanyConfig) -> list[str]:
    """What a settings change would weaken among the guards on payments and access: a protected
    rule removed or changed (asking for more approvals is fine), the hold after a supplier's bank
    change shortened, or the roles themselves rewritten."""
    now = {r.id: r for r in after.approvals}
    out = []
    for r in before.approvals:
        if not r.protected:
            continue
        n = now.get(r.id)
        same = n is not None and (n.command, n.when, set(n.require_roles)) == (r.command, r.when, set(r.require_roles))
        if not same or (n is not None and n.count < r.count):
            out.append(r.id)
    if after.purchasing.bank_cooling_days < before.purchasing.bank_cooling_days:
        out.append("bank_cooling_days")
    if after.roles != before.roles:
        out.append("roles")
    return out
