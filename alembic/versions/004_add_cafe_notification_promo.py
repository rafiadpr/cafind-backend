"""Store an optional notification promo for each cafe."""

from alembic import op

revision = "004"
down_revision = "003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Shared local databases may already have this column from the PBL backend.
    op.execute("ALTER TABLE cafes ADD COLUMN IF NOT EXISTS notification_promo JSONB")


def downgrade() -> None:
    op.drop_column("cafes", "notification_promo")
