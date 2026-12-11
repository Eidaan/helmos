"""Turn a paragraph about a company into a setup plan.

This is the rules planner behind the Setup agent. It reads plain words (industry, places,
turnover, GSTIN, who approves what) and returns a pack plus config overrides, with a reason
and the quoted words behind every choice, and a list of questions it could not answer.
Nothing is applied here; ``setup.apply`` does that once a person has looked at the plan.

The e-invoicing limit follows the public GST rule: businesses whose aggregate turnover in
any year since 2017-18 crossed Rs 5 crore must report B2B invoices to the IRP.
"""

from __future__ import annotations

import copy
import re
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from ...kernel.config import deep_merge, load_pack_raw
from ..o2c.gst import GSTIN_RE, STATE_CODES, valid_gstin

EINVOICE_LIMIT = Decimal("50000000")  # Rs 5 crore
PACKS = ("trading", "retail", "manufacturing", "services")

_WORDS = {
    "manufacturing": {
        2: (
            "manufacturer",
            "manufacturers",
            "manufacturing",
            "manufacture",
            "manufactures",
            "factory",
            "factories",
            "fabrication",
            "assembly line",
            "production unit",
            "shop floor",
            "mill",
            "mills",
        ),
        1: ("raw material", "raw materials", "components", "machines", "machining", "production", "job work"),
    },
    "retail": {
        2: (
            "retail",
            "retailer",
            "shop",
            "shops",
            "store",
            "stores",
            "outlet",
            "outlets",
            "showroom",
            "showrooms",
            "supermarket",
            "kirana",
            "pharmacy",
            "pharmacies",
            "chemist",
            "boutique",
            "walk-in",
            "walk in",
        ),
        1: ("counter", "consumers", "footfall", "pos", "billing counter", "franchise"),
    },
    "services": {
        2: (
            "agency",
            "consultancy",
            "consulting",
            "consultants",
            "saas",
            "software",
            "retainer",
            "retainers",
            "studio",
            "professional services",
            "it services",
            "billable",
        ),
        1: ("services", "clients", "design", "marketing", "projects", "hours", "subscription", "firm"),
    },
    "trading": {
        2: (
            "distributor",
            "distributors",
            "distribution",
            "wholesale",
            "wholesaler",
            "wholesalers",
            "stockist",
            "stockists",
            "dealer",
            "dealers",
            "trading",
            "trader",
            "traders",
        ),
        1: (
            "warehouse",
            "warehouses",
            "godown",
            "godowns",
            "b2b",
            "bulk",
            "supply",
            "supplies",
            "import",
            "export",
            "retailers",
        ),
    },
}

_CITIES = {
    "mumbai": "27",
    "pune": "27",
    "thane": "27",
    "nagpur": "27",
    "nashik": "27",
    "bhiwandi": "27",
    "aurangabad": "27",
    "kolhapur": "27",
    "navi mumbai": "27",
    "bengaluru": "29",
    "bangalore": "29",
    "mysuru": "29",
    "mysore": "29",
    "mangaluru": "29",
    "hubballi": "29",
    "chennai": "33",
    "coimbatore": "33",
    "madurai": "33",
    "tiruppur": "33",
    "hyderabad": "36",
    "warangal": "36",
    "ahmedabad": "24",
    "surat": "24",
    "vadodara": "24",
    "rajkot": "24",
    "delhi": "07",
    "new delhi": "07",
    "noida": "09",
    "lucknow": "09",
    "kanpur": "09",
    "ghaziabad": "09",
    "agra": "09",
    "varanasi": "09",
    "gurugram": "06",
    "gurgaon": "06",
    "faridabad": "06",
    "kolkata": "19",
    "howrah": "19",
    "siliguri": "19",
    "jaipur": "08",
    "jodhpur": "08",
    "udaipur": "08",
    "kochi": "32",
    "cochin": "32",
    "thiruvananthapuram": "32",
    "kozhikode": "32",
    "indore": "23",
    "bhopal": "23",
    "chandigarh": "04",
    "panaji": "30",
    "guwahati": "18",
    "bhubaneswar": "21",
    "patna": "10",
    "visakhapatnam": "37",
    "vijayawada": "37",
    "ludhiana": "03",
    "amritsar": "03",
    "dehradun": "05",
    "ranchi": "20",
    "raipur": "22",
}
_STATES = {v.lower(): k for k, v in STATE_CODES.items() if k != "97"} | {"goa": "30", "bengal": "19"}

