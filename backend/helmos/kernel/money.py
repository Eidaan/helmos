"""Money as Indian readers write it: lakh and crore grouping, paise only when there are some."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal


def group_indian(whole: int) -> str:
    s = str(whole)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts) + "," + tail


def inr(amount: Decimal | int | float | str, *, symbol: str = "Rs ") -> str:
    """``inr(Decimal("1234567.5"))`` -> ``"Rs 12,34,567.50"``; whole rupees drop the paise."""
    d = Decimal(str(amount)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    sign = "-" if d < 0 else ""
    d = abs(d)
    whole = int(d)
    paise = int((d - whole) * 100)
    text = group_indian(whole) + (f".{paise:02d}" if paise else "")
    return f"{sign}{symbol}{text}"
