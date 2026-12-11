"""Manufacturing: bills of materials, work orders, their materials and the production log.

Revision ID: 0005
Revises: 0004
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

_POLICY = "tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_TABLES = ("boms", "bom_lines", "work_orders", "work_order_materials", "production_logs")


revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "boms",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("item_id", sa.UUID(), nullable=False),
        sa.Column("output_qty", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("conversion_cost", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], name=op.f("fk_boms_item_id_items")),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_boms_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_boms")),
        sa.UniqueConstraint("tenant_id", "code", name=op.f("uq_boms_tenant_id")),
    )
    op.create_index(op.f("ix_boms_item_id"), "boms", ["item_id"], unique=False)
    op.create_index(op.f("ix_boms_tenant_id"), "boms", ["tenant_id"], unique=False)
    op.create_table(
        "bom_lines",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("bom_id", sa.UUID(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.UUID(), nullable=False),
        sa.Column("qty", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("scrap_pct", sa.Numeric(precision=6, scale=2), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["bom_id"], ["boms.id"], name=op.f("fk_bom_lines_bom_id_boms"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], name=op.f("fk_bom_lines_item_id_items")),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_bom_lines_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_bom_lines")),
    )
    op.create_index(op.f("ix_bom_lines_bom_id"), "bom_lines", ["bom_id"], unique=False)
    op.create_index(op.f("ix_bom_lines_tenant_id"), "bom_lines", ["tenant_id"], unique=False)
    op.create_table(
        "work_orders",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("number", sa.String(length=40), nullable=False),
        sa.Column("bom_id", sa.UUID(), nullable=False),
        sa.Column("item_id", sa.UUID(), nullable=False),
        sa.Column("qty", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("qty_done", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("materials_warehouse_id", sa.UUID(), nullable=False),
        sa.Column("finished_warehouse_id", sa.UUID(), nullable=False),
        sa.Column("sales_order_id", sa.UUID(), nullable=True),
        sa.Column("material_cost", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("material_absorbed", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("conversion_absorbed", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("variance", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["bom_id"], ["boms.id"], name=op.f("fk_work_orders_bom_id_boms")),
        sa.ForeignKeyConstraint(
            ["finished_warehouse_id"], ["warehouses.id"], name=op.f("fk_work_orders_finished_warehouse_id_warehouses")
        ),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], name=op.f("fk_work_orders_item_id_items")),
        sa.ForeignKeyConstraint(
            ["materials_warehouse_id"], ["warehouses.id"], name=op.f("fk_work_orders_materials_warehouse_id_warehouses")
        ),
        sa.ForeignKeyConstraint(
            ["sales_order_id"], ["sales_orders.id"], name=op.f("fk_work_orders_sales_order_id_sales_orders")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_work_orders_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_work_orders")),
        sa.UniqueConstraint("tenant_id", "number", name=op.f("uq_work_orders_tenant_id")),
    )
    op.create_index(op.f("ix_work_orders_due_date"), "work_orders", ["due_date"], unique=False)
    op.create_index(op.f("ix_work_orders_item_id"), "work_orders", ["item_id"], unique=False)
    op.create_index(op.f("ix_work_orders_status"), "work_orders", ["status"], unique=False)
    op.create_index(op.f("ix_work_orders_tenant_id"), "work_orders", ["tenant_id"], unique=False)
    op.create_table(
        "production_logs",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("work_order_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("item_id", sa.UUID(), nullable=True),
        sa.Column("qty", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("value", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("batch_no", sa.String(length=40), nullable=True),
        sa.Column("journal_entry_id", sa.UUID(), nullable=True),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], name=op.f("fk_production_logs_item_id_items")),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_production_logs_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["work_order_id"], ["work_orders.id"], name=op.f("fk_production_logs_work_order_id_work_orders")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_production_logs")),
    )
    op.create_index(op.f("ix_production_logs_tenant_id"), "production_logs", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_production_logs_work_order_id"), "production_logs", ["work_order_id"], unique=False)
    op.create_table(
        "work_order_materials",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("work_order_id", sa.UUID(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.UUID(), nullable=False),
        sa.Column("required_qty", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("issued_qty", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("issued_value", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], name=op.f("fk_work_order_materials_item_id_items")),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_work_order_materials_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["work_order_id"],
            ["work_orders.id"],
            name=op.f("fk_work_order_materials_work_order_id_work_orders"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_work_order_materials")),
    )
    op.create_index(op.f("ix_work_order_materials_tenant_id"), "work_order_materials", ["tenant_id"], unique=False)
    op.create_index(
        op.f("ix_work_order_materials_work_order_id"), "work_order_materials", ["work_order_id"], unique=False
    )
    for t in _TABLES:
        op.execute(
            f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY; ALTER TABLE {t} FORCE ROW LEVEL SECURITY; "
            f"CREATE POLICY tenant_isolation ON {t} USING ({_POLICY}) WITH CHECK ({_POLICY});"
        )
    # The production log is a record, like the stock ledger: corrections are new rows.
    op.execute(
        "CREATE TRIGGER append_only BEFORE UPDATE OR DELETE ON production_logs "
        "FOR EACH ROW EXECUTE FUNCTION helmos_append_only();"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS append_only ON production_logs;")
    op.drop_index(op.f("ix_work_order_materials_work_order_id"), table_name="work_order_materials")
    op.drop_index(op.f("ix_work_order_materials_tenant_id"), table_name="work_order_materials")
    op.drop_table("work_order_materials")
    op.drop_index(op.f("ix_production_logs_work_order_id"), table_name="production_logs")
    op.drop_index(op.f("ix_production_logs_tenant_id"), table_name="production_logs")
    op.drop_table("production_logs")
    op.drop_index(op.f("ix_work_orders_tenant_id"), table_name="work_orders")
    op.drop_index(op.f("ix_work_orders_status"), table_name="work_orders")
    op.drop_index(op.f("ix_work_orders_item_id"), table_name="work_orders")
    op.drop_index(op.f("ix_work_orders_due_date"), table_name="work_orders")
    op.drop_table("work_orders")
    op.drop_index(op.f("ix_bom_lines_tenant_id"), table_name="bom_lines")
    op.drop_index(op.f("ix_bom_lines_bom_id"), table_name="bom_lines")
    op.drop_table("bom_lines")
    op.drop_index(op.f("ix_boms_tenant_id"), table_name="boms")
    op.drop_index(op.f("ix_boms_item_id"), table_name="boms")
    op.drop_table("boms")