_NUMBERS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "a": 1,
    "an": 1,
    "single": 1,
}
_UNITS = {
    "crore": Decimal("10000000"),
    "crores": Decimal("10000000"),
    "cr": Decimal("10000000"),
    "lakh": Decimal("100000"),
    "lakhs": Decimal("100000"),
    "lac": Decimal("100000"),
    "lacs": Decimal("100000"),
    "l": Decimal("100000"),
    "k": Decimal("1000"),
    "thousand": Decimal("1000"),
    "million": Decimal("1000000"),
    "mn": Decimal("1000000"),
}
_AMOUNT = r"(?:rs\.?|inr|₹)?\s*(\d[\d,]*(?:\.\d+)?)\s*(crores?|cr|lakhs?|lacs?|l|k|thousand|million|mn)?\b"

_SUFFIX = (
    r"(?:Private Limited|Pvt\.? Ltd\.?|Pvt\.? Limited|Limited|Ltd\.?|LLP|& Co\.?|and Co\.?|Enterprises|"
    r"Traders|Trading Co\.?|Industries|Stores|Mart|Studios?|Labs|Solutions|Services|Distributors|Agencies)"
)
_NAME = re.compile(r"((?:[A-Z][\w&.'-]*\s+){0,5}?[A-Z][\w&.'-]*(?:\s+" + _SUFFIX + r")+)(?=[\s,.;:)]|$)")
_ROLE_NAMES = {"admin": "an administrator", "finance_head": "a finance head", "sales_manager": "a sales manager"}
_LEAD_WORDS = {"we", "our", "i", "the", "this", "my", "at", "in", "hi", "hello"}


@dataclass
class Choice:
    key: str
    label: str
    value: Any
    reason: str
    evidence: str | None = None
    confidence: float = 0.9


@dataclass
class SetupPlan:
    pack: str
    overrides: dict[str, Any]
    choices: list[Choice] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)
    confidence: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "pack": self.pack,
            "overrides": self.overrides,
            "choices": [asdict(c) for c in self.choices],
            "questions": self.questions,
            "confidence": round(self.confidence, 3),
        }


def parse_amount(number: str, unit: str | None) -> Decimal | None:
    try:
        v = Decimal(number.replace(",", ""))
    except InvalidOperation:
        return None
    return v * _UNITS.get((unit or "").lower(), Decimal(1))


def inr(v: Decimal) -> str:
    """Rs 12 crore, Rs 3 lakh or Rs 75,000, the way people say it."""
    if v >= Decimal("10000000"):
        return f"Rs {_trim(v / Decimal('10000000'))} crore"
    if v >= Decimal("100000"):
        return f"Rs {_trim(v / Decimal('100000'))} lakh"
    return f"Rs {int(v):,}"


def _trim(d: Decimal) -> str:
    s = f"{d:.2f}".rstrip("0").rstrip(".")
    return s


def _sentences(text: str) -> list[tuple[int, int]]:
    out, start = [], 0
    for m in re.finditer(r"[.!?;\n]+(?=\s|$)", text):
        out.append((start, m.end()))
        start = m.end()
    if start < len(text):
        out.append((start, len(text)))
    return out


