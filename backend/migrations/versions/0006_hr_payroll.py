"""HR and payroll: employees, salary history, leave, payroll runs and lines, statutory payments.

Revision ID: 0006
Revises: 0005
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

_POLICY = "tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_TABLES = ("employees", "salary_structures", "leave_entries", "payroll_runs", "payroll_lines", "statutory_payments")
_APPEND_ONLY = ("salary_structures", "statutory_payments")


revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "employees",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("email", sa.String(length=200), nullable=True),
        sa.Column("department", sa.String(length=80), nullable=False),
        sa.Column("designation", sa.String(length=80), nullable=False),
        sa.Column("manager_id", sa.UUID(), nullable=True),
        sa.Column("join_date", sa.Date(), nullable=False),
        sa.Column("exit_date", sa.Date(), nullable=True),
        sa.Column("exit_reason", sa.Text(), nullable=False),
        sa.Column("state_code", sa.String(length=2), nullable=False),
        sa.Column("gender", sa.String(length=10), nullable=True),
        sa.Column("pan", sa.String(length=10), nullable=True),
        sa.Column("uan", sa.String(length=12), nullable=True),
        sa.Column("esic_no", sa.String(length=17), nullable=True),
        sa.Column("pf_member", sa.Boolean(), nullable=False),
        sa.Column("esi_member", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["manager_id"], ["employees.id"], name=op.f("fk_employees_manager_id_employees")),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_employees_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_employees")),
        sa.UniqueConstraint("tenant_id", "code", name=op.f("uq_employees_tenant_id")),
    )
    op.create_index(op.f("ix_employees_tenant_id"), "employees", ["tenant_id"], unique=False)
    op.create_table(
        "leave_entries",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("employee_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("from_date", sa.Date(), nullable=False),
        sa.Column("to_date", sa.Date(), nullable=False),
        sa.Column("half_day", sa.Boolean(), nullable=False),
        sa.Column("days", sa.Numeric(precision=5, scale=1), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("decided_by", sa.String(length=80), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_note", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], name=op.f("fk_leave_entries_employee_id_employees")),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_leave_entries_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_leave_entries")),
    )
    op.create_index(op.f("ix_leave_entries_employee_id"), "leave_entries", ["employee_id"], unique=False)
    op.create_index(op.f("ix_leave_entries_tenant_id"), "leave_entries", ["tenant_id"], unique=False)
    op.create_table(
        "payroll_runs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("number", sa.String(length=30), nullable=False),
        sa.Column("period", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("gross", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("deductions", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("net", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("employer_cost", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("journal_entry_id", sa.UUID(), nullable=True),
        sa.Column("paid_journal_id", sa.UUID(), nullable=True),
        sa.Column("paid_on", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["journal_entry_id"], ["journal_entries.id"], name=op.f("fk_payroll_runs_journal_entry_id_journal_entries")
        ),
        sa.ForeignKeyConstraint(
            ["paid_journal_id"], ["journal_entries.id"], name=op.f("fk_payroll_runs_paid_journal_id_journal_entries")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_payroll_runs_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payroll_runs")),
        sa.UniqueConstraint("tenant_id", "number", name=op.f("uq_payroll_runs_tenant_id")),
    )
    op.create_index(op.f("ix_payroll_runs_period"), "payroll_runs", ["period"], unique=False)
    op.create_index(op.f("ix_payroll_runs_tenant_id"), "payroll_runs", ["tenant_id"], unique=False)
    op.create_table(
        "salary_structures",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("employee_id", sa.UUID(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("basic", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("hra", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("special", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("other", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["employee_id"], ["employees.id"], name=op.f("fk_salary_structures_employee_id_employees")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_salary_structures_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_salary_structures")),
        sa.UniqueConstraint("tenant_id", "employee_id", "effective_from", name=op.f("uq_salary_structures_tenant_id")),
    )
    op.create_index(op.f("ix_salary_structures_employee_id"), "salary_structures", ["employee_id"], unique=False)
    op.create_index(op.f("ix_salary_structures_tenant_id"), "salary_structures", ["tenant_id"], unique=False)
    op.create_table(
        "statutory_payments",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("period", sa.Date(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("paid_on", sa.Date(), nullable=False),
        sa.Column("reference", sa.String(length=60), nullable=False),
        sa.Column("journal_entry_id", sa.UUID(), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["journal_entry_id"],
            ["journal_entries.id"],
            name=op.f("fk_statutory_payments_journal_entry_id_journal_entries"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_statutory_payments_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_statutory_payments")),
    )
    op.create_index(op.f("ix_statutory_payments_tenant_id"), "statutory_payments", ["tenant_id"], unique=False)
    op.create_table(
        "payroll_lines",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("employee_id", sa.UUID(), nullable=False),
        sa.Column("days_in_month", sa.Integer(), nullable=False),
        sa.Column("payable_days", sa.Numeric(precision=5, scale=1), nullable=False),
        sa.Column("lop_days", sa.Numeric(precision=5, scale=1), nullable=False),
        sa.Column("basic", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("hra", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("special", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("other", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("gross", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("pf_wage", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("pf_employee", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("esi_employee", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("pt", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("tds", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("net", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("pf_employer_eps", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("pf_employer_epf", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("pf_admin", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("esi_employer", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["employee_id"], ["employees.id"], name=op.f("fk_payroll_lines_employee_id_employees")),
        sa.ForeignKeyConstraint(
            ["run_id"], ["payroll_runs.id"], name=op.f("fk_payroll_lines_run_id_payroll_runs"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_payroll_lines_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payroll_lines")),
    )
    op.create_index(op.f("ix_payroll_lines_run_id"), "payroll_lines", ["run_id"], unique=False)
    op.create_index(op.f("ix_payroll_lines_tenant_id"), "payroll_lines", ["tenant_id"], unique=False)
    for t in _TABLES:
        op.execute(
            f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY; ALTER TABLE {t} FORCE ROW LEVEL SECURITY; "
            f"CREATE POLICY tenant_isolation ON {t} USING ({_POLICY}) WITH CHECK ({_POLICY});"
        )
    # A pay change or a statutory payment is a record: corrections are new rows.
    for t in _APPEND_ONLY:
        op.execute(
            f"CREATE TRIGGER append_only BEFORE UPDATE OR DELETE ON {t} "
            "FOR EACH ROW EXECUTE FUNCTION helmos_append_only();"
        )


def downgrade() -> None:
    for t in _APPEND_ONLY:
        op.execute(f"DROP TRIGGER IF EXISTS append_only ON {t};")
    op.drop_index(op.f("ix_payroll_lines_tenant_id"), table_name="payroll_lines")
    op.drop_index(op.f("ix_payroll_lines_run_id"), table_name="payroll_lines")
    op.drop_table("payroll_lines")
    op.drop_index(op.f("ix_statutory_payments_tenant_id"), table_name="statutory_payments")
    op.drop_table("statutory_payments")
    op.drop_index(op.f("ix_salary_structures_tenant_id"), table_name="salary_structures")
    op.drop_index(op.f("ix_salary_structures_employee_id"), table_name="salary_structures")
    op.drop_table("salary_structures")
    op.drop_index(op.f("ix_payroll_runs_tenant_id"), table_name="payroll_runs")
    op.drop_index(op.f("ix_payroll_runs_period"), table_name="payroll_runs")
    op.drop_table("payroll_runs")
    op.drop_index(op.f("ix_leave_entries_tenant_id"), table_name="leave_entries")
    op.drop_index(op.f("ix_leave_entries_employee_id"), table_name="leave_entries")
    op.drop_table("leave_entries")
    op.drop_index(op.f("ix_employees_tenant_id"), table_name="employees")
    op.drop_table("employees")
