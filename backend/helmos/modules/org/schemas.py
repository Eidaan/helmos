"""Inputs for access commands."""

from __future__ import annotations

import datetime as dt
import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class AddMember(_In):
    """Give someone who already has a Helmos account access to this company with these roles."""

    email: str = Field(max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    roles: list[str] = Field(min_length=1, max_length=6)
    reason: str = Field(min_length=3, max_length=500)

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.lower()


class SetRoles(_In):
    user_id: uuid.UUID
    roles: list[str] = Field(min_length=1, max_length=6)
    reason: str = Field(min_length=3, max_length=500)


class RemoveMember(_In):
    user_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=500)


class SignOutMember(_In):
    user_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=500)


class AcceptRisk(_In):
    """Accept one duty clash for one person (``user:<id>``) or agent (``agent:<name>``): name the
    control that covers it and when it is to be looked at again."""

    subject: str = Field(pattern=r"^(user:[0-9a-f-]{36}|agent:[a-z_]{2,40})$")
    rule_id: str = Field(max_length=60)
    mitigation: str = Field(min_length=10, max_length=1000)
    review_by: dt.date


class RevokeAcceptance(_In):
    acceptance_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=500)
