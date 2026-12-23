"""The command layer: every business action is a typed command.

People (through the API), integrations and AI agents all run the same commands through
:func:`execute`, so permissions, validation, approval rules and audit apply to every
caller by construction. A command's Pydantic input model doubles as its agent tool schema.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal, TypeVar, get_type_hints

from pydantic import BaseModel, ValidationError

from . import audit, privacy
from .base import utcnow
from .context import Ctx
from .errors import Forbidden, InvalidInput, UnknownCommand
from .expr import evaluate
from .models import InboxItem

Stage = Literal["draft", "commit"]
Effect = Literal["write", "destructive", "external"]
I = TypeVar("I", bound=BaseModel)


@dataclass(frozen=True)
class CommandSpec:
    name: str
    input: type[BaseModel]
    handler: Callable[[Ctx, Any], dict[str, Any]]
    stage: Stage
    effect: Effect
    description: str
    doc_type: str | None = None
    rule_vars: Callable[[Ctx, Any], dict[str, Any]] | None = None
    amount: Callable[[Ctx, Any], Decimal | None] | None = None
    title: Callable[[Ctx, Any], str] | None = None

    def schema(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "stage": self.stage,
            "effect": self.effect,
            "doc_type": self.doc_type,
            "input_schema": self.input.model_json_schema(),
        }


REGISTRY: dict[str, CommandSpec] = {}


def command(
    name: str,
    *,
    stage: Stage,
    effect: Effect = "write",
    doc_type: str | None = None,
    rule_vars: Callable[[Ctx, Any], dict[str, Any]] | None = None,
    amount: Callable[[Ctx, Any], Decimal | None] | None = None,
    title: Callable[[Ctx, Any], str] | None = None,
) -> Callable[[Callable[[Ctx, I], dict[str, Any]]], Callable[[Ctx, I], dict[str, Any]]]:
    """Register ``fn(ctx, input) -> dict`` as a command. The input type comes from the annotation."""

    def deco(fn: Callable[[Ctx, I], dict[str, Any]]) -> Callable[[Ctx, I], dict[str, Any]]:
        params = list(inspect.signature(fn).parameters)
        model = get_type_hints(fn)[params[1]]
        if not (isinstance(model, type) and issubclass(model, BaseModel)):
            raise TypeError(f"command {name}: second parameter must be a Pydantic model")
        if name in REGISTRY:
            raise ValueError(f"command {name} registered twice")
        REGISTRY[name] = CommandSpec(
            name=name,
            input=model,
            handler=fn,
            stage=stage,
            effect=effect,
            description=(inspect.getdoc(fn) or "").strip(),
            doc_type=doc_type,
            rule_vars=rule_vars,
            amount=amount,
            title=title,
        )
        return fn

    return deco


def spec(name: str) -> CommandSpec:
    try:
        return REGISTRY[name]
    except KeyError as exc:
        raise UnknownCommand(f"unknown command {name}") from exc


@dataclass
class Approval:
    """One person's sign-off, carried with the command it approves."""

    user_id: str
    label: str
    roles: list[str]
    note: str | None = None
    at: str = field(default_factory=lambda: utcnow().isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {"user_id": self.user_id, "label": self.label, "roles": self.roles, "note": self.note, "at": self.at}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Approval:
        return cls(d["user_id"], d["label"], list(d.get("roles", [])), d.get("note"), d.get("at", ""))


@dataclass
class Outcome:
    status: Literal["done", "pending_approval"]
    command: str
    result: dict[str, Any] = field(default_factory=dict)
    inbox_item_id: str | None = None
    rules: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "command": self.command,
            "result": self.result,
            "inbox_item_id": self.inbox_item_id,
            "rules": self.rules,
        }


def parse(name: str, payload: dict[str, Any]) -> BaseModel:
    s = spec(name)
    try:
        return s.input.model_validate(payload)
    except ValidationError as exc:
        errors = exc.errors(include_url=False, include_context=False)
        first = errors[0] if errors else {}
        where = ".".join(str(p) for p in first.get("loc", ()))
        msg = str(first.get("msg", "")).removeprefix("Value error, ")
        hint = f": {where + ' ' if where else ''}{msg}".rstrip(": ") if msg else ""
        raise InvalidInput(f"invalid input for {name}{hint}", details={"errors": errors}) from exc


