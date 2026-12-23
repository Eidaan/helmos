"""Commands that shape a company's configuration.

* ``setup.apply`` applies a setup plan (usually the Setup agent's) to the company.
* ``setup.set_approval_rule`` adds, changes or removes one row of the approval matrix.
* ``setup.set_custom_field`` adds, changes or removes one custom field on customers or items.

None of them can touch roles, agent autonomy or the promotion bar.
"""

from __future__ import annotations

import copy
import fnmatch
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import func, select

from ...kernel import commands as K
from ...kernel.commands import command
from ...kernel.config import ApprovalRule, deep_merge, effective_config, list_packs, loosened
from ...kernel.context import Ctx
from ...kernel.errors import Forbidden, InvalidInput, InvalidState, NotFound
from ...kernel.models import Tenant
from ...kernel.settings import current_overrides, update_overrides, validated
from ...kernel.text import count
from ..gl.controlling import seed_cost_centres
from ..inv.models import StockEntry
from ..inv.service import seed_warehouses
from ..ledger.models import JournalEntry
from ..ledger.service import seed_accounts
from ..mfg.service import seed_work_centres
from ..o2c.models import Customer, Item
from .describe import check_overrides


def _loosens(ctx: Ctx, overrides: dict[str, Any], pack: str | None = None) -> bool:
    """Whether these overrides would weaken a guard on payments or access. A company moving to
    another pack (only possible before its first entry) is measured against that pack's own rules."""
    mine = _tenant(ctx).pack
    try:
        after = effective_config(pack or mine, overrides)
        before = ctx.config if pack in (None, mine) else effective_config(pack, {})
    except ValidationError:
        return False  # the command itself says what is wrong
    return bool(loosened(before, after))


# ------------------------------------------------------------------ setup.apply


class ApplySetup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pack: str = Field(pattern=r"^[a-z][a-z0-9_-]{1,62}$")
    overrides: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(min_length=3, max_length=500)


def _tenant(ctx: Ctx) -> Tenant:
    t = ctx.session.get(Tenant, ctx.tenant_id)
    assert t is not None
    return t


def has_books(ctx: Ctx) -> bool:
    for model in (JournalEntry, StockEntry):
        if ctx.session.execute(select(func.count()).select_from(model)).scalar_one():
            return True
    return False


@command(
    "setup.apply",
    stage="commit",
    effect="destructive",  # replaces settings wholesale, so a person always signs it off, whatever the autonomy
    doc_type="company_settings",
    title=lambda ctx, i: f"Set up the company ({i.pack} pack, {len(i.overrides)} areas)",
    rule_vars=lambda ctx, i: {
        "changes_pack": i.pack != _tenant(ctx).pack,
        "loosens_protected": _loosens(ctx, deep_merge(current_overrides(ctx), i.overrides), i.pack),
    },
)
def apply_setup(ctx: Ctx, inp: ApplySetup) -> dict[str, Any]:
    """Apply a setup plan: pick the industry pack and override its defaults. The pack can change only before
    anything is booked. Roles, agent autonomy and the promotion bar are out of reach."""
    try:
        check_overrides(inp.overrides)
    except ValueError as exc:
        raise InvalidInput(str(exc)) from exc
    if inp.pack not in {p.name for p in list_packs()}:
        raise InvalidInput(f"unknown industry pack {inp.pack}")
    tenant = _tenant(ctx)
    before = tenant.pack
    if inp.pack != before:
        if has_books(ctx):
            raise InvalidState(
                f"the company already has entries in its books, so it stays on the {before} pack; "
                "setup can still change its settings"
            )
        keep = {"company": current_overrides(ctx).get("company", {})}
        merged = copy.deepcopy(keep)
        for k, v in inp.overrides.items():
            merged[k] = copy.deepcopy(v) if k != "company" else {**keep["company"], **v}
        cfg = update_overrides(ctx, merged, inp.reason, replace=True, pack=inp.pack)
    else:
        cfg = update_overrides(ctx, inp.overrides, inp.reason)
    accounts = seed_accounts(ctx, cfg)
    seed_cost_centres(ctx, cfg)
    seed_work_centres(ctx, cfg)
    stores = seed_warehouses(ctx)
    return {
        "id": str(tenant.id),
        "status": "applied",
        "pack": inp.pack,
        "pack_before": before,
        "accounts_added": accounts,
        "warehouses_added": stores,
    }


