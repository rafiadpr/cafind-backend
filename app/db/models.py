"""
Cafind Backend — SQLAlchemy ORM Models
========================================
Three tables:

  cafes              — One row per unique physical cafe location.
  reviews            — One row per scraped Google Maps review.
  aspect_sentiments  — IndoBERT ABSA output: one row per (review × aspect).

Design decisions:
  • UUIDs as primary keys (gen_random_uuid()) for all tables — avoids
    integer ID collisions when ingesting from multiple scraper runs.
  • `place_id` on Cafe enables idempotent upserts from the scraper
    (Google Maps place_id is a stable, unique identifier per location).
  • `is_processed` flag on Review enables the ML pipeline to efficiently
    find reviews that still need ABSA inference without a full table scan.
  • `cafe_id` is denormalized onto AspectSentiment for fast per-cafe
    queries (avoids an extra JOIN through reviews when computing ABSA summaries).
  • PostgreSQL ARRAY(String) for `categories` — clean and queryable.
  • Native PostgreSQL ENUMs for `aspect` and `sentiment` — enforced at
    the DB level, not just at the application layer.
"""

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.database import Base


# ─── Enumerations ─────────────────────────────────────────────────────────────

class AspectEnum(str, enum.Enum):
    """The ABSA aspects targeted for cafe analysis."""
    taste         = "taste"
    price         = "price"
    service       = "service"
    ambience      = "ambience"
    wifi          = "wifi"
    facility      = "facility"
    food_beverage = "food_beverage"


class SentimentEnum(str, enum.Enum):
    """Sentiment polarity labels produced by IndoBERT."""
    positive = "positive"
    neutral  = "neutral"
    negative = "negative"


# ─── Models ───────────────────────────────────────────────────────────────────

class Cafe(Base):
    """
    Represents a single cafe location.
    Sourced from the Playwright scraper via POST /api/admin/insert_reviews.
    """
    __tablename__ = "cafes"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    # Google Maps stable place identifier — used for idempotent scraper upserts.
    place_id: Mapped[str | None] = mapped_column(
        String(255), unique=True, nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    address: Mapped[str] = mapped_column(Text, nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    rating: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    review_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    image_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    # PostgreSQL native array — queryable with @> operator (contains).
    categories: Mapped[list[str]] = mapped_column(
        ARRAY(String), nullable=False, server_default="{}"
    )
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    website: Mapped[str | None] = mapped_column(String(512), nullable=True)
    price_range: Mapped[str | None] = mapped_column(String(100), nullable=True)
    price_min: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_max: Mapped[float | None] = mapped_column(Float, nullable=True)
    opening_hours: Mapped[str | None] = mapped_column(Text, nullable=True)
    notification_promo: Mapped[dict[str, str] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    # ── Relationships ──
    reviews: Mapped[list["Review"]] = relationship(
        "Review", back_populates="cafe", cascade="all, delete-orphan", lazy="noload"
    )
    aspect_sentiments: Mapped[list["AspectSentiment"]] = relationship(
        "AspectSentiment", back_populates="cafe", cascade="all, delete-orphan", lazy="noload"
    )

    def __repr__(self) -> str:
        return f"<Cafe id={self.id} name={self.name!r}>"


class Review(Base):
    """
    A single Google Maps review scraped by Playwright.
    `is_processed` is False until the IndoBERT ABSA pipeline has run on `text`.
    """
    __tablename__ = "reviews"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    cafe_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cafes.id", ondelete="CASCADE"),
        nullable=False,
    )
    author_name: Mapped[str] = mapped_column(String(255), nullable=False)
    # `text` holds the cleaned/preprocessed version for ML.
    text: Mapped[str] = mapped_column(Text, nullable=False)
    # `raw_text` preserves the original scraped text for reprocessing.
    raw_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    rating: Mapped[float] = mapped_column(Float, nullable=False)
    published_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    # Scraped extras — useful for future ranking/sorting features.
    likes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # ML pipeline status flag — set to True after ABSA inference runs.
    is_processed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    # ── Relationships ──
    cafe: Mapped["Cafe"] = relationship("Cafe", back_populates="reviews")
    aspect_sentiments: Mapped[list["AspectSentiment"]] = relationship(
        "AspectSentiment",
        back_populates="review",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    # ── Indexes ──
    __table_args__ = (
        Index("ix_reviews_cafe_id", "cafe_id"),
        Index("ix_reviews_is_processed", "is_processed"),  # Fast ML pipeline queries
    )

    def __repr__(self) -> str:
        return f"<Review id={self.id} cafe_id={self.cafe_id} rating={self.rating}>"


class AspectSentiment(Base):
    """
    IndoBERT ABSA output for a single aspect within a single review.

    One Review produces up to 5 rows here (one per aspect), but only
    if the model detected that aspect in the text. Not all reviews mention
    all five aspects.

    `cafe_id` is denormalized here so that computing the per-cafe ABSA
    summary (used by GET /api/v1/cafes and GET /api/v1/cafes/{id}) only
    needs a simple GROUP BY cafe_id + aspect without joining through reviews.
    """
    __tablename__ = "aspect_sentiments"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    review_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("reviews.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Denormalized for performance (avoids JOIN through reviews on cafe queries).
    cafe_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cafes.id", ondelete="CASCADE"),
        nullable=False,
    )
    # One of the 5 core ABSA aspects.
    aspect: Mapped[AspectEnum] = mapped_column(
        Enum(AspectEnum, name="aspectenum"), nullable=False
    )
    # Dominant sentiment polarity for this aspect in this review.
    sentiment: Mapped[SentimentEnum] = mapped_column(
        Enum(SentimentEnum, name="sentimentenum"), nullable=False
    )
    # Model confidence score [0.0 – 1.0].
    confidence: Mapped[float] = mapped_column(Float, nullable=False)

    # ── Relationships ──
    review: Mapped["Review"] = relationship(
        "Review", back_populates="aspect_sentiments"
    )
    cafe: Mapped["Cafe"] = relationship(
        "Cafe", back_populates="aspect_sentiments"
    )

    # ── Indexes ──
    __table_args__ = (
        # Primary access pattern: all aspects for a given cafe
        Index("ix_aspect_sentiments_cafe_id", "cafe_id"),
        # Secondary: all sentiments for a given review (ML pipeline)
        Index("ix_aspect_sentiments_review_id", "review_id"),
        # Composite: fast per-cafe per-aspect aggregation
        Index("ix_aspect_sentiments_cafe_aspect", "cafe_id", "aspect"),
    )

    def __repr__(self) -> str:
        return (
            f"<AspectSentiment review={self.review_id} "
            f"aspect={self.aspect.value} sentiment={self.sentiment.value} "
            f"confidence={self.confidence:.2f}>"
        )
