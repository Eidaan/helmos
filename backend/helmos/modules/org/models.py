"""A finance head's acceptance of a segregation-of-duties clash for one person, with the
mitigating control that covers it and the date it must be looked at again."""

from __future__ import annotations

import datetime as dt
import uuid
from datetime import datetime

from sqlalchemy import Date, DateTime, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ...kernel.base import Base, TenantMixin, created_at, uuid_pk


class SodAcceptance(TenantMixin, Base):
    __tablename__ = "sod_acceptances"
    __table_args__ = (UniqueConstraint("tenant_id", "subject", "rule_id", name="uq_sod_acceptances_subject_rule"),)
    id: Mapped[uuid.UUID] = uuid_pk()
    subject: Mapped[str] = mapped_column(String(80), nullable=False)  # user:<id> or agent:<name>
    rule_id: Mapped[str] = mapped_column(String(60), nullable=False)
    mitigation: Mapped[str] = mapped_column(Text, nullable=False)
    review_by: Mapped[dt.date] = mapped_column(Date, nullable=False)
    accepted_by: Mapped[str] = mapped_column(String(80), nullable=False)
    accepted_at: Mapped[datetime] = created_at()
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by: Mapped[str | None] = mapped_column(String(80))