# ------------------------------------------------------------------ other settings


class UpdateSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patch: dict[str, Any] = Field(min_length=1)
    reason: str = Field(min_length=3, max_length=500)


@command(
    "setup.update_settings",
    stage="commit",
    doc_type="company_settings",
    title=lambda ctx, i: f"Change settings: {', '.join(sorted(i.patch))}",
    rule_vars=lambda ctx, i: {"loosens_protected": _loosens(ctx, deep_merge(current_overrides(ctx), i.patch))},
)
def update_settings(ctx: Ctx, inp: UpdateSettings) -> dict[str, Any]:
    """Change company settings. The result is validated as a whole before it is saved."""
    agents = inp.patch.get("agents")
    if isinstance(agents, dict) and any("actions" in (v or {}) for v in agents.values() if isinstance(v, dict)):
        raise Forbidden("change agent autonomy with the agents.set_autonomy command, which checks the promotion bar")
    update_overrides(ctx, inp.patch, inp.reason)
    return {"id": str(ctx.tenant_id), "status": "changed"}


# ------------------------------------------------------------------ approval matrix


class RuleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,59}$")
    command: str = Field(min_length=3, max_length=120)
    when: str = Field(min_length=1, max_length=300)
    require_roles: list[str] = Field(min_length=1, max_length=5)
    count: int = Field(default=1, ge=1, le=5)
    message: str = Field(default="", max_length=300)


class SetApprovalRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rule: RuleIn | None = None
    remove: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{2,59}$")
    reason: str = Field(min_length=3, max_length=500)

    @model_validator(mode="after")
    def _one(self) -> SetApprovalRule:
        if (self.rule is None) == (self.remove is None):
            raise ValueError("give either a rule to add or change, or the id of a rule to remove")
        return self


def _rules_after(ctx: Ctx, inp: SetApprovalRule) -> list[dict[str, Any]]:
    """The approval matrix as it would be. The marks (protected, locked) come from the pack only."""
    rules = [r.model_dump(mode="json", exclude={"protected", "locked"}) for r in ctx.config.approvals if not r.locked]
    if inp.remove:
        return [r for r in rules if r["id"] != inp.remove]
    assert inp.rule is not None
    new = inp.rule.model_dump()
    return [new if r["id"] == new["id"] else r for r in rules] + (
        [] if any(r["id"] == new["id"] for r in rules) else [new]
    )


@command(
    "setup.set_approval_rule",
    stage="commit",
    rule_vars=lambda ctx, i: {
        "loosens_protected": _loosens(ctx, {**current_overrides(ctx), "approvals": _rules_after(ctx, i)})
    },
    doc_type="company_settings",
    title=lambda ctx, i: f"Remove approval rule {i.remove}" if i.remove else f"Set approval rule {i.rule.id}",
)
def set_approval_rule(ctx: Ctx, inp: SetApprovalRule) -> dict[str, Any]:
    """Add, change or remove one approval rule. A rule names a command (globs allowed), a condition over that
    command's input, and the roles that may approve it."""
    now = {r.id: r for r in ctx.config.approvals}
    rid = inp.remove or (inp.rule.id if inp.rule else "")
    if rid in now and now[rid].locked:
        raise InvalidState("this rule guards the other rules, so it can't be changed or removed")
    if inp.remove:
        if inp.remove not in now:
            raise NotFound(f"no approval rule {inp.remove}")
        status = "removed"
    else:
        assert inp.rule is not None
        new = inp.rule.model_dump()
        try:
            ApprovalRule.model_validate(new)
        except ValidationError as exc:
            raise InvalidInput(f"rule condition does not parse: {new['when']}") from exc
        if not any(fnmatch.fnmatchcase(n, new["command"]) for n in K.REGISTRY):
            raise InvalidInput(f"no command matches {new['command']}")
        unknown = [r for r in new["require_roles"] if r not in ctx.config.roles]
        if unknown:
            raise InvalidInput(f"unknown role {', '.join(unknown)}")
        status = "changed" if rid in now else "added"
    rules = _rules_after(ctx, inp)
    update_overrides(ctx, {"approvals": rules}, inp.reason)
    return {"id": rid, "status": status, "rules": len(rules)}


