"""Initial schema — cafes, reviews, aspect_sentiments

Revision ID: 001
Revises: (none)
Create Date: 2026-09-24

Creates all three core tables with:
  • PostgreSQL ENUM types for aspect (5 values) and sentiment (3 values)
  • UUID primary keys backed by pgcrypto gen_random_uuid()
  • Composite and single-column indexes for the ABSA aggregation query
  • Cascading deletes: removing a cafe removes all its reviews + ABSA rows
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers
revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ── 1. Create ENUM types (idempotent via DO $$ PL/pgSQL block) ─────────────
    #
    # WHY DO $$ blocks instead of op.execute("CREATE TYPE IF NOT EXISTS ..."):
    #
    # asyncpg sends op.execute(string) through its *prepared statement* protocol.
    # The asyncpg driver tokenizes the SQL before execution, and "CREATE TYPE
    # IF NOT EXISTS" triggers a syntax error in that path (the parser sees
    # "NOT" where it expects the type name). This is a known asyncpg limitation:
    # https://github.com/MagicStack/asyncpg/issues/243
    #
    # DO $$ ... $$ blocks are sent as a single opaque CALL to the server.
    # asyncpg never inspects the body, so PL/pgSQL handles the IF NOT EXISTS
    # logic entirely server-side — safe on all PostgreSQL versions.
    #
    # WHY create_type=False on the Enum columns in create_table():
    # SQLAlchemy's Enum event listener auto-fires CREATE TYPE when a table
    # containing an Enum column is created. create_type=False suppresses that
    # second attempt since the DO block above already guaranteed creation.

    op.execute(sa.text(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'aspectenum') THEN
                CREATE TYPE aspectenum AS ENUM
                    ('taste', 'price', 'service', 'ambience', 'wifi');
            END IF;
        END
        $$;
        """
    ))

    op.execute(sa.text(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'sentimentenum') THEN
                CREATE TYPE sentimentenum AS ENUM
                    ('positive', 'neutral', 'negative');
            END IF;
        END
        $$;
        """
    ))

    # ── 2. cafes ──────────────────────────────────────────────────────────────

    op.create_table(
        "cafes",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("place_id", sa.String(255), nullable=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("address", sa.Text, nullable=False),
        sa.Column("latitude", sa.Float, nullable=False),
        sa.Column("longitude", sa.Float, nullable=False),
        sa.Column("rating", sa.Float, nullable=False, server_default="0.0"),
        sa.Column("review_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("image_url", sa.String(512), nullable=True),
        sa.Column(
            "categories",
            postgresql.ARRAY(sa.String),
            nullable=False,
            server_default="{}",
        ),
        sa.Column("phone", sa.String(50), nullable=True),
        sa.Column("website", sa.String(512), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_cafes_place_id", "cafes", ["place_id"], unique=True)

    # ── 3. reviews ────────────────────────────────────────────────────────────

    op.create_table(
        "reviews",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "cafe_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("cafes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("author_name", sa.String(255), nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("raw_text", sa.Text, nullable=True),
        sa.Column("rating", sa.Float, nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("likes", sa.Integer, nullable=False, server_default="0"),
        sa.Column(
            "is_processed",
            sa.Boolean,
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_reviews_cafe_id", "reviews", ["cafe_id"])
    # Allows the ML pipeline to quickly find its work queue:
    #   SELECT * FROM reviews WHERE is_processed = FALSE LIMIT 100;
    op.create_index("ix_reviews_is_processed", "reviews", ["is_processed"])

    # ── 4. aspect_sentiments ──────────────────────────────────────────────────

    op.create_table(
        "aspect_sentiments",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "review_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("reviews.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # Denormalized — avoids JOIN through reviews on cafe ABSA queries.
        sa.Column(
            "cafe_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("cafes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        # create_type=False — types already guaranteed to exist from the DO blocks above.
        sa.Column(
            "aspect",
            postgresql.ENUM(
                "taste", "price", "service", "ambience", "wifi",
                name="aspectenum",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column(
            "sentiment",
            postgresql.ENUM(
                "positive", "neutral", "negative",
                name="sentimentenum",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("confidence", sa.Float, nullable=False),
    )
    op.create_index(
        "ix_aspect_sentiments_cafe_id", "aspect_sentiments", ["cafe_id"]
    )
    op.create_index(
        "ix_aspect_sentiments_review_id", "aspect_sentiments", ["review_id"]
    )
    # Composite index — powers the ABSA summary GROUP BY query:
    #   SELECT aspect, sentiment, AVG(confidence)
    #   FROM aspect_sentiments
    #   WHERE cafe_id = $1
    #   GROUP BY aspect, sentiment
    op.create_index(
        "ix_aspect_sentiments_cafe_aspect",
        "aspect_sentiments",
        ["cafe_id", "aspect"],
    )


def downgrade() -> None:
    # Drop tables in reverse dependency order
    op.drop_table("aspect_sentiments")
    op.drop_table("reviews")
    op.drop_table("cafes")

    # Drop ENUM types last (PostgreSQL doesn't drop them with their tables)
    op.execute(sa.text("DROP TYPE IF EXISTS sentimentenum"))
    op.execute(sa.text("DROP TYPE IF EXISTS aspectenum"))