class _Text:
    def __init__(self, raw: str) -> None:
        self.raw = re.sub(r"[ \t]+", " ", raw.replace("\r", "")).strip()
        self.low = self.raw.lower()
        self.spans = _sentences(self.raw)

    def quote(self, pos: int) -> str:
        for a, b in self.spans:
            if a <= pos < b:
                s = self.raw[a:b].strip().rstrip(".;")
                return s if len(s) <= 180 else s[:177].rsplit(" ", 1)[0] + "..."
        return ""

    def sentence_of(self, pos: int) -> str:
        for a, b in self.spans:
            if a <= pos < b:
                return self.low[a:b]
        return ""

    def find(self, words: tuple[str, ...]) -> list[tuple[str, int]]:
        hits = []
        for w in words:
            for m in re.finditer(r"(?<![\w-])" + re.escape(w) + r"(?![\w-])", self.low):
                hits.append((w, m.start()))
        return sorted(hits, key=lambda h: h[1])


def _set(d: dict[str, Any], dotted: str, value: Any) -> None:
    keys = dotted.split(".")
    for k in keys[:-1]:
        d = d.setdefault(k, {})
    d[keys[-1]] = value


def _site_name(place: str, noun: str) -> str:
    if m := re.match(r"^(.*) (\d+)$", place):
        return f"{m.group(1)} {noun} {m.group(2)}"
    return f"{place} {noun}"


def _code(place: str, taken: set[str]) -> str:
    base = re.sub(r"[^A-Z0-9]", "", place.upper())[:12] or "SITE"
    code, n = base, 2
    while code in taken:
        code, n = f"{base[:10]}{n}", n + 1
    taken.add(code)
    return code


