"""Procure-to-Pay: suppliers, purchase orders, goods receipts, supplier bills, payments and TDS deposits.

Revision ID: 0009
Revises: 0008
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

_POLICY = "tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid"
_TABLES = (
    "suppliers",
    "tds_deposits",
    "purchase_orders",
    "supplier_payments",
    "goods_receipts",
    "purchase_bills",
    "purchase_order_lines",
    "goods_receipt_lines",
    "purchase_bill_lines",
    "supplier_payment_allocations",
)

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "suppliers",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("code", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("gstin", sa.String(length=15), nullable=True),
        sa.Column("state_code", sa.String(length=2), nullable=False),
        sa.Column("pan", sa.String(length=10), nullable=True),
        sa.Column("email", sa.String(length=320), nullable=True),
        sa.Column("phone", sa.String(length=20), nullable=True),
        sa.Column("address", sa.Text(), nullable=False),
        sa.Column("payment_terms_days", sa.Integer(), nullable=False),
        sa.Column("msme", sa.Boolean(), nullable=False),
        sa.Column("udyam_no", sa.String(length=20), nullable=True),
        sa.Column("tds_section", sa.String(length=10), nullable=True),
        sa.Column("aliases", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("bank_name", sa.String(length=120), nullable=False),
        sa.Column("bank_account", sa.String(length=34), nullable=True),
        sa.Column("bank_ifsc", sa.String(length=11), nullable=True),
        sa.Column("bank_changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("bank_changed_by", sa.String(length=80), nullable=True),
        sa.Column("extra", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_suppliers_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_suppliers")),
        sa.UniqueConstraint("tenant_id", "code", name="uq_suppliers_code"),
    )
    op.create_index(op.f("ix_suppliers_gstin"), "suppliers", ["gstin"], unique=False)
    op.create_index(op.f("ix_suppliers_name"), "suppliers", ["name"], unique=False)
    op.create_index(op.f("ix_suppliers_tenant_id"), "suppliers", ["tenant_id"], unique=False)
    op.create_table(
        "tds_deposits",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("number", sa.String(length=40), nullable=False),
        sa.Column("period", sa.String(length=7), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("challan", sa.String(length=40), nullable=False),
        sa.Column("by_section", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("journal_entry_id", sa.UUID(), nullable=True),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_tds_deposits_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tds_deposits")),
        sa.UniqueConstraint("tenant_id", "number", name="uq_tds_deposits_number"),
    )
    op.create_index(op.f("ix_tds_deposits_period"), "tds_deposits", ["period"], unique=False)
    op.create_index(op.f("ix_tds_deposits_tenant_id"), "tds_deposits", ["tenant_id"], unique=False)
    op.create_table(
        "purchase_orders",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("number", sa.String(length=40), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("supplier_id", sa.UUID(), nullable=False),
        sa.Column("expected_date", sa.Date(), nullable=True),
        sa.Column("warehouse_id", sa.UUID(), nullable=True),
        sa.Column("place_of_supply", sa.String(length=2), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("subtotal", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("cgst", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("sgst", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("igst", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("round_off", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("grand_total", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("source", sa.String(length=40), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["supplier_id"], ["suppliers.id"], name=op.f("fk_purchase_orders_supplier_id_suppliers")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_purchase_orders_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["warehouse_id"], ["warehouses.id"], name=op.f("fk_purchase_orders_warehouse_id_warehouses")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_purchase_orders")),
        sa.UniqueConstraint("tenant_id", "number", name="uq_purchase_orders_number"),
    )
    op.create_index(op.f("ix_purchase_orders_status"), "purchase_orders", ["status"], unique=False)
    op.create_index(op.f("ix_purchase_orders_supplier_id"), "purchase_orders", ["supplier_id"], unique=False)
    op.create_index(op.f("ix_purchase_orders_tenant_id"), "purchase_orders", ["tenant_id"], unique=False)
    op.create_table(
        "supplier_payments",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("number", sa.String(length=40), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("supplier_id", sa.UUID(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("unallocated", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("mode", sa.String(length=20), nullable=False),
        sa.Column("reference", sa.String(length=80), nullable=False),
        sa.Column("paid_to", sa.String(length=80), nullable=False),
        sa.Column("journal_entry_id", sa.UUID(), nullable=True),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["supplier_id"], ["suppliers.id"], name=op.f("fk_supplier_payments_supplier_id_suppliers")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_supplier_payments_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_supplier_payments")),
        sa.UniqueConstraint("tenant_id", "number", name="uq_supplier_payments_number"),
    )
    op.create_index(op.f("ix_supplier_payments_date"), "supplier_payments", ["date"], unique=False)
    op.create_index(op.f("ix_supplier_payments_supplier_id"), "supplier_payments", ["supplier_id"], unique=False)
    op.create_index(op.f("ix_supplier_payments_tenant_id"), "supplier_payments", ["tenant_id"], unique=False)
    op.create_table(
        "goods_receipts",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("number", sa.String(length=40), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("po_id", sa.UUID(), nullable=False),
        sa.Column("supplier_id", sa.UUID(), nullable=False),
        sa.Column("stock_entry_id", sa.UUID(), nullable=True),
        sa.Column("supplier_challan", sa.String(length=80), nullable=False),
        sa.Column("value", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["po_id"], ["purchase_orders.id"], name=op.f("fk_goods_receipts_po_id_purchase_orders")
        ),
        sa.ForeignKeyConstraint(
            ["stock_entry_id"], ["stock_entries.id"], name=op.f("fk_goods_receipts_stock_entry_id_stock_entries")
        ),
        sa.ForeignKeyConstraint(
            ["supplier_id"], ["suppliers.id"], name=op.f("fk_goods_receipts_supplier_id_suppliers")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_goods_receipts_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_goods_receipts")),
        sa.UniqueConstraint("tenant_id", "number", name="uq_goods_receipts_number"),
    )
    op.create_index(op.f("ix_goods_receipts_date"), "goods_receipts", ["date"], unique=False)
    op.create_index(op.f("ix_goods_receipts_po_id"), "goods_receipts", ["po_id"], unique=False)
    op.create_index(op.f("ix_goods_receipts_tenant_id"), "goods_receipts", ["tenant_id"], unique=False)
    op.create_table(
        "purchase_bills",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("number", sa.String(length=40), nullable=False),
        sa.Column("supplier_id", sa.UUID(), nullable=False),
        sa.Column("supplier_invoice_no", sa.String(length=40), nullable=False),
        sa.Column("supplier_invoice_key", sa.String(length=40), nullable=False),
        sa.Column("supplier_invoice_date", sa.Date(), nullable=False),
        sa.Column("date", sa.Date(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("po_id", sa.UUID(), nullable=True),
        sa.Column("place_of_supply", sa.String(length=2), nullable=False),
        sa.Column("reverse_charge", sa.Boolean(), nullable=False),
        sa.Column("itc_eligible", sa.Boolean(), nullable=False),
        sa.Column("subtotal", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("cgst", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("sgst", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("igst", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("round_off", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("grand_total", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("tds_section", sa.String(length=10), nullable=True),
        sa.Column("tds_rate", sa.Numeric(precision=7, scale=3), nullable=False),
        sa.Column("tds_base", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("tds_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("tds_note", sa.String(length=300), nullable=False),
        sa.Column("tds_deposit_id", sa.UUID(), nullable=True),
        sa.Column("payable", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("outstanding", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("match", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("journal_entry_id", sa.UUID(), nullable=True),
        sa.Column("inward_id", sa.UUID(), nullable=True),
        sa.Column("source", sa.String(length=40), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["inward_id"], ["inward_invoices.id"], name=op.f("fk_purchase_bills_inward_id_inward_invoices")
        ),
        sa.ForeignKeyConstraint(
            ["po_id"], ["purchase_orders.id"], name=op.f("fk_purchase_bills_po_id_purchase_orders")
        ),
        sa.ForeignKeyConstraint(
            ["supplier_id"], ["suppliers.id"], name=op.f("fk_purchase_bills_supplier_id_suppliers")
        ),
        sa.ForeignKeyConstraint(
            ["tds_deposit_id"], ["tds_deposits.id"], name=op.f("fk_purchase_bills_tds_deposit_id_tds_deposits")
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_purchase_bills_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_purchase_bills")),
        sa.UniqueConstraint("tenant_id", "number", name="uq_purchase_bills_number"),
    )
    op.create_index(op.f("ix_purchase_bills_date"), "purchase_bills", ["date"], unique=False)
    op.create_index(op.f("ix_purchase_bills_due_date"), "purchase_bills", ["due_date"], unique=False)
    op.create_index(op.f("ix_purchase_bills_po_id"), "purchase_bills", ["po_id"], unique=False)
    op.create_index(op.f("ix_purchase_bills_status"), "purchase_bills", ["status"], unique=False)
    op.create_index(op.f("ix_purchase_bills_supplier_id"), "purchase_bills", ["supplier_id"], unique=False)
    op.create_index(
        op.f("ix_purchase_bills_supplier_invoice_key"), "purchase_bills", ["supplier_invoice_key"], unique=False
    )
    op.create_index(op.f("ix_purchase_bills_tenant_id"), "purchase_bills", ["tenant_id"], unique=False)
    op.create_table(
        "purchase_order_lines",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("po_id", sa.UUID(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.UUID(), nullable=False),
        sa.Column("description", sa.String(length=300), nullable=False),
        sa.Column("hsn", sa.String(length=8), nullable=False),
        sa.Column("qty", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("rate", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("gst_rate", sa.Numeric(precision=7, scale=3), nullable=False),
        sa.Column("taxable", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("cgst", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("sgst", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("igst", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("received_qty", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("billed_qty", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("received_value", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("billed_value", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], name=op.f("fk_purchase_order_lines_item_id_items")),
        sa.ForeignKeyConstraint(
            ["po_id"],
            ["purchase_orders.id"],
            name=op.f("fk_purchase_order_lines_po_id_purchase_orders"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_purchase_order_lines_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_purchase_order_lines")),
    )
    op.create_index(op.f("ix_purchase_order_lines_po_id"), "purchase_order_lines", ["po_id"], unique=False)
    op.create_index(op.f("ix_purchase_order_lines_tenant_id"), "purchase_order_lines", ["tenant_id"], unique=False)
    op.create_table(
        "goods_receipt_lines",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("receipt_id", sa.UUID(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("po_line_id", sa.UUID(), nullable=False),
        sa.Column("item_id", sa.UUID(), nullable=False),
        sa.Column("qty", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("rate", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("value", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("batch_no", sa.String(length=40), nullable=True),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], name=op.f("fk_goods_receipt_lines_item_id_items")),
        sa.ForeignKeyConstraint(
            ["po_line_id"],
            ["purchase_order_lines.id"],
            name=op.f("fk_goods_receipt_lines_po_line_id_purchase_order_lines"),
        ),
        sa.ForeignKeyConstraint(
            ["receipt_id"],
            ["goods_receipts.id"],
            name=op.f("fk_goods_receipt_lines_receipt_id_goods_receipts"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_goods_receipt_lines_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_goods_receipt_lines")),
    )
    op.create_index(op.f("ix_goods_receipt_lines_po_line_id"), "goods_receipt_lines", ["po_line_id"], unique=False)
    op.create_index(op.f("ix_goods_receipt_lines_receipt_id"), "goods_receipt_lines", ["receipt_id"], unique=False)
    op.create_index(op.f("ix_goods_receipt_lines_tenant_id"), "goods_receipt_lines", ["tenant_id"], unique=False)
    op.create_table(
        "purchase_bill_lines",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("bill_id", sa.UUID(), nullable=False),
        sa.Column("line_no", sa.Integer(), nullable=False),
        sa.Column("po_line_id", sa.UUID(), nullable=True),
        sa.Column("item_id", sa.UUID(), nullable=True),
        sa.Column("account_code", sa.String(length=20), nullable=True),
        sa.Column("description", sa.String(length=300), nullable=False),
        sa.Column("hsn", sa.String(length=8), nullable=False),
        sa.Column("qty", sa.Numeric(precision=18, scale=3), nullable=False),
        sa.Column("rate", sa.Numeric(precision=18, scale=4), nullable=False),
        sa.Column("gst_rate", sa.Numeric(precision=7, scale=3), nullable=False),
        sa.Column("taxable", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("cgst", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("sgst", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("igst", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("grni_value", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["bill_id"],
            ["purchase_bills.id"],
            name=op.f("fk_purchase_bill_lines_bill_id_purchase_bills"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], name=op.f("fk_purchase_bill_lines_item_id_items")),
        sa.ForeignKeyConstraint(
            ["po_line_id"],
            ["purchase_order_lines.id"],
            name=op.f("fk_purchase_bill_lines_po_line_id_purchase_order_lines"),
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenants.id"], name=op.f("fk_purchase_bill_lines_tenant_id_tenants"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_purchase_bill_lines")),
    )
    op.create_index(op.f("ix_purchase_bill_lines_bill_id"), "purchase_bill_lines", ["bill_id"], unique=False)
    op.create_index(op.f("ix_purchase_bill_lines_po_line_id"), "purchase_bill_lines", ["po_line_id"], unique=False)
    op.create_index(op.f("ix_purchase_bill_lines_tenant_id"), "purchase_bill_lines", ["tenant_id"], unique=False)
    op.create_table(
        "supplier_payment_allocations",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("payment_id", sa.UUID(), nullable=False),
        sa.Column("bill_id", sa.UUID(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["bill_id"], ["purchase_bills.id"], name=op.f("fk_supplier_payment_allocations_bill_id_purchase_bills")
        ),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["supplier_payments.id"],
            name=op.f("fk_supplier_payment_allocations_payment_id_supplier_payments"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            name=op.f("fk_supplier_payment_allocations_tenant_id_tenants"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_supplier_payment_allocations")),
    )
    op.create_index(
        op.f("ix_supplier_payment_allocations_bill_id"), "supplier_payment_allocations", ["bill_id"], unique=False
    )
    op.create_index(
        op.f("ix_supplier_payment_allocations_payment_id"), "supplier_payment_allocations", ["payment_id"], unique=False
    )
    op.create_index(
        op.f("ix_supplier_payment_allocations_tenant_id"), "supplier_payment_allocations", ["tenant_id"], unique=False
    )

    for t in _TABLES:
        op.execute(
            f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY; ALTER TABLE {t} FORCE ROW LEVEL SECURITY; "
            f"CREATE POLICY tenant_isolation ON {t} USING ({_POLICY}) WITH CHECK ({_POLICY});"
        )


def downgrade() -> None:
    op.drop_index(op.f("ix_supplier_payment_allocations_tenant_id"), table_name="supplier_payment_allocations")
    op.drop_index(op.f("ix_supplier_payment_allocations_payment_id"), table_name="supplier_payment_allocations")
    op.drop_index(op.f("ix_supplier_payment_allocations_bill_id"), table_name="supplier_payment_allocations")
    op.drop_table("supplier_payment_allocations")
    op.drop_index(op.f("ix_purchase_bill_lines_tenant_id"), table_name="purchase_bill_lines")
    op.drop_index(op.f("ix_purchase_bill_lines_po_line_id"), table_name="purchase_bill_lines")
    op.drop_index(op.f("ix_purchase_bill_lines_bill_id"), table_name="purchase_bill_lines")
    op.drop_table("purchase_bill_lines")
    op.drop_index(op.f("ix_goods_receipt_lines_tenant_id"), table_name="goods_receipt_lines")
    op.drop_index(op.f("ix_goods_receipt_lines_receipt_id"), table_name="goods_receipt_lines")
    op.drop_index(op.f("ix_goods_receipt_lines_po_line_id"), table_name="goods_receipt_lines")
    op.drop_table("goods_receipt_lines")
    op.drop_index(op.f("ix_purchase_order_lines_tenant_id"), table_name="purchase_order_lines")
    op.drop_index(op.f("ix_purchase_order_lines_po_id"), table_name="purchase_order_lines")
    op.drop_table("purchase_order_lines")
    op.drop_index(op.f("ix_purchase_bills_tenant_id"), table_name="purchase_bills")
    op.drop_index(op.f("ix_purchase_bills_supplier_invoice_key"), table_name="purchase_bills")
    op.drop_index(op.f("ix_purchase_bills_supplier_id"), table_name="purchase_bills")
    op.drop_index(op.f("ix_purchase_bills_status"), table_name="purchase_bills")
    op.drop_index(op.f("ix_purchase_bills_po_id"), table_name="purchase_bills")
    op.drop_index(op.f("ix_purchase_bills_due_date"), table_name="purchase_bills")
    op.drop_index(op.f("ix_purchase_bills_date"), table_name="purchase_bills")
    op.drop_table("purchase_bills")
    op.drop_index(op.f("ix_goods_receipts_tenant_id"), table_name="goods_receipts")
    op.drop_index(op.f("ix_goods_receipts_po_id"), table_name="goods_receipts")
    op.drop_index(op.f("ix_goods_receipts_date"), table_name="goods_receipts")
    op.drop_table("goods_receipts")
    op.drop_index(op.f("ix_supplier_payments_tenant_id"), table_name="supplier_payments")
    op.drop_index(op.f("ix_supplier_payments_supplier_id"), table_name="supplier_payments")
    op.drop_index(op.f("ix_supplier_payments_date"), table_name="supplier_payments")
    op.drop_table("supplier_payments")
    op.drop_index(op.f("ix_purchase_orders_tenant_id"), table_name="purchase_orders")
    op.drop_index(op.f("ix_purchase_orders_supplier_id"), table_name="purchase_orders")
    op.drop_index(op.f("ix_purchase_orders_status"), table_name="purchase_orders")
    op.drop_table("purchase_orders")
    op.drop_index(op.f("ix_tds_deposits_tenant_id"), table_name="tds_deposits")
    op.drop_index(op.f("ix_tds_deposits_period"), table_name="tds_deposits")
    op.drop_table("tds_deposits")
    op.drop_index(op.f("ix_suppliers_tenant_id"), table_name="suppliers")
    op.drop_index(op.f("ix_suppliers_name"), table_name="suppliers")
    op.drop_index(op.f("ix_suppliers_gstin"), table_name="suppliers")
    op.drop_table("suppliers")
