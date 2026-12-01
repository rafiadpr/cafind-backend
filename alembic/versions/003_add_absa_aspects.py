"""Add the aspect values written by the ABSA pipeline.

Revision ID: 003
Revises: 002
"""

from alembic import op

revision = "003"
down_revision = "002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TYPE aspectenum ADD VALUE IF NOT EXISTS 'facility'")
    op.execute("ALTER TYPE aspectenum ADD VALUE IF NOT EXISTS 'food_beverage'")


def downgrade() -> None:
    # PostgreSQL cannot drop enum values in place. Keep any existing ABSA rows valid.
    pass
