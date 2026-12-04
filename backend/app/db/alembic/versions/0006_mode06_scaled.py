"""Mode 06 scaled values (Phase 5 step 3): value, limits, unit and margin to the limit,
written next to the raw integers for CAN vehicles with a known unit-and-scaling ID.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-04
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = [
    sa.Column("value_scaled", sa.Double(), nullable=True),
    sa.Column("min_scaled", sa.Double(), nullable=True),
    sa.Column("max_scaled", sa.Double(), nullable=True),
    sa.Column("unit", sa.String(length=16), nullable=True),
    sa.Column("margin", sa.Double(), nullable=True),
]


def upgrade() -> None:
    for col in COLUMNS:
        op.add_column("mode06_results", col)


def downgrade() -> None:
    for col in reversed(COLUMNS):
        op.drop_column("mode06_results", col.name)
