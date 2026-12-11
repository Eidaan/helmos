"""Connectors: bank statements and their lines, and a record of every file imported.

Revision ID: 0008
Revises: 0007
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

_POLICY = "tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_TABLES = ("bank_statements", "bank_lines", "import_runs")

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "bank_statements",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("account_code", sa.String(length=20), nullable=False),
        sa.Column("filename", sa.String(length=200), nullable=False),
        sa.Column("from_date", sa.Date(), nullable=False),
        sa.Column("to_date", sa.Date(), nullable=False),
        sa.Column("opening_balance", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("closing_balance", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("total_in", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("total_out", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("balance_breaks", sa.Integer(), nullable=False),
        sa.Column("imported_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_bank_statements_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_bank_statements")),
    )
    op.create_index(op.f("ix_bank_statements_account_code"), "bank_statements", ["account_code"], unique=False)
    op.create_index(op.f("ix_bank_statements_tenant_id"), "bank_statements", ["tenant_id"], unique=False)
    op.create_table(
        "import_runs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("filename", sa.String(length=200), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("summary", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("imported_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_import_runs_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_runs")),
        sa.UniqueConstraint("tenant_id", "kind", "sha256", name=op.f("uq_import_runs_tenant_id")),
    )
    op.create_index(op.f("ix_import_runs_tenant_id"), "import_runs", ["tenant_id"], unique=False)
    op.create_table(
        "bank_lines",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("statement_id", sa.UUID(), nullable=False),
        sa.Column("account_code", sa.String(length=20), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("narration", sa.Text(), nullable=False),
        sa.Column("reference", sa.String(length=80), nullable=False),
        sa.Column("money_in", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("money_out", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("balance", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("journal_line_id", sa.UUID(), nullable=True),
        sa.Column("matched_how", sa.String(length=10), nullable=True),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("decided_by", sa.String(length=80), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["journal_line_id"], ["journal_lines.id"], name=op.f("fk_bank_lines_journal_line_id_journal_lines")
        ),
        sa.ForeignKeyConstraint(
            ["statement_id"],
            ["bank_statements.id"],
            name=op.f("fk_bank_lines_statement_id_bank_statements"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_bank_lines_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_bank_lines")),
        sa.UniqueConstraint("tenant_id", "account_code", "fingerprint", name="uq_bank_lines_fingerprint"),
        sa.UniqueConstraint("tenant_id", "journal_line_id", name="uq_bank_lines_journal_line"),
    )
    op.create_index(op.f("ix_bank_lines_date"), "bank_lines", ["date"], unique=False)
    op.create_index(op.f("ix_bank_lines_statement_id"), "bank_lines", ["statement_id"], unique=False)
    op.create_index(op.f("ix_bank_lines_status"), "bank_lines", ["status"], unique=False)
    op.create_index(op.f("ix_bank_lines_tenant_id"), "bank_lines", ["tenant_id"], unique=False)
    for t in _TABLES:
        op.execute(
            f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY; ALTER TABLE {t} FORCE ROW LEVEL SECURITY; "
            f"CREATE POLICY tenant_isolation ON {t} USING ({_POLICY}) WITH CHECK ({_POLICY});"
        )


def downgrade() -> None:
    op.drop_index(op.f("ix_bank_lines_tenant_id"), table_name="bank_lines")
    op.drop_index(op.f("ix_bank_lines_status"), table_name="bank_lines")
    op.drop_index(op.f("ix_bank_lines_statement_id"), table_name="bank_lines")
    op.drop_index(op.f("ix_bank_lines_date"), table_name="bank_lines")
    op.drop_table("bank_lines")
    op.drop_index(op.f("ix_import_runs_tenant_id"), table_name="import_runs")
    op.drop_table("import_runs")
    op.drop_index(op.f("ix_bank_statements_tenant_id"), table_name="bank_statements")
    op.drop_index(op.f("ix_bank_statements_account_code"), table_name="bank_statements")
    op.drop_table("bank_statements")