class _Planner:
    def __init__(self, text: str, current_pack: str | None) -> None:
        self.t = _Text(text)
        self.current_pack = current_pack
        self.over: dict[str, Any] = {}
        self.choices: list[Choice] = []
        self.questions: list[str] = []

    def choose(
        self,
        key: str,
        label: str,
        value: Any,
        reason: str,
        pos: int | None = None,
        conf: float = 0.9,
        set_key: str | None = None,
    ) -> None:
        if set_key != "":
            _set(self.over, set_key or key, value)
        self.choices.append(Choice(key, label, value, reason, self.t.quote(pos) if pos is not None else None, conf))

    # ---------------------------------------------------------------- industry

    def pack(self) -> str:
        scores: dict[str, float] = {}
        first: dict[str, int] = {}
        for pack, groups in _WORDS.items():
            for weight, words in groups.items():
                for _, pos in self.t.find(words):
                    scores[pack] = scores.get(pack, 0) + weight
                    first.setdefault(pack, pos)
                    if weight == 2:
                        first[pack] = min(first[pack], pos)
        if not scores:
            pack = self.current_pack or "trading"
            self.questions.append(
                "What does the company sell, and to whom? I could not tell trading, retail, manufacturing or "
                "services apart, "
                f"so I kept the {pack} pack."
            )
            self.choices.append(
                Choice("pack", "Industry pack", pack, "Nothing in the description names the trade", None, 0.3)
            )
            return pack
        order = sorted(scores, key=lambda p: (-scores[p], PACKS.index(p)))
        pack = order[0]
        total = sum(scores.values())
        conf = round(min(0.97, 0.5 + 0.5 * scores[pack] / total), 2)
        runner = f"; {order[1]} came second" if len(order) > 1 and scores[order[1]] >= scores[pack] * 0.6 else ""
        labels = {
            "trading": "goods bought and sold in bulk",
            "retail": "shops selling to walk-in buyers",
            "manufacturing": "a company that makes the goods it sells",
            "services": "billing clients for work done",
        }
        self.choices.append(
            Choice(
                "pack",
                "Industry pack",
                pack,
                f"The description reads as {labels[pack]}{runner}",
                self.t.quote(first[pack]),
                conf,
            )
        )
        if conf < 0.7:
            self.questions.append(f"Is this mainly a {pack} business? The words point more than one way.")
        return pack

    # ---------------------------------------------------------------- identity

    def identity(self) -> str | None:
        name = None
        for m in _NAME.finditer(self.t.raw):
            words = m.group(1).split()
            while words and words[0].lower() in _LEAD_WORDS:
                words = words[1:]
            if len(words) >= 2:
                name = " ".join(words)
                self.choose("company.legal_name", "Legal name", name, "Named in the description", m.start(1), 0.85)
                break
        if name is None:
            self.questions.append("What is the company's legal name, as on the GST certificate?")

        gstin = None
        for m in re.finditer(r"\b[0-9]{2}[A-Za-z]{5}[0-9]{4}[A-Za-z][1-9A-Za-z][Zz][0-9A-Za-z]\b", self.t.raw):
            g = m.group(0).upper()
            if GSTIN_RE.match(g) and valid_gstin(g):
                gstin = g
                self.choose(
                    "company.gstin",
                    "GSTIN",
                    g,
                    f"Given in the description; state {STATE_CODES[g[:2]]}",
                    m.start(),
                    0.99,
                )
                self.choose(
                    "company.state_code",
                    "Home state",
                    g[:2],
                    "Taken from the first two digits of the GSTIN",
                    m.start(),
                    0.99,
                )
                break
            self.questions.append(f"The GSTIN {g} fails its check digit. Could you send it again?")
        if gstin is None:
            self.state_from_places()
            if not any("GSTIN" in q for q in self.questions):
                self.questions.append("What is the GSTIN? Invoices, e-invoices and returns need it.")

        if m := re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", self.t.raw):
            self.choose(
                "company.email", "Company email", m.group(0).lower(), "Given in the description", m.start(), 0.95
            )
        if m := re.search(r"\b[1-9]\d{2}\s?\d{3}\b", self.t.raw):
            pin_sentence = self.t.quote(m.start())
            if re.search(r"(address|road|street|lane|nagar|marg|floor|plot|unit|sector|pin)", pin_sentence.lower()):
                self.choose(
                    "company.address", "Registered address", pin_sentence, "Address with PIN code given", m.start(), 0.8
                )
                return gstin
        self.questions.append("What is the registered address with PIN code? E-invoices need it.")
        return gstin

    def state_from_places(self) -> None:
        best: tuple[int, str, int] | None = None  # (priority, code, pos)
        for place, code in sorted({**_CITIES, **_STATES}.items(), key=lambda kv: -len(kv[0])):
            for m in re.finditer(r"(?<![\w-])" + re.escape(place) + r"(?![\w-])", self.t.low):
                before = self.t.low[max(0, m.start() - 40) : m.start()]
                prio = (
                    0
                    if re.search(r"(based|registered|head ?office|headquartered|hq|located|from)\b[^.]*$", before)
                    else 1
                )
                cand = (prio, code, m.start())
                if best is None or cand[0] < best[0] or (cand[0] == best[0] and cand[2] < best[2]):
                    best = cand
        if best is None:
            self.questions.append("Which state is the company registered in?")
            return
        _, code, pos = best
        self.choose(
            "company.state_code",
            "Home state",
            code,
            f"{STATE_CODES[code]} is where the description places the business; the GSTIN will confirm it",
            pos,
            0.75,
        )

    # ---------------------------------------------------------------- money and tax

    def turnover(self, pack: str) -> None:
        found: tuple[Decimal, int] | None = None
        for m in re.finditer(_AMOUNT, self.t.low):
            if not m.group(2):
                continue
            s = self.t.sentence_of(m.start())
            if re.search(
                r"turnover|revenue|sales of|sell (?:about|around|over)|annual|a year|per year|per annum|"
                r"yearly|business of",
                s,
            ) and not re.search(
                r"approv|sign|above|over rs|more than",
                s[max(0, m.start() - self._start(m.start()) - 30) : m.start() - self._start(m.start())],
            ):
                v = parse_amount(m.group(1), m.group(2))
                if v is not None and v >= 100000:
                    found = (v, m.start())
                    break
        current = bool(load_pack_raw(pack).get("gst", {}).get("einvoice", {}).get("enabled", False))
        if found is None:
            self.questions.append(
                "What was the turnover last year? E-invoicing is required once it has crossed Rs 5 crore."
            )
            return
        v, pos = found
        need = v > EINVOICE_LIMIT
        reason = (
            f"Turnover of {inr(v)} is above the Rs 5 crore e-invoicing limit, so B2B invoices go to the IRP"
            if need
            else f"Turnover of {inr(v)} is under the Rs 5 crore e-invoicing limit"
        )
        self.choose(
            "gst.einvoice.enabled", "E-invoicing", need, reason, pos, 0.9, set_key=None if need != current else ""
        )

    def _start(self, pos: int) -> int:
        for a, b in self.t.spans:
            if a <= pos < b:
                return a
        return 0

    def fiscal_year(self) -> None:
        if m := re.search(r"calendar year|january to december|jan(?:uary)?\s*-\s*dec(?:ember)?", self.t.low):
            self.choose(
                "company.fiscal_year_start_month", "Financial year", 1, "Books run January to December", m.start(), 0.9
            )

    # ---------------------------------------------------------------- stock

    def stock(self, pack: str) -> None:
        cfg = load_pack_raw(pack).get("inventory", {})
        if not cfg.get("enabled"):
            if hits := self.t.find(("stock", "inventory", "warehouse", "godown", "goods")):
                self.choose(
                    "inventory.enabled",
                    "Stock keeping",
                    True,
                    "The description talks about holding goods",
                    hits[0][1],
                    0.7,
                )
                self.questions.append("Stock keeping is off in the services pack. Should it stay on?")
            return
        noun = "store" if pack == "retail" else "warehouse"
        places, pos = self._sites()
        if places:
            taken: set[str] = set()
            whs = [{"code": _code(p, taken), "name": _site_name(p, noun)} for p in places]
            self.choose(
                "inventory.warehouses",
                "Stock locations",
                whs,
                f"{len(whs)} {noun}{'s' if len(whs) > 1 else ''} named in the description",
                pos,
                0.85,
            )
            self.choose(
                "inventory.default_warehouse",
                "Default location",
                whs[0]["code"],
                f"The first {noun} mentioned",
                pos,
                0.7,
            )
            if pack == "manufacturing":
                for key, label in (
                    ("materials_warehouse", "Materials issued from"),
                    ("finished_warehouse", "Goods made into"),
                ):
                    self.choose(
                        f"manufacturing.{key}",
                        label,
                        whs[0]["code"],
                        f"The pack's stores and finished-goods locations give way to the {noun}s named",
                        pos,
                        0.6,
                    )
        if m := re.search(r"\bfifo\b|first in,? first out", self.t.low):
            self.choose(
                "inventory.valuation", "Stock valuation", "fifo", "Stock is valued first in, first out", m.start(), 0.9
            )
        elif m := re.search(r"(weighted )?average cost", self.t.low):
            self.choose(
                "inventory.valuation",
                "Stock valuation",
                "moving_average",
                "Stock is valued at average cost",
                m.start(),
                0.9,
            )

        hits = self.t.find(
            (
                "expiry",
                "expiries",
                "expire",
                "expires",
                "batch",
                "batches",
                "perishable",
                "shelf life",
                "best before",
                "medicines",
                "pharma",
            )
        )
        if hits:
            self.choose(
                "agents.expiry_watcher.enabled",
                "Expiry watcher",
                True,
                "Goods carry batches or expiry dates",
                hits[0][1],
                0.85,
            )
            self.choose(
                "fields.item.properties.batch_tracked",
                "Batch field on items",
                {"type": "boolean"},
                "Needed to mark which items are tracked by batch",
                hits[0][1],
                0.8,
            )
        elif load_pack_raw(pack).get("agents", {}).get("expiry_watcher", {}).get("enabled", True):
            self.choose(
                "agents.expiry_watcher.enabled",
                "Expiry watcher",
                False,
                "Nothing in the description mentions batches or expiry dates",
                None,
                0.6,
            )

    def _sites(self) -> tuple[list[str], int | None]:
        noun = r"((?i:stores?|shops?|outlets?|showrooms?|warehouses?|godowns?|branch(?:es)?|depots?))"
        place = r"[A-Z][a-zA-Z]+(?: [A-Z][a-zA-Z]+)?"
        lst = rf"({place}(?:\s*,\s*{place})*(?:,?\s+and\s+{place})?)"
        count = rf"(?:\b(\d+|{'|'.join(_NUMBERS)})\s+(?:[a-z-]+\s+){{0,2}})?"
        places: list[str] = []
        pos, wanted = None, 0
        for m in re.finditer(rf"{count}\b{noun}\s+(?:in|at|across)\s+{lst}", self.t.raw):
            pos = m.start() if pos is None else pos
            if m.group(1):
                c = m.group(1).lower()
                wanted += int(c) if c.isdigit() else _NUMBERS.get(c, 0)
            for p in re.split(r"\s*,\s*|,?\s+and\s+", m.group(3)):
                p = p.strip()
                if p and p not in places and p.lower() not in _LEAD_WORDS:
                    places.append(p)
        if places and wanted > len(places):
            if len(places) == 1 and wanted <= 20:
                return [f"{places[0]} {i}" for i in range(1, wanted + 1)], pos
            self.questions.append(f"Which towns are the {wanted} locations in? I set up the ones named.")
        if not places:
            for m in re.finditer(rf"\b(\d+|{'|'.join(_NUMBERS)})\s+(?:[a-z-]+\s+){{0,2}}{noun}\b", self.t.low):
                n = int(m.group(1)) if m.group(1).isdigit() else _NUMBERS[m.group(1)]
                if 1 < n <= 50:
                    self.questions.append(f"Which towns are the {n} {m.group(2)} in? I set up one location for now.")
                    return [], m.start()
        return places, pos

    # ---------------------------------------------------------------- making

    def making(self, pack: str) -> None:
        """A trader or shop that assembles kits or hampers from its own stock gets work orders."""
        raw = load_pack_raw(pack)
        if pack == "manufacturing" or raw.get("manufacturing", {}).get("enabled"):
            return
        stocked = raw.get("inventory", {}).get("enabled") or self.over.get("inventory", {}).get("enabled")
        hits = self.t.find(
            (
                "assemble",
                "assembles",
                "assembling",
                "kits",
                "kitting",
                "hampers",
                "gift boxes",
                "combo packs",
                "bill of materials",
                "bom",
                "repack",
                "repacks",
                "repacking",
            )
        )
        if not hits or not stocked:
            return
        pos = hits[0][1]
        self.choose(
            "manufacturing.enabled", "Work orders", True, "Goods are put together from stock before they are sold", pos
        )
        self.choose(
            "agents.production_planner.enabled",
            "Production planner",
            True,
            "It drafts work orders for orders that stock cannot cover",
            pos,
            0.8,
        )

    # ---------------------------------------------------------------- people

    def people(self, pack: str) -> None:
        """Payroll is on in every pack; a one-person business, or one whose payroll is run
        elsewhere, does without it (and so without projects, which cost time from salaries)."""
        alone = self.t.find(
            (
                "no employees",
                "no staff",
                "no salaried staff",
                "no one on payroll",
                "nobody on payroll",
                "just me",
                "only me",
                "one-person",
                "one person business",
            )
        )
        outside = re.search(
            r"payroll (?:is |gets )?(?:outsourced|handled by|run by|done by|processed by)|"
            r"(?:outsource|outsourced) (?:our |the )?payroll",
            self.t.low,
        )
        if not alone and not outside:
            return
        pos = alone[0][1] if alone else outside.start()  # type: ignore[union-attr]
        why = "There is nobody on the payroll" if alone else "Payroll is run outside Helmos"
        self.choose("hr.enabled", "Payroll", False, why, pos)
        self.choose("agents.payroll_prep.enabled", "Payroll prep agent", False, why, pos)
        if load_pack_raw(pack).get("projects", {}).get("enabled"):
            why = "Projects cost hours from salaries, and there is no payroll"
            self.choose("projects.enabled", "Projects and timesheets", False, why, pos)
            self.choose("agents.project_watch.enabled", "Project watch", False, why, pos)

    # ---------------------------------------------------------------- projects

    def projects(self, pack: str) -> None:
        """A company that bills clients for project work or hours gets projects and timesheets,
        as long as it keeps payroll (time is costed from salaries)."""
        if load_pack_raw(pack).get("projects", {}).get("enabled"):
            return
        if self.over.get("hr", {}).get("enabled") is False:
            return
        hits = self.t.find(
            (
                "timesheet",
                "timesheets",
                "billable hours",
                "bill by the hour",
                "bill hourly",
                "hourly billing",
                "time and material",
                "time and materials",
                "client projects",
                "project-based",
                "fixed-price projects",
                "milestone billing",
                "installation projects",
            )
        )
        if not hits:
            return
        pos = hits[0][1]
        why = "Work is billed to clients by the project or by the hour"
        self.choose("projects.enabled", "Projects and timesheets", True, why, pos)
        self.choose(
            "agents.project_watch.enabled",
            "Project watch",
            True,
            "It drafts project invoices at month end and watches budgets",
            pos,
            0.8,
        )

    # ---------------------------------------------------------------- agents

    def agents(self, pack: str) -> None:
        raw = load_pack_raw(pack).get("agents", {})
        if (
            m := re.search(
                r"orders? (?:come|comes|arrive|arrives|are sent|reach us)[^.]{0,30}?"
                r"(e-?mail|whatsapp|mail)",
                self.t.low,
            )
        ) and not raw.get("order_intake", {}).get("enabled", True):
            self.choose(
                "agents.order_intake.enabled",
                "Order intake agent",
                True,
                "Orders arrive by message, so the agent can draft them",
                m.start(),
                0.8,
            )
        m = re.search(r"\b(quotes?|quotations?|tenders?|enquir(?:y|ies)|rfqs?)\b", self.t.low)
        if m and not raw.get("quote_drafter", {}).get("enabled", True):
            self.choose(
                "agents.quote_drafter.enabled", "Quote drafter", True, "The business sends quotes", m.start(), 0.75
            )
        if m := re.search(
            r"cash only|only cash|no credit|all (?:sales are )?cash|everything is (?:paid )?upfront|"
            r"paid (?:in full )?upfront|prepaid",
            self.t.low,
        ):
            for a, label in (("collections", "Collections agent"), ("credit_guard", "Credit guard")):
                if raw.get(a, {}).get("enabled", True):
                    self.choose(
                        f"agents.{a}.enabled",
                        label,
                        False,
                        "Sales are paid upfront, so nobody owes money",
                        m.start(),
                        0.8,
                    )

    # ---------------------------------------------------------------- approvals

    def approvals(self, pack: str) -> None:
        rules = copy.deepcopy(load_pack_raw(pack).get("approvals", []))
        changed = False
        targets = (
            (r"orders?|engagements?|deals?|bills?", "o2c.submit_sales_order", "grand_total >", "Orders"),
            (
                r"(?:goods )?receipts?|purchases?|goods received|stock received",
                "inv.submit_stock_entry",
                "kind == 'receipt' and value >",
                "Goods received",
            ),
            (r"journals?|journal entries|manual entries", "gl.post_journal", "total >", "Manual journals"),
            (r"credit limits?", "o2c.set_credit_limit", "new_limit >", "Credit limits"),
            (r"write[- ]?offs?", "inv.submit_stock_entry", "kind == 'adjustment' and write_off_value >", "Write-offs"),
        )
        for a, b in self.t.spans:
            s = self.t.low[a:b]
            if not re.search(r"approv|sign[- ]?off|signs? off|go(?:es)? to|need[s]? (?:my|the|a)|clear(?:ed)? by", s):
                continue
            for noun, command, prefix, label in targets:
                m = re.search(rf"\b(?:{noun})\b[^.]{{0,40}}?(?:above|over|more than|beyond|exceeding|>)\s*{_AMOUNT}", s)
                if not m:
                    continue
                v = parse_amount(m.group(1), m.group(2))
                if v is None:
                    continue
                role = _role(re.split(r",|;|\band\b(?= \w+ (?:above|over|more))", s[m.end() :], maxsplit=1)[0])
                rule = next((r for r in rules if r["command"] == command and r["when"].startswith(prefix)), None)
                if rule is None:
                    continue
                amount = int(v) if v == v.to_integral() else float(v)
                rule["when"] = f"{prefix} {amount}"
                if role:
                    rule["require_roles"] = [role]
                who = " or ".join(_ROLE_NAMES.get(x, x.replace("_", " ")) for x in rule["require_roles"])
                rule["message"] = f"{label} above {inr(v)} need {who}."
                changed = True
                self.choose(
                    f"approvals.{rule['id']}",
                    f"Approval: {label.lower()}",
                    rule["message"],
                    f"Threshold set to {inr(v)}" + (f", approved by {_ROLE_NAMES[role]}" if role else ""),
                    a + m.start(),
                    0.85,
                    set_key="",
                )
            if m := re.search(
                r"discounts?[^.]{0,30}?(?:above|over|more than|beyond)\s*(\d+(?:\.\d+)?)\s*(?:%|per ?cent)", s
            ):
                rule = next((r for r in rules if r["command"] == "o2c.send_quote"), None)
                if rule:
                    pct = m.group(1)
                    rule["when"] = f"max_discount_pct > {pct}"
                    role = _role(s[m.end() :])
                    if role:
                        rule["require_roles"] = [role]
                    who = " or ".join(_ROLE_NAMES.get(x, x) for x in rule["require_roles"][:1])
                    rule["message"] = f"Discounts above {pct} percent need {who}."
                    changed = True
                    self.choose(
                        f"approvals.{rule['id']}",
                        "Approval: discounts",
                        rule["message"],
                        f"Threshold set to {pct} percent",
                        a + m.start(),
                        0.85,
                        set_key="",
                    )
        if changed:
            self.over["approvals"] = rules


