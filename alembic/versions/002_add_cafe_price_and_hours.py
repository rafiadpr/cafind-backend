"""Add price_range, price_min, price_max, and opening_hours to cafes

Revision ID: 002
Revises: 001
Create Date: 2026-10-12
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers
revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("cafes", sa.Column("price_range", sa.String(100), nullable=True))
    op.add_column("cafes", sa.Column("price_min", sa.Float(), nullable=True))
    op.add_column("cafes", sa.Column("price_max", sa.Float(), nullable=True))
    op.add_column("cafes", sa.Column("opening_hours", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("cafes", "opening_hours")
    op.drop_column("cafes", "price_max")
    op.drop_column("cafes", "price_min")
    op.drop_column("cafes", "price_range")
