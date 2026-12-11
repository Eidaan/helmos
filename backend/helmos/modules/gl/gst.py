"""GST set-off: how input tax credit pays output tax, and what is left to pay in cash.

The order follows sections 49 and 49A of the CGST Act and rule 88A:

* IGST credit is used first, against IGST, then CGST, then SGST.
* CGST credit goes against CGST, then IGST. It never pays SGST.
* SGST credit goes against SGST, then IGST. It never pays CGST.

Credit left over carries forward to the next period. Tax left over is paid from the bank.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

HEADS = ("igst", "cgst", "sgst")
ORDER = {"igst": ("igst", "cgst", "sgst"), "cgst": ("cgst", "igst"), "sgst": ("sgst", "igst")}
ZERO = Decimal("0")


@dataclass
class SetOff:
    liability: dict[str, Decimal]
    credit: dict[str, Decimal]
    used: dict[tuple[str, str], Decimal] = field(default_factory=dict)  # (credit head, tax head) -> amount
    cash: dict[str, Decimal] = field(default_factory=dict)
    carry_forward: dict[str, Decimal] = field(default_factory=dict)

    @property
    def credit_used(self) -> dict[str, Decimal]:
        out = dict.fromkeys(HEADS, ZERO)
        for (src, _), amt in self.used.items():
            out[src] += amt
        return out

    @property
    def cash_total(self) -> Decimal:
        return sum(self.cash.values(), ZERO)

    def to_dict(self) -> dict[str, object]:
        return {
            "liability": {h: str(v) for h, v in self.liability.items()},
            "credit": {h: str(v) for h, v in self.credit.items()},
            "used": [{"credit": s, "against": t, "amount": str(a)} for (s, t), a in self.used.items() if a],
            "cash": {h: str(v) for h, v in self.cash.items()},
            "carry_forward": {h: str(v) for h, v in self.carry_forward.items()},
        }


def set_off(liability: dict[str, Decimal], credit: dict[str, Decimal]) -> SetOff:
    due = {h: max(liability.get(h, ZERO), ZERO) for h in HEADS}
    have = {h: max(credit.get(h, ZERO), ZERO) for h in HEADS}
    result = SetOff(liability=dict(due), credit=dict(have))
    for src in HEADS:
        for tax in ORDER[src]:
            amt = min(have[src], due[tax])
            if amt > 0:
                result.used[(src, tax)] = amt
                have[src] -= amt
                due[tax] -= amt
    result.cash = due
    result.carry_forward = have
    return result