# ------------------------------------------------------------------ custom fields

FIELD_DOCS = {"customer": Customer, "item": Item}


class SetCustomField(BaseModel):
    model_config = ConfigDict(extra="forbid")
    doc: Literal["customer", "item"]
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,39}$")
    type: Literal["text", "number", "yes_no", "choice", "date"] | None = None
    choices: list[str] | None = Field(default=None, min_length=2, max_length=30)
    max_length: int | None = Field(default=None, ge=1, le=500)
    remove: bool = False
    reason: str = Field(min_length=3, max_length=500)

    @model_validator(mode="after")
    def _shape(self) -> SetCustomField:
        if not self.remove and self.type is None:
            raise ValueError("give a type, or remove: true")
        if self.type == "choice" and not self.choices:
            raise ValueError("a choice field needs its choices")
        return self


def _schema(inp: SetCustomField) -> dict[str, Any]:
    if inp.type == "number":
        return {"type": "number"}
    if inp.type == "yes_no":
        return {"type": "boolean"}
    if inp.type == "choice":
        return {"type": "string", "enum": list(dict.fromkeys(c.strip() for c in inp.choices or []))}
    if inp.type == "date":
        return {"type": "string", "format": "date", "maxLength": 10}
    return {"type": "string", "maxLength": inp.max_length or 120}


@command(
    "setup.set_custom_field",
    stage="commit",
    doc_type="company_settings",
    title=lambda ctx, i: f"{'Remove' if i.remove else 'Set'} custom field {i.key} on {i.doc}s",
)
def set_custom_field(ctx: Ctx, inp: SetCustomField) -> dict[str, Any]:
    """Add, change or remove a custom field on customers or items. Fields from the pack can be changed but not
    removed, and a field already holding values cannot be removed."""
    model = FIELD_DOCS[inp.doc]
    used = ctx.session.execute(
        select(func.count()).select_from(model).where(model.extra.has_key(inp.key))  # type: ignore[attr-defined]
    ).scalar_one()
    over = current_overrides(ctx)
    doc_over = copy.deepcopy((over.get("fields") or {}).get(inp.doc) or {})
    if inp.remove:
        if inp.key not in (doc_over.get("properties") or {}):
            raise InvalidState(f"{inp.key} comes from the industry pack or does not exist, so it cannot be removed")
        if used:
            raise InvalidState(f"{count(used, inp.doc + ' record')} have a value in {inp.key}; clear those first")
        del doc_over["properties"][inp.key]
        fields = {**(over.get("fields") or {}), inp.doc: doc_over}
        update_overrides(ctx, {**over, "fields": fields}, inp.reason, replace=True)
        return {"id": inp.key, "status": "removed"}
    current = (ctx.config.fields.get(inp.doc) or {}).get("properties", {}).get(inp.key)
    schema = _schema(inp)
    if current and used and current.get("type") != schema["type"]:
        raise InvalidState(
            f"{count(used, inp.doc + ' record')} already hold {inp.key} as {current.get('type')}; keep that type"
        )
    patch: dict[str, Any] = {"fields": {inp.doc: {"properties": {inp.key: schema}}}}
    if not ctx.config.fields.get(inp.doc):
        patch["fields"][inp.doc] |= {"type": "object", "additionalProperties": False}
    update_overrides(ctx, patch, inp.reason)
    return {"id": inp.key, "status": "changed" if current else "added", "schema": schema}


__all__ = ["apply_setup", "has_books", "set_approval_rule", "set_custom_field", "update_settings", "validated"]
