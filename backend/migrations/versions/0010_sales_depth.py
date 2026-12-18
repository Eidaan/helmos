"""Sales depth: credit notes, debit notes, freight and packing charges, clearing of credit.

Revision ID: 0010
Revises: 0009
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

_POLICY = "tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_TABLES = ("credit_notes", "sales_invoice_charges", "credit_note_allocations", "credit_note_lines")


revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "credit_notes",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("number", sa.String(length=40), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("customer_id", sa.UUID(), nullable=False),
        sa.Column("invoice_id", sa.UUID(), nullable=False),
        sa.Column("place_of_supply", sa.String(length=2), nullable=False),
        sa.Column("reason", sa.String(length=20), nullable=False),
        sa.Column("restock", sa.Boolean(), nullable=False),
        sa.Column("warehouse_id", sa.UUID(), nullable=True),
        sa.Column("subtotal", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("cgst", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("sgst", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("igst", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("round_off", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("grand_total", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("unapplied", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("journal_entry_id", sa.UUID(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["customer_id"], ["customers.id"], name=op.f("fk_credit_notes_customer_id_customers")),
        sa.ForeignKeyConstraint(
            ["invoice_id"], ["sales_invoices.id"], name=op.f("fk_credit_notes_invoice_id_sales_invoices")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_credit_notes_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["warehouse_id"], ["warehouses.id"], name=op.f("fk_credit_notes_warehouse_id_warehouses")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_credit_notes")),
        sa.UniqueConstraint("tenant_id", "number", name=op.f("uq_credit_notes_tenant_id")),
    )
    op.create_index(op.f("ix_credit_notes_customer_id"), "credit_notes", ["customer_id"], unique=False)
    op.create_index(op.f("ix_credit_notes_date"), "credit_notes", ["date"], unique=False)
    op.create_index(op.f("ix_credit_notes_invoice_id"), "credit_notes", ["invoice_id"], unique=False)
    op.create_index(op.f("ix_credit_notes_status"), "credit_notes", ["status"], unique=False)
    op.create_index(op.f("ix_credit_notes_tenant_id"), "credit_notes", ["tenant_id"], unique=False)
    op.create_table(
        "sales_invoice_charges",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("invoice_id", sa.UUID(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("description", sa.String(length=120), nullable=False),
        sa.Column("gst_rate", sa.Numeric(precision=7, scale=3), nullable=False),
        sa.Column("taxable", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("cgst", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("sgst", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("igst", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["invoice_id"],
            ["sales_invoices.id"],
            name=op.f("fk_sales_invoice_charges_invoice_id_sales_invoices"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_sales_invoice_charges_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sales_invoice_charges")),
    )
    op.create_index(op.f("ix_sales_invoice_charges_invoice_id"), "sales_invoice_charges", ["invoice_id"], unique=False)
    op.create_index(op.f("ix_sales_invoice_charges_tenant_id"), "sales_invoice_charges", ["tenant_id"], unique=False)
    op.create_table(
        "credit_note_allocations",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("note_id", sa.UUID(), nullable=False),
        sa.Column("invoice_id", sa.UUID(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["invoice_id"], ["sales_invoices.id"], name=op.f("fk_credit_note_allocations_invoice_id_sales_invoices")
        ),
        sa.ForeignKeyConstraint(
            ["note_id"],
            ["credit_notes.id"],
            name=op.f("fk_credit_note_allocations_note_id_credit_notes"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_credit_note_allocations_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_credit_note_allocations")),
    )
    op.create_index(
        op.f("ix_credit_note_allocations_invoice_id"), "credit_note_allocations", ["invoice_id"], unique=False
    )
    op.create_index(op.f("ix_credit_note_allocations_note_id"), "credit_note_allocations", ["note_id"], unique=False)
    op.create_index(
        op.f("ix_credit_note_allocations_tenant_id"), "credit_note_allocations", ["tenant_id"], unique=False
    )
    op.create_table(
        "credit_note_lines",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("note_id", sa.UUID(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("invoice_line_id", sa.UUID(), nullable=False),
        sa.Column("item_id", sa.UUID(), nullable=False),
        sa.Column("description", sa.String(length=300), nullable=False),
        sa.Column("hsn", sa.String(length=8), nullable=False),
        sa.Column("qty", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("rate", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("gst_rate", sa.Numeric(precision=7, scale=3), nullable=False),
        sa.Column("taxable", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("cgst", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("sgst", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("igst", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("cost", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["invoice_line_id"],
            ["sales_invoice_lines.id"],
            name=op.f("fk_credit_note_lines_invoice_line_id_sales_invoice_lines"),
        ),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], name=op.f("fk_credit_note_lines_item_id_items")),
        sa.ForeignKeyConstraint(
            ["note_id"], ["credit_notes.id"], name=op.f("fk_credit_note_lines_note_id_credit_notes"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_credit_note_lines_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_credit_note_lines")),
    )
    op.create_index(op.f("ix_credit_note_lines_note_id"), "credit_note_lines", ["note_id"], unique=False)
    op.create_index(op.f("ix_credit_note_lines_tenant_id"), "credit_note_lines", ["tenant_id"], unique=False)
    op.add_column("payment_allocations", sa.Column("date", sa.Date(), nullable=True))
    op.add_column(
        "sales_invoices", sa.Column("doc_kind", sa.String(length=12), server_default="invoice", nullable=False)
    )
    op.add_column("sales_invoices", sa.Column("against_invoice_id", sa.UUID(), nullable=True))
    op.add_column("sales_invoices", sa.Column("reason", sa.String(length=40), server_default="", nullable=False))
    op.create_index(
        op.f("ix_sales_invoices_against_invoice_id"), "sales_invoices", ["against_invoice_id"], unique=False
    )
    op.create_foreign_key(
        op.f("fk_sales_invoices_against_invoice_id_sales_invoices"),
        "sales_invoices",
        "sales_invoices",
        ["against_invoice_id"],
        ["id"],
    )

    for t in _TABLES:
        op.execute(
            f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY; ALTER TABLE {t} FORCE ROW LEVEL SECURITY; "
            f"CREATE POLICY tenant_isolation ON {t} USING ({_POLICY}) WITH CHECK ({_POLICY});"
        )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_sales_invoices_against_invoice_id_sales_invoices"), "sales_invoices", type_="foreignkey"
    )
    op.drop_index(op.f("ix_sales_invoices_against_invoice_id"), table_name="sales_invoices")
    op.drop_column("sales_invoices", "reason")
    op.drop_column("sales_invoices", "against_invoice_id")
    op.drop_column("sales_invoices", "doc_kind")
    op.drop_column("payment_allocations", "date")
    op.drop_index(op.f("ix_credit_note_lines_tenant_id"), table_name="credit_note_lines")
    op.drop_index(op.f("ix_credit_note_lines_note_id"), table_name="credit_note_lines")
    op.drop_table("credit_note_lines")
    op.drop_index(op.f("ix_credit_note_allocations_tenant_id"), table_name="credit_note_allocations")
    op.drop_index(op.f("ix_credit_note_allocations_note_id"), table_name="credit_note_allocations")
    op.drop_index(op.f("ix_credit_note_allocations_invoice_id"), table_name="credit_note_allocations")
    op.drop_table("credit_note_allocations")
    op.drop_index(op.f("ix_sales_invoice_charges_tenant_id"), table_name="sales_invoice_charges")
    op.drop_index(op.f("ix_sales_invoice_charges_invoice_id"), table_name="sales_invoice_charges")
    op.drop_table("sales_invoice_charges")
    op.drop_index(op.f("ix_credit_notes_tenant_id"), table_name="credit_notes")
    op.drop_index(op.f("ix_credit_notes_status"), table_name="credit_notes")
    op.drop_index(op.f("ix_credit_notes_invoice_id"), table_name="credit_notes")
    op.drop_index(op.f("ix_credit_notes_date"), table_name="credit_notes")
    op.drop_index(op.f("ix_credit_notes_customer_id"), table_name="credit_notes")
    op.drop_table("credit_notes")
