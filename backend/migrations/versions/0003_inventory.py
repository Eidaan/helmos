"""Inventory: warehouses, batches, stock entries, the stock ledger and item stock settings.

Revision ID: 0003
Revises: 0002
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

_POLICY = "tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_TABLES = ("warehouses", "batches", "stock_bins", "stock_entries", "stock_entry_lines", "stock_moves", "stock_lots")

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "warehouses",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("address", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_warehouses_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_warehouses")),
        sa.UniqueConstraint("tenant_id", "code", name=op.f("uq_warehouses_tenant_id")),
    )
    op.create_index(op.f("ix_warehouses_tenant_id"), "warehouses", ["tenant_id"], unique=False)
    op.create_table(
        "batches",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("item_id", sa.UUID(), nullable=False),
        sa.Column("number", sa.String(length=40), nullable=False),
        sa.Column("mfg_date", sa.Date(), nullable=True),
        sa.Column("expiry_date", sa.Date(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], name=op.f("fk_batches_item_id_items")),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_batches_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_batches")),
        sa.UniqueConstraint("tenant_id", "item_id", "number", name=op.f("uq_batches_tenant_id")),
    )
    op.create_index(op.f("ix_batches_expiry_date"), "batches", ["expiry_date"], unique=False)
    op.create_index(op.f("ix_batches_item_id"), "batches", ["item_id"], unique=False)
    op.create_index(op.f("ix_batches_tenant_id"), "batches", ["tenant_id"], unique=False)
    op.create_table(
        "stock_bins",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("item_id", sa.UUID(), nullable=False),
        sa.Column("warehouse_id", sa.UUID(), nullable=False),
        sa.Column("qty", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("value", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("last_date", sa.Date(), nullable=True),
        sa.Column("last_seq", sa.BigInteger(), nullable=True),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.CheckConstraint("qty >= 0", name=op.f("ck_stock_bins_qty_not_negative")),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], name=op.f("fk_stock_bins_item_id_items")),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_stock_bins_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["warehouse_id"], ["warehouses.id"], name=op.f("fk_stock_bins_warehouse_id_warehouses")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stock_bins")),
        sa.UniqueConstraint("tenant_id", "item_id", "warehouse_id", name=op.f("uq_stock_bins_tenant_id")),
    )
    op.create_index(op.f("ix_stock_bins_item_id"), "stock_bins", ["item_id"], unique=False)
    op.create_index(op.f("ix_stock_bins_tenant_id"), "stock_bins", ["tenant_id"], unique=False)
    op.create_table(
        "stock_entries",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("number", sa.String(length=40), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("purpose", sa.String(length=20), nullable=True),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("from_warehouse_id", sa.UUID(), nullable=True),
        sa.Column("to_warehouse_id", sa.UUID(), nullable=True),
        sa.Column("supplier", sa.String(length=200), nullable=False),
        sa.Column("reference", sa.String(length=80), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("value", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("journal_entry_id", sa.UUID(), nullable=True),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["from_warehouse_id"], ["warehouses.id"], name=op.f("fk_stock_entries_from_warehouse_id_warehouses")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_stock_entries_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["to_warehouse_id"], ["warehouses.id"], name=op.f("fk_stock_entries_to_warehouse_id_warehouses")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stock_entries")),
        sa.UniqueConstraint("tenant_id", "number", name=op.f("uq_stock_entries_tenant_id")),
    )
    op.create_index(op.f("ix_stock_entries_kind"), "stock_entries", ["kind"], unique=False)
    op.create_index(op.f("ix_stock_entries_status"), "stock_entries", ["status"], unique=False)
    op.create_index(op.f("ix_stock_entries_tenant_id"), "stock_entries", ["tenant_id"], unique=False)
    op.create_table(
        "stock_entry_lines",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("entry_id", sa.UUID(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.UUID(), nullable=False),
        sa.Column("qty", sa.Numeric(precision=18, scale=3), nullable=True),
        sa.Column("counted_qty", sa.Numeric(precision=18, scale=3), nullable=True),
        sa.Column("rate", sa.Numeric(precision=18, scale=4), nullable=True),
        sa.Column("batch_no", sa.String(length=40), nullable=True),
        sa.Column("mfg_date", sa.Date(), nullable=True),
        sa.Column("expiry_date", sa.Date(), nullable=True),
        sa.Column("value", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["entry_id"],
            ["stock_entries.id"],
            name=op.f("fk_stock_entry_lines_entry_id_stock_entries"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], name=op.f("fk_stock_entry_lines_item_id_items")),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_stock_entry_lines_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stock_entry_lines")),
    )
    op.create_index(op.f("ix_stock_entry_lines_entry_id"), "stock_entry_lines", ["entry_id"], unique=False)
    op.create_index(op.f("ix_stock_entry_lines_tenant_id"), "stock_entry_lines", ["tenant_id"], unique=False)
    op.create_table(
        "stock_moves",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("item_id", sa.UUID(), nullable=False),
        sa.Column("warehouse_id", sa.UUID(), nullable=False),
        sa.Column("batch_id", sa.UUID(), nullable=True),
        sa.Column("qty", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("rate", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("value", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("balance_qty", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("balance_value", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("source_type", sa.String(length=30), nullable=False),
        sa.Column("source_id", sa.UUID(), nullable=False),
        sa.Column("source_line_id", sa.UUID(), nullable=True),
        sa.Column("reverses_id", sa.UUID(), nullable=True),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["batch_id"], ["batches.id"], name=op.f("fk_stock_moves_batch_id_batches")),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], name=op.f("fk_stock_moves_item_id_items")),
        sa.ForeignKeyConstraint(
            ["reverses_id"], ["stock_moves.id"], name=op.f("fk_stock_moves_reverses_id_stock_moves")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_stock_moves_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["warehouse_id"], ["warehouses.id"], name=op.f("fk_stock_moves_warehouse_id_warehouses")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stock_moves")),
        sa.UniqueConstraint("seq", name=op.f("uq_stock_moves_seq")),
    )
    op.create_index(op.f("ix_stock_moves_date"), "stock_moves", ["date"], unique=False)
    op.create_index(op.f("ix_stock_moves_item_id"), "stock_moves", ["item_id"], unique=False)
    op.create_index(op.f("ix_stock_moves_source_id"), "stock_moves", ["source_id"], unique=False)
    op.create_index(op.f("ix_stock_moves_tenant_id"), "stock_moves", ["tenant_id"], unique=False)
    op.create_index(op.f("ix_stock_moves_warehouse_id"), "stock_moves", ["warehouse_id"], unique=False)
    op.create_table(
        "stock_lots",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("item_id", sa.UUID(), nullable=False),
        sa.Column("warehouse_id", sa.UUID(), nullable=False),
        sa.Column("batch_id", sa.UUID(), nullable=True),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("rate", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("qty_in", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("qty_left", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("move_id", sa.UUID(), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.CheckConstraint("qty_left >= 0 AND qty_left <= qty_in", name=op.f("ck_stock_lots_qty_left_in_range")),
        sa.ForeignKeyConstraint(["batch_id"], ["batches.id"], name=op.f("fk_stock_lots_batch_id_batches")),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], name=op.f("fk_stock_lots_item_id_items")),
        sa.ForeignKeyConstraint(["move_id"], ["stock_moves.id"], name=op.f("fk_stock_lots_move_id_stock_moves")),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_stock_lots_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["warehouse_id"], ["warehouses.id"], name=op.f("fk_stock_lots_warehouse_id_warehouses")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stock_lots")),
    )
    op.create_index(op.f("ix_stock_lots_item_id"), "stock_lots", ["item_id"], unique=False)
    op.create_index(op.f("ix_stock_lots_tenant_id"), "stock_lots", ["tenant_id"], unique=False)
    op.add_column("deliveries", sa.Column("warehouse_id", sa.UUID(), nullable=True))
    op.add_column("deliveries", sa.Column("journal_entry_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_deliveries_warehouse_id_warehouses"), "deliveries", "warehouses", ["warehouse_id"], ["id"]
    )
    op.add_column("delivery_lines", sa.Column("batch_no", sa.String(length=40), nullable=True))
    op.add_column("delivery_lines", sa.Column("cost", sa.Numeric(precision=18, scale=2), nullable=True))
    op.add_column("items", sa.Column("is_stock_item", sa.Boolean(), server_default=sa.true(), nullable=False))
    op.add_column("items", sa.Column("has_batch", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("items", sa.Column("shelf_life_days", sa.Integer(), nullable=True))
    op.add_column("items", sa.Column("reorder_level", sa.Numeric(precision=18, scale=3), nullable=True))
    op.add_column("items", sa.Column("reorder_qty", sa.Numeric(precision=18, scale=3), nullable=True))
    op.add_column("items", sa.Column("lead_time_days", sa.Integer(), nullable=True))
    for t in _TABLES:
        op.execute(
            f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY; ALTER TABLE {t} FORCE ROW LEVEL SECURITY; "
            f"CREATE POLICY tenant_isolation ON {t} USING ({_POLICY}) WITH CHECK ({_POLICY});"
        )
    # The stock ledger is append-only, like the journal: corrections are reversing moves.
    op.execute(
        "CREATE TRIGGER append_only BEFORE UPDATE OR DELETE ON stock_moves "
        "FOR EACH ROW EXECUTE FUNCTION helmos_append_only();"
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS append_only ON stock_moves;")
    op.drop_column("items", "lead_time_days")
    op.drop_column("items", "reorder_qty")
    op.drop_column("items", "reorder_level")
    op.drop_column("items", "shelf_life_days")
    op.drop_column("items", "has_batch")
    op.drop_column("items", "is_stock_item")
    op.drop_column("delivery_lines", "cost")
    op.drop_column("delivery_lines", "batch_no")
    op.drop_constraint(op.f("fk_deliveries_warehouse_id_warehouses"), "deliveries", type_="foreignkey")
    op.drop_column("deliveries", "journal_entry_id")
    op.drop_column("deliveries", "warehouse_id")
    op.drop_index(op.f("ix_stock_lots_tenant_id"), table_name="stock_lots")
    op.drop_index(op.f("ix_stock_lots_item_id"), table_name="stock_lots")
    op.drop_table("stock_lots")
    op.drop_index(op.f("ix_stock_moves_warehouse_id"), table_name="stock_moves")
    op.drop_index(op.f("ix_stock_moves_tenant_id"), table_name="stock_moves")
    op.drop_index(op.f("ix_stock_moves_source_id"), table_name="stock_moves")
    op.drop_index(op.f("ix_stock_moves_item_id"), table_name="stock_moves")
    op.drop_index(op.f("ix_stock_moves_date"), table_name="stock_moves")
    op.drop_table("stock_moves")
    op.drop_index(op.f("ix_stock_entry_lines_tenant_id"), table_name="stock_entry_lines")
    op.drop_index(op.f("ix_stock_entry_lines_entry_id"), table_name="stock_entry_lines")
    op.drop_table("stock_entry_lines")
    op.drop_index(op.f("ix_stock_entries_tenant_id"), table_name="stock_entries")
    op.drop_index(op.f("ix_stock_entries_status"), table_name="stock_entries")
    op.drop_index(op.f("ix_stock_entries_kind"), table_name="stock_entries")
    op.drop_table("stock_entries")
    op.drop_index(op.f("ix_stock_bins_tenant_id"), table_name="stock_bins")
    op.drop_index(op.f("ix_stock_bins_item_id"), table_name="stock_bins")
    op.drop_table("stock_bins")
    op.drop_index(op.f("ix_batches_tenant_id"), table_name="batches")
    op.drop_index(op.f("ix_batches_item_id"), table_name="batches")
    op.drop_index(op.f("ix_batches_expiry_date"), table_name="batches")
    op.drop_table("batches")
    op.drop_index(op.f("ix_warehouses_tenant_id"), table_name="warehouses")
    op.drop_table("warehouses")
