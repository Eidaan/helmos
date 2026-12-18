"""Small wording helpers for the text agents and commands show to people."""

from decimal import Decimal


def days(n: int | Decimal) -> str:
    """1 day, 3 days, 1.5 days."""
    shown = f"{n.normalize():f}" if isinstance(n, Decimal) else str(n)
    return f"{shown} day" if Decimal(n) == 1 else f"{shown} days"


def count(n: int, word: str, plural: str | None = None) -> str:
    """1 invoice, 3 invoices; 2 payrolls; 1 hold, 4 holds."""
    if n == 1:
        return f"{n} {word}"
    return f"{n} {plural or word + 's'}"
