"""Who may see what, outside the screens built for it: approval items, agent traces and the log.

Two ideas:

* A field marked :class:`Secret` in a command's input (a bank account number, a PAN) is never
  written out in full except in its own encrypted column. The audit log keeps its last four
  characters. An approval waiting for a decision keeps it sealed, and shows the last four.
* An approval, flag or agent run belongs to an *area* (sales, purchasing, books, ...), taken from
  the command behind it. People see the areas their role can read, plus anything they raised or
  are asked to decide. Pay data has its own rule on top.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, get_args

from pydantic import BaseModel

from . import crypto
from .context import Actor
from .models import InboxItem


@dataclass(frozen=True)
class Secret:
    """Marks a command input field: ``Annotated[str, Secret()]``."""


def mask(value: Any) -> str:
    s = str(value)
    return "XXXX" + s[-4:] if len(s) > 4 else "XXXX"


def _is_secret(field: Any) -> bool:
    return any(isinstance(m, Secret) for m in field.metadata)


def _submodel(annotation: Any) -> type[BaseModel] | None:
    for a in (annotation, *get_args(annotation)):
        if isinstance(a, type) and issubclass(a, BaseModel):
            return a
        for b in get_args(a):
            if isinstance(b, type) and issubclass(b, BaseModel):
                return b
    return None


def _walk(model: type[BaseModel], data: Any, fn: Callable[[Any], Any]) -> Any:
    if isinstance(data, list):
        return [_walk(model, x, fn) for x in data]
    if not isinstance(data, dict):
        return data
    out = dict(data)
    for name, field in model.model_fields.items():
        if out.get(name) in (None, ""):
            continue
        if _is_secret(field):
            out[name] = fn(out[name])
        elif (sub := _submodel(field.annotation)) is not None:
            out[name] = _walk(sub, out[name], fn)
    return out


def _model(command: str | None) -> type[BaseModel] | None:
    from .commands import REGISTRY  # commands imports this module

    spec = REGISTRY.get(command or "")
    return spec.input if spec else None


def _apply(command: str | None, payload: Any, fn: Callable[[Any], Any]) -> Any:
    model = _model(command)
    return payload if model is None or not isinstance(payload, dict) else _walk(model, payload, fn)


def _mask_stored(v: Any) -> str:
    v = str(v)
    if crypto.is_sealed(v):
        try:
            v = crypto.unseal(v)
        except crypto.SealError:
            return "XXXX"
    return v if v.startswith("XXXX") else mask(v)


def masked(command: str | None, payload: Any) -> Any:
    """For people and for the audit log: secret fields by their last four characters."""
    return _apply(command, payload, _mask_stored)


def sealed(command: str | None, payload: Any) -> Any:
    """For an approval that waits: secret fields encrypted, to be opened when it runs."""
    return _apply(command, payload, lambda v: v if crypto.is_sealed(str(v)) else crypto.seal(str(v)))


def opened(command: str | None, payload: Any) -> Any:
    return _apply(command, payload, lambda v: crypto.unseal(str(v)))


def with_originals(command: str | None, edited: dict[str, Any], stored: dict[str, Any]) -> dict[str, Any]:
    """An edited proposal comes back with the masked value the person saw; put the real one back
    where it was left as it was."""
    plain = opened(command, stored)
    shown = masked(command, stored)
    return {k: plain[k] if k in plain and v == shown.get(k) else v for k, v in edited.items()}


# ------------------------------------------------------------------ areas

PAY_COMMANDS = frozenset(
    {
        "hr.create_employee",
        "hr.set_salary",
        "hr.create_payroll_run",
        "hr.submit_payroll_run",
        "hr.pay_payroll_run",
        "hr.cancel_payroll_run",
        "hr.pay_statutory",
        "hr.give_advance",
        "hr.cancel_advance",
        "hr.settle_full_final",
        "hr.pay_full_final",
    }
)
PRIVATE_AGENTS = frozenset({"payroll_prep"})
_READ_AREA = {"inv": "inventory", "access": "settings", "setup": "settings", "kernel": "settings", "agents": "agents"}


def sees_pay(actor: Actor) -> bool:
    return actor.can("read:pay.salaries")


def reads_area(actor: Actor, area: str) -> bool:
    """Whether the role reads anything in this area."""
    return any(p in ("*", "read:*") or p.startswith(f"read:{area}.") for p in actor.permissions)


def area_of(command: str) -> str:
    prefix = command.split(".", 1)[0]
    return _READ_AREA.get(prefix, prefix)


def sees_agent(actor: Actor, agent: str, permissions: list[str]) -> bool:
    """Whether this person may read what the agent found: its runs, decisions and flags. The
    agent's own commands say which areas it works in; one that has none (Ask) reads everything."""
    if agent in PRIVATE_AGENTS:
        return sees_pay(actor)
    areas = {area_of(p) for p in permissions if not p.startswith("read:")}
    if not areas:
        return reads_area(actor, "*")
    return all(reads_area(actor, a) for a in areas)


def is_pay_item(item: InboxItem) -> bool:
    return item.command in PAY_COMMANDS or item.source in PRIVATE_AGENTS or item.doc_type == "payroll_run"


def sees_item(actor: Actor, item: InboxItem, agent_permissions: Callable[[str], list[str]]) -> bool:
    if is_pay_item(item) and not sees_pay(actor):
        return False
    if item.requested_by in (actor.key, f"mcp:{actor.id}") or any(a.get("user_id") == actor.id for a in item.approvals):
        return True
    if item.source_type == "rule" and set(actor.roles) & set(item.required_roles):
        return True
    if item.command:
        return actor.can(item.command) or reads_area(actor, area_of(item.command))
    if item.source_type == "agent":
        return sees_agent(actor, item.source, agent_permissions(item.source))
    return reads_area(actor, "*")