def _role(clause: str) -> str | None:
    if re.search(r"\b(my|me|owner|director|partner|founder|md|ceo|proprietor)\b", clause):
        return "admin"
    if re.search(r"finance head|cfo|accounts head|head of (?:finance|accounts)", clause):
        return "finance_head"
    if re.search(r"sales (?:manager|head)", clause):
        return "sales_manager"
    return None


def plan_setup(text: str, current_pack: str | None = None) -> SetupPlan:
    """Read a description and return a setup plan. Pure: reads packs, never the database."""
    p = _Planner(text, current_pack)
    pack = p.pack()
    p.identity()
    p.turnover(pack)
    p.fiscal_year()
    p.stock(pack)
    p.making(pack)
    p.people(pack)
    p.projects(pack)
    p.agents(pack)
    p.approvals(pack)
    confs = [c.confidence for c in p.choices]
    conf = sum(confs) / len(confs) if confs else 0.0
    return SetupPlan(pack, p.over, p.choices, p.questions, conf)


ALLOWED_KEYS = {
    "company",
    "gst",
    "approvals",
    "agents",
    "inventory",
    "manufacturing",
    "hr",
    "projects",
    "fields",
    "numbering",
}
AGENT_KEYS = {"enabled", "settings", "description"}


def check_overrides(over: dict[str, Any]) -> None:
    """Setup may shape a company but never widen anyone's power: no roles, no autonomy, no promotion bar."""
    bad = set(over) - ALLOWED_KEYS
    if bad:
        raise ValueError(f"setup cannot change {', '.join(sorted(bad))}")
    for name, a in (over.get("agents") or {}).items():
        if not isinstance(a, dict) or set(a) - AGENT_KEYS:
            raise ValueError(
                f"setup can only turn agent {name} on or off and change its settings; "
                "autonomy moves through agents.set_autonomy"
            )


__all__ = ["Choice", "SetupPlan", "check_overrides", "deep_merge", "inr", "parse_amount", "plan_setup"]
