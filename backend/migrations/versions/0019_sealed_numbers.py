"""Room for encrypted bank account numbers and personal numbers.

Only the column types change here. The values are encrypted by ``helmos.kernel.reseal`` right
after the migrations, because that needs the installation's key.

Revision ID: 0019
Revises: 0018
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

COLUMNS = (
    ("suppliers", "bank_account", 34),
    ("employees", "pan", 10),
    ("employees", "uan", 12),
    ("employees", "esic_no", 17),
)


def upgrade() -> None:
    for table, column, length in COLUMNS:
        op.alter_column(table, column, type_=sa.Text(), existing_type=sa.String(length), existing_nullable=True)


def downgrade() -> None:
    # Encrypted values do not fit the old columns; restore the backup taken before the update instead.
    raise NotImplementedError("restore the backup taken before the update")
