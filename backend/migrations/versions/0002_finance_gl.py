"""Finance and GL: account status and period locks.

Revision ID: 0002
Revises: 0001
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

_POLICY = "tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid"


def upgrade() -> None:
    op.add_column("accounts", sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False))
    op.create_table(
        "gl_period_locks",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("locked_through", sa.Date(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("set_by", sa.String(length=80), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_gl_period_locks_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_gl_period_locks")),
    )
    op.create_index(op.f("ix_gl_period_locks_tenant_id"), "gl_period_locks", ["tenant_id"], unique=False)
    op.execute(
        "ALTER TABLE gl_period_locks ENABLE ROW LEVEL SECURITY; ALTER TABLE gl_period_locks FORCE ROW LEVEL SECURITY; "
        f"CREATE POLICY tenant_isolation ON gl_period_locks USING ({_POLICY}) WITH CHECK ({_POLICY});"
        # Closing history is append-only too, like the entries it protects.
        "CREATE TRIGGER append_only BEFORE UPDATE OR DELETE ON gl_period_locks "
        "FOR EACH ROW EXECUTE FUNCTION helmos_append_only();"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS append_only ON gl_period_locks;")
    op.drop_index(op.f("ix_gl_period_locks_tenant_id"), table_name="gl_period_locks")
    op.drop_table("gl_period_locks")
    op.drop_column("accounts", "is_active")
