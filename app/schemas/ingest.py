"""
Cafind Backend — Admin Ingest Pydantic Schemas
================================================
Defines the JSON payload that the Playwright scraper POSTs to
POST /api/admin/insert_reviews.

The scraper currently produces these fields (from scraper.py CAFE_FIELDS
and REVIEW_FIELDS). The schema is designed to:
  1. Accept the exact scraper output as-is (no transformation required).
  2. Allow optional fields gracefully (e.g., phone, website may be None).
  3. Enable idempotent upserts via `place_id`.

Scraper CAFE_FIELDS:
  cafe_id, name, address, latitude, longitude, rating, review_count,
  categories, phone, website, scraped_at, source_query

Scraper REVIEW_FIELDS:
  review_id, cafe_id, author_name, rating, text, published_at, likes, scraped_at
"""

from datetime import datetime
from typing import Any
from pydantic import BaseModel, Field, field_validator


class IngestReviewPayload(BaseModel):
    """A single review as POSTed by the scraper."""

    # The scraper generates its own UUID (review_id) — we use it as our id.
    review_id: str = Field(..., description="Scraper-generated UUID for the review")
    author_name: str
    rating: float = Field(..., ge=0.0, le=5.0)
    text: str = Field(..., min_length=1)
    raw_text: str | None = Field(default=None, description="Original text when text was preprocessed before ingest")
    published_at: str = Field(
        ..., description="ISO 8601 date or relative label from the scraper, e.g. '5 tahun lalu'"
    )
    likes: int = Field(default=0, ge=0)
    scraped_at: str | None = Field(default=None, description="ISO 8601 capture time. Required for relative labels.")

    @field_validator("rating", mode="before")
    @classmethod
    def coerce_review_rating(cls, v: Any) -> float:
        if v is None:
            return 0.0
        return round(float(v), 1)


class IngestCafePayload(BaseModel):
    """
    The full payload POSTed by the Playwright scraper for one cafe + its reviews.

    `cafe_id` from the scraper is a local UUID generated at scrape time.
    We use `place_id` (Google Maps stable ID) for deduplication instead,
    falling back to name+address matching if place_id is absent.
    """

    # ── Cafe fields ───────────────────────────────────────────────────────────
    cafe_id: str = Field(..., description="Scraper-local UUID, used as idempotency hint")
    place_id: str | None = Field(
        default=None,
        description="Google Maps place_id — stable unique ID for this location",
    )
    name: str
    address: str
    latitude: float = Field(default=0.0, ge=-90.0, le=90.0)
    longitude: float = Field(default=0.0, ge=-180.0, le=180.0)
    rating: float = Field(default=0.0, ge=0.0, le=5.0)
    review_count: int = Field(..., ge=0)
    categories: list[str] = []

    @field_validator("latitude", "longitude", "rating", mode="before")
    @classmethod
    def coerce_cafe_floats(cls, v: Any) -> float:
        if v is None:
            return 0.0
        return float(v)
    phone: str | None = None
    website: str | None = None
    image_url: str | None = None
    price_range: str | None = None
    price_min: float | None = None
    price_max: float | None = None
    opening_hours: str | None = None
    scraped_at: str | None = None
    source_query: str | None = None

    # ── Reviews ───────────────────────────────────────────────────────────────
    reviews: list[IngestReviewPayload] = Field(
        default=[],
        description="All reviews scraped for this cafe in this run",
    )


class IngestResponse(BaseModel):
    """Returned by POST /api/admin/insert_reviews after successful ingest."""

    cafe_id: str          # Internal DB UUID (may differ from scraper cafe_id)
    cafe_name: str
    reviews_inserted: int
    reviews_skipped: int  # Duplicates that already existed
    reviews_invalid_date: int = 0
    message: str
