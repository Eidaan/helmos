"""Refunds to customers.

A customer's credit (an advance, the unused part of a receipt, or the credit left on a credit
note) either clears a later invoice or is paid back. Paying it back reduces that credit and
posts Dr trade receivables (the customer), Cr bank. The receivables control account and the
customer ledger stay equal: the ledger rises by what the open credit falls by.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from ...kernel.commands import command
from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState
from ...kernel.money import inr
from ...kernel.numbering import next_number
from ..ledger import service as gl
from . import schemas as S
from .commands import _get
from .models import CreditNote, Customer, CustomerRefund, Payment

Z = Decimal("0")


def refunded_from_payment(ctx: Ctx, payment_id: uuid.UUID) -> Decimal:
    return ctx.session.execute(
        select(func.coalesce(func.sum(CustomerRefund.amount), 0)).where(CustomerRefund.payment_id == payment_id)
    ).scalar_one()


def _title(ctx: Ctx, inp: S.RefundCustomer) -> str:
    c = ctx.session.get(Customer, inp.customer_id)
    return f"Refund {inr(inp.amount)} to {c.name if c else 'a customer'}"


@command(
    "o2c.refund_customer",
    stage="commit",
    effect="external",
    doc_type="payment",
    amount=lambda ctx, inp: inp.amount,
    title=_title,
)
def refund_customer(ctx: Ctx, inp: S.RefundCustomer) -> dict[str, Any]:
    """Pay a customer back out of an advance, an unused receipt or an open credit note."""
    cust = _get(ctx, Customer, inp.customer_id, "customer")
    on = inp.date or ctx.today
    if on > ctx.today:
        raise InvalidInput("the refund date cannot be in the future")
    source: Payment | CreditNote
    if inp.payment_id is not None:
        pay = _get(ctx, Payment, inp.payment_id, "receipt", lock=True)
        if pay.customer_id != cust.id:
            raise InvalidInput(f"receipt {pay.number} is not from {cust.name}")
        if on < pay.date:
            raise InvalidInput(f"the refund cannot be dated before receipt {pay.number}")
        # Tax the customer deducted was never received, so only money received can go back.
        cash_left = pay.amount - refunded_from_payment(ctx, pay.id)
        room = min(pay.unallocated, cash_left)
        if room <= 0:
            raise InvalidState(f"receipt {pay.number} has nothing left to refund")
        if inp.amount > room:
            raise InvalidInput(f"receipt {pay.number} has only {inr(room)} left to refund")
        pay.unallocated -= inp.amount
        source, label = pay, f"receipt {pay.number}"
    else:
        assert inp.credit_note_id is not None
        cn = _get(ctx, CreditNote, inp.credit_note_id, "credit note", lock=True)
        if cn.customer_id != cust.id:
            raise InvalidInput(f"credit note {cn.number} is not for {cust.name}")
        if cn.status != "open" or cn.unapplied <= 0:
            raise InvalidState(f"credit note {cn.number} has no credit left to refund")
        if on < cn.date:
            raise InvalidInput(f"the refund cannot be dated before credit note {cn.number}")
        if inp.amount > cn.unapplied:
            raise InvalidInput(f"credit note {cn.number} has only {inr(cn.unapplied)} left")
        cn.unapplied -= inp.amount
        cn.status = "applied" if cn.unapplied == 0 else "open"
        source, label = cn, f"credit note {cn.number}"
    ref = CustomerRefund(
        id=uuid.uuid4(),
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "customer_refund", on),
        date=on,
        customer_id=cust.id,
        payment_id=inp.payment_id,
        credit_note_id=inp.credit_note_id,
        amount=inp.amount,
        mode=inp.mode,
        reference=inp.reference,
        reason=inp.reason,
        created_by=ctx.actor.key,
    )
    m = ctx.config.coa.mapping
    je = gl.post(
        ctx,
        on=on,
        memo=f"Refund {ref.number} to {cust.name} from {label}: {inp.reason}"[:500],
        lines=[
            gl.Line(m["receivable"], debit=inp.amount, party_type="customer", party_id=cust.id),
            gl.Line(m["cash"] if inp.mode == "cash" else m["bank"], credit=inp.amount),
        ],
        source_type="customer_refund",
        source_id=str(ref.id),
    )
    ref.journal_entry_id = je.id
    ctx.session.add(ref)
    ctx.session.flush()
    left = source.unallocated if isinstance(source, Payment) else source.unapplied
    return {
        "id": str(ref.id),
        "number": ref.number,
        "status": "posted",
        "amount": str(ref.amount),
        "source": label,
        "left": str(left),
        "journal_entry": je.number,
    }
