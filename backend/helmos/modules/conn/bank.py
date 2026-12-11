"""Reading bank statement CSV files.

Indian banks export statements as CSV with a few lines of preamble (account number,
branch, period), a header row, the transactions and a few summary lines. Column names
differ by bank, so the header is found by its words: a date column, a narration, a
reference or cheque number, and either withdrawal and deposit columns or one amount
column with a Dr/Cr marker, plus an optional running balance. Rows whose date does not
read are skipped (they are the preamble and the summary).

This module is pure: text in, lines out. It never touches the database.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

Z = Decimal("0")
MAX_ROWS = 20000

_DATE = ("date", "txn date", "transaction date", "tran date", "value date", "posting date", "value dt", "txn dt")
_NARRATION = (
    "narration",
    "description",
    "particulars",
    "remarks",
    "transaction details",
    "details",
    "transaction remarks",
)
_REF = (
    "chq/ref no",
    "chq./ref.no.",
    "ref no",
    "reference",
    "reference no",
    "cheque no",
    "chq no",
    "chq/ref number",
    "ref no./cheque no.",
    "utr",
    "transaction id",
    "cheque number",
)
_OUT = (
    "withdrawal",
    "withdrawal amt",
    "withdrawal amount",
    "withdrawals",
    "debit",
    "debit amount",
    "dr",
    "debits",
    "withdrawal amt.",
    "amount withdrawn",
)
_IN = (
    "deposit",
    "deposit amt",
    "deposit amount",
    "deposits",
    "credit",
    "credit amount",
    "cr",
    "credits",
    "deposit amt.",
    "amount deposited",
)
_AMOUNT = ("amount", "transaction amount", "txn amount", "amount (inr)", "amount(inr)")
_TYPE = ("dr/cr", "cr/dr", "type", "dr / cr", "debit/credit", "txn type", "transaction type")
_BALANCE = ("balance", "closing balance", "running balance", "available balance", "balance (inr)", "balance(inr)")

_MONTHS = {
    m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)
}


class StatementError(ValueError):
    pass


@dataclass
class ParsedLine:
    line_no: int
    date: dt.date
    narration: str
    reference: str
    money_in: Decimal
    money_out: Decimal
    balance: Decimal | None
    fingerprint: str = ""


@dataclass
class ParsedStatement:
    lines: list[ParsedLine]
    opening_balance: Decimal | None
    closing_balance: Decimal | None
    balance_breaks: list[int] = field(default_factory=list)
    columns: dict[str, str] = field(default_factory=dict)
    newest_first: bool = False

    @property
    def total_in(self) -> Decimal:
        return sum((ln.money_in for ln in self.lines), Z)

    @property
    def total_out(self) -> Decimal:
        return sum((ln.money_out for ln in self.lines), Z)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower().replace("_", " "))


def _pick(headers: list[str], names: tuple[str, ...]) -> int | None:
    for i, h in enumerate(headers):
        if h in names:
            return i
    for i, h in enumerate(headers):  # "withdrawal amt (inr)", "deposit amount in rs"
        if any(h.startswith(n + " ") or h.startswith(n + "(") for n in names if len(n) > 3):
            return i
    return None


def parse_amount(raw: str) -> Decimal | None:
    s = (raw or "").strip()
    if s in ("", "-", "--", "NA", "N/A"):
        return None
    neg = s.startswith("(") and s.endswith(")")
    s = re.sub(r"(?i)\b(?:inr|rs)\b\.?|₹|,|\s|\(|\)", "", s)
    sign = ""
    if m := re.search(r"(?i)(cr|dr)\.?$", s):
        sign, s = m.group(1).lower(), s[: m.start()]
    try:
        v = Decimal(s)
    except InvalidOperation:
        return None
    if neg or sign == "dr":
        v = -abs(v) if sign == "dr" else -v
    return v


def parse_date(raw: str, order: str = "dmy") -> dt.date | None:
    s = (
        (raw or "").strip().split(" ")[0]
        if re.match(r"^\d{4}-\d{2}-\d{2}[ T]", (raw or "").strip())
        else (raw or "").strip()
    )
    if not s:
        return None
    if m := re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", s):
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    elif m := re.match(r"^(\d{1,2})[-/ ]([A-Za-z]{3})[A-Za-z]*[-/ ,]+(\d{2,4})$", s):
        mon = _MONTHS.get(m.group(2).lower())
        if mon is None:
            return None
        d, mo, y = int(m.group(1)), mon, int(m.group(3))
    elif m := re.match(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})$", s):
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        d, mo = (b, a) if order == "mdy" else (a, b)
    else:
        return None
    if y < 100:
        y += 2000
    try:
        return dt.date(y, mo, d)
    except ValueError:
        return None


def _rows(text: str) -> list[list[str]]:
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return list(csv.reader(io.StringIO(text), dialect))


def _header(rows: list[list[str]]) -> tuple[int, dict[str, int]]:
    for i, row in enumerate(rows[:60]):
        heads = [_norm(c) for c in row]
        date = _pick(heads, _DATE)
        if date is None:
            continue
        cols = {"date": date}
        for key, names in (
            ("narration", _NARRATION),
            ("reference", _REF),
            ("out", _OUT),
            ("in", _IN),
            ("amount", _AMOUNT),
            ("type", _TYPE),
            ("balance", _BALANCE),
        ):
            j = _pick(heads, names)
            if j is not None and j not in cols.values():
                cols[key] = j
        if ("in" in cols and "out" in cols) or "amount" in cols:
            return i, cols
    raise StatementError(
        "could not find the header row: it needs a date column and either withdrawal and deposit "
        "columns or an amount column"
    )


def _cell(row: list[str], i: int | None) -> str:
    return row[i].strip() if i is not None and i < len(row) else ""


def parse_csv(text: str, *, date_order: str = "dmy") -> ParsedStatement:
    text = text.lstrip("﻿")
    rows = _rows(text)
    if len(rows) > MAX_ROWS:
        raise StatementError(f"the file has more than {MAX_ROWS} rows; split it by month")
    start, cols = _header(rows)
    header = rows[start]
    lines: list[ParsedLine] = []
    for row in rows[start + 1 :]:
        if not any(c.strip() for c in row):
            continue
        d = parse_date(_cell(row, cols["date"]), date_order)
        if d is None:
            continue
        if "in" in cols:
            vin, vout = parse_amount(_cell(row, cols["in"])), parse_amount(_cell(row, cols["out"]))
            money_in, money_out = abs(vin or Z), abs(vout or Z)
            if (vin or Z) < 0 and not vout:  # some banks sign a single populated column
                money_in, money_out = Z, abs(vin or Z)
        else:
            v = parse_amount(_cell(row, cols["amount"])) or Z
            kind = _norm(_cell(row, cols.get("type")))
            out = (kind in ("d", "w") or kind.startswith(("dr", "debit", "withdraw"))) if kind else v < 0
            money_in, money_out = (Z, abs(v)) if out else (abs(v), Z)
        if money_in == 0 and money_out == 0:
            continue
        if money_in and money_out:
            raise StatementError(f"row {len(lines) + 1} has both a withdrawal and a deposit")
        bal = parse_amount(_cell(row, cols.get("balance"))) if "balance" in cols else None
        lines.append(
            ParsedLine(
                line_no=0,
                date=d,
                narration=re.sub(r"\s+", " ", _cell(row, cols.get("narration")))[:2000],
                reference=_cell(row, cols.get("reference"))[:80],
                money_in=money_in,
                money_out=money_out,
                balance=bal,
            )
        )
    if not lines:
        raise StatementError("no transactions found under the header row")
    newest_first = lines[0].date > lines[-1].date
    if newest_first:
        lines.reverse()
    breaks: list[int] = []
    for n, ln in enumerate(lines, 1):
        ln.line_no = n
        prev = lines[n - 2].balance if n > 1 else None
        if prev is not None and ln.balance is not None and prev + ln.money_in - ln.money_out != ln.balance:
            breaks.append(n)
    first, last = lines[0], lines[-1]
    opening = first.balance - first.money_in + first.money_out if first.balance is not None else None
    seen: Counter[str] = Counter()
    for ln in lines:
        base = "|".join(
            (
                ln.date.isoformat(),
                str(ln.money_in),
                str(ln.money_out),
                str(ln.balance),
                _norm(ln.narration),
                _norm(ln.reference),
            )
        )
        seen[base] += 1
        ln.fingerprint = hashlib.sha256(f"{base}|{seen[base]}".encode()).hexdigest()
    return ParsedStatement(
        lines=lines,
        opening_balance=opening,
        closing_balance=last.balance,
        balance_breaks=breaks,
        columns={k: header[i].strip() for k, i in cols.items()},
        newest_first=newest_first,
    )