def unmet_rules(ctx: Ctx, s: CommandSpec, inp: BaseModel, approvals: list[Approval]) -> list[dict[str, Any]]:
    """Approval rules that apply to this call and are not yet satisfied."""
    rules = ctx.config.rules_for(s.name)
    if not rules:
        return []
    variables = {"true": True, "false": False}
    variables.update(inp.model_dump())
    if s.rule_vars:
        variables.update(s.rule_vars(ctx, inp))
    out = []
    for r in rules:
        if not evaluate(r.when, variables):
            continue
        valid = {a.user_id for a in approvals if a.user_id != ctx.actor.id and set(a.roles) & set(r.require_roles)}
        if len(valid) < r.count:
            out.append({"id": r.id, "roles": r.require_roles, "count": r.count, "message": r.message})
    return out


# What of a command's result the audit trail keeps: enough to say what happened in words
# ("Added an employee: Mansi Shah", "Imported a bank statement: 40 lines"), never amounts.
AUDIT_RESULT_KEYS = ("id", "number", "status", "name", "code", "lines", "matched", "customers", "items")


def execute(
    ctx: Ctx,
    name: str,
    payload: dict[str, Any],
    *,
    approvals: list[Approval] | None = None,
    on_behalf_of: str | None = None,
    run_id: str | None = None,
) -> Outcome:
    """Validate, authorise, check approval rules, run and audit one command."""
    s = spec(name)
    if not ctx.actor.can(name):
        raise Forbidden(f"{ctx.actor.label} is not allowed to run {name}")
    inp = parse(name, payload)
    approvals = approvals or []
    unmet = unmet_rules(ctx, s, inp, approvals)
    if unmet:
        roles = sorted({r for u in unmet for r in u["roles"]})
        title = s.title(ctx, inp) if s.title else name
        amount = s.amount(ctx, inp) if s.amount else None
        item = InboxItem(
            tenant_id=ctx.tenant_id,
            kind="approval",
            source_type="rule",
            source=",".join(u["id"] for u in unmet),
            title=title,
            summary=" ".join(u["message"] for u in unmet if u["message"]),
            command=name,
            payload=privacy.sealed(name, audit.jsonable(inp.model_dump(mode="json"))),
            evidence={"rules": unmet, "on_behalf_of": on_behalf_of},
            amount=amount,
            required_roles=roles,
            required_count=max(u["count"] for u in unmet),
            approvals=[a.to_dict() for a in approvals],
            doc_type=s.doc_type,
            run_id=run_id,
            requested_by=ctx.actor.key,
        )
        ctx.session.add(item)
        ctx.session.flush()
        audit.record(
            ctx,
            "kernel.approval_requested",
            doc_type="inbox_item",
            doc_id=str(item.id),
            payload={"command": name, "rules": [u["id"] for u in unmet]},
            on_behalf_of=on_behalf_of,
        )
        return Outcome("pending_approval", name, inbox_item_id=str(item.id), rules=[u["id"] for u in unmet])

    with ctx.session.begin_nested():
        result = s.handler(ctx, inp)
        doc_id = result.get("id")
        audit.record(
            ctx,
            name,
            doc_type=s.doc_type,
            doc_id=str(doc_id) if doc_id is not None else None,
            payload={
                "input": privacy.masked(name, inp.model_dump(mode="json")),
                "result": {k: v for k, v in result.items() if k in AUDIT_RESULT_KEYS and isinstance(v, (str, int))},
                "approvals": [a.to_dict() for a in approvals],
                "run_id": run_id,
            },
            on_behalf_of=on_behalf_of,
        )
    return Outcome("done", name, result=audit.jsonable(result))


def catalog(actor_can: Callable[[str], bool] | None = None) -> list[dict[str, Any]]:
    return [s.schema() for n, s in sorted(REGISTRY.items()) if actor_can is None or actor_can(n)]
