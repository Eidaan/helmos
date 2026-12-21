"""Refunds from suppliers.

A supplier owes money back when an advance was never used or a debit note has no bill left to
set it against. When they pay it, the advance or note goes down and the bank comes in
(Dr bank, Cr trade payables). The payables control account and the supplier ledger stay equal.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from ...kernel.commands import command
from ...kernel.context import Ctx
from ...kernel.errors import InvalidInput, InvalidState
from ...kernel.money import inr
from ...kernel.numbering import next_number
from ..ledger import service as gl
from . import schemas as S
from . import service as ps
from .commands import _get
from .models import SupplierDebitNote, SupplierPayment, SupplierRefund

Z = Decimal("0")


def _title(ctx: Ctx, inp: S.RecordSupplierRefund) -> str:
    model = SupplierPayment if inp.source == "payment" else SupplierDebitNote
    doc = ctx.session.get(model, inp.source_id)
    return f"Record {inr(inp.amount)} refunded against {doc.number}" if doc else "Record a supplier refund"


@command(
    "p2p.record_supplier_refund",
    stage="commit",
    doc_type="supplier_payment",
    amount=lambda ctx, inp: inp.amount,
    title=_title,
)
def record_supplier_refund(ctx: Ctx, inp: S.RecordSupplierRefund) -> dict[str, Any]:
    """Record money a supplier paid back out of an unused advance or an open debit note."""
    ps.require_enabled(ctx)
    ps.ensure_accounts(ctx)
    on = inp.date or ctx.today
    if on > ctx.today:
        raise InvalidInput("the refund date cannot be in the future")
    if inp.source == "payment":
        pay = _get(ctx, SupplierPayment, inp.source_id, "payment", lock=True)
        if pay.unallocated <= 0:
            raise InvalidState(f"{pay.number} has nothing left for the supplier to refund")
        if on < pay.date:
            raise InvalidInput(f"the refund cannot be dated before {pay.number}")
        if inp.amount > pay.unallocated:
            raise InvalidInput(f"{pay.number} has only {inr(pay.unallocated)} left on account")
        pay.unallocated -= inp.amount
        supplier_id, label, left = pay.supplier_id, pay.number, pay.unallocated
        payment_id, note_id = pay.id, None
    else:
        note = _get(ctx, SupplierDebitNote, inp.source_id, "debit note", lock=True)
        if note.status != "open" or note.unapplied <= 0:
            raise InvalidState(f"{note.number} has nothing left for the supplier to refund")
        if on < note.date:
            raise InvalidInput(f"the refund cannot be dated before {note.number}")
        if inp.amount > note.unapplied:
            raise InvalidInput(f"{note.number} has only {inr(note.unapplied)} left")
        note.unapplied -= inp.amount
        note.status = "applied" if note.unapplied == 0 else "open"
        supplier_id, label, left = note.supplier_id, note.number, note.unapplied
        payment_id, note_id = None, note.id
    s = ps.supplier(ctx, supplier_id)
    ref = SupplierRefund(
        id=uuid.uuid4(),
        tenant_id=ctx.tenant_id,
        number=next_number(ctx, "supplier_refund", on),
        date=on,
        supplier_id=s.id,
        payment_id=payment_id,
        debit_note_id=note_id,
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
        memo=f"Refund {ref.number} from {s.name} against {label}: {inp.reason}"[:500],
        lines=[
            gl.Line(m["cash"] if inp.mode == "cash" else m["bank"], debit=inp.amount),
            gl.Line(m["payable"], credit=inp.amount, party_type="supplier", party_id=s.id),
        ],
        source_type="supplier_refund",
        source_id=str(ref.id),
    )
    ref.journal_entry_id = je.id
    ctx.session.add(ref)
    ctx.session.flush()
    return {
        "id": str(ref.id),
        "number": ref.number,
        "status": "posted",
        "amount": str(ref.amount),
        "source": label,
        "left": str(left),
        "journal_entry": je.number,
    }
