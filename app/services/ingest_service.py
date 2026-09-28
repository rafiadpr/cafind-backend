"""
Cafind Backend — Ingest Service
=================================
Handles the Playwright scraper's POST payload:
  - Upsert cafe by place_id (or name+address fallback)
  - Insert reviews, skipping exact duplicates
  - Mark reviews as is_processed=False (ready for ML pipeline)

Designed to be idempotent: running the scraper twice on the same
cafe produces no duplicates.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Cafe, Review
from app.schemas.ingest import IngestCafePayload, IngestResponse


def _parse_published_at(raw: str) -> datetime:
    """
    Parse the scraper's published_at string to a timezone-aware datetime.
    Handles ISO 8601 ('2024-01-15T10:30:00') and date-only ('2024-01-15').
    """
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(raw.strip(), fmt)
            return dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    # Last resort: return now() so the row isn't rejected
    return datetime.now(timezone.utc)


async def ingest_cafe(
    db: AsyncSession, payload: IngestCafePayload
) -> IngestResponse:
    """
    Upsert a cafe and insert its reviews from a single scraper payload.
    Returns counts of inserted vs skipped reviews.
    """

    # ── 1. Find or create the Cafe row ────────────────────────────────────────

    cafe: Cafe | None = None

    # Primary lookup: stable Google Maps place_id
    if payload.place_id:
        cafe = (
            await db.execute(
                select(Cafe).where(Cafe.place_id == payload.place_id)
            )
        ).scalar_one_or_none()

    # Fallback: name + address fuzzy match (catches re-scrapes without place_id)
    if cafe is None:
        cafe = (
            await db.execute(
                select(Cafe).where(
                    Cafe.name == payload.name,
                    Cafe.address == payload.address,
                )
            )
        ).scalar_one_or_none()

    if cafe is None:
        # New cafe — create it
        cafe = Cafe(
            id=uuid.uuid4(),
            place_id=payload.place_id,
            name=payload.name,
            address=payload.address,
            latitude=payload.latitude,
            longitude=payload.longitude,
            rating=payload.rating,
            review_count=payload.review_count,
            image_url=payload.image_url,
            categories=payload.categories,
            phone=payload.phone,
            website=payload.website,
            price_range=payload.price_range,
            price_min=payload.price_min,
            price_max=payload.price_max,
            opening_hours=payload.opening_hours,
        )
        db.add(cafe)
        await db.flush()  # Get the id before inserting reviews
    else:
        # Existing cafe — update mutable fields in case scraper got fresher data
        cafe.rating = payload.rating
        cafe.review_count = payload.review_count
        if payload.image_url:
            cafe.image_url = payload.image_url
        if payload.categories:
            cafe.categories = payload.categories
        if payload.phone:
            cafe.phone = payload.phone
        if payload.website:
            cafe.website = payload.website
        if payload.price_range:
            cafe.price_range = payload.price_range
        if payload.price_min is not None:
            cafe.price_min = payload.price_min
        if payload.price_max is not None:
            cafe.price_max = payload.price_max
        if payload.opening_hours:
            cafe.opening_hours = payload.opening_hours

    # ── 2. Insert reviews (skip duplicates) ───────────────────────────────────

    # Load existing (author_name, published_at) pairs for this cafe to dedup
    existing_keys: set[tuple[str, str]] = set()
    existing_rows = (
        await db.execute(
            select(Review.author_name, Review.published_at).where(
                Review.cafe_id == cafe.id
            )
        )
    ).all()
    for row in existing_rows:
        existing_keys.add((row.author_name, str(row.published_at.date())))

    inserted = 0
    skipped = 0

    for rev in payload.reviews:
        published_at = _parse_published_at(rev.published_at)
        dedup_key = (rev.author_name, str(published_at.date()))

        if dedup_key in existing_keys:
            skipped += 1
            continue

        db.add(
            Review(
                id=uuid.uuid4(),
                cafe_id=cafe.id,
                author_name=rev.author_name,
                text=rev.text,
                raw_text=rev.text,          # preserve original for reprocessing
                rating=rev.rating,
                published_at=published_at,
                likes=rev.likes,
                is_processed=False,         # ML pipeline will pick this up
            )
        )
        existing_keys.add(dedup_key)
        inserted += 1

    # db.flush() is called by the transactional session in get_db() on commit

    return IngestResponse(
        cafe_id=str(cafe.id),
        cafe_name=cafe.name,
        reviews_inserted=inserted,
        reviews_skipped=skipped,
        message=(
            f"Ingested '{cafe.name}': "
            f"{inserted} reviews inserted, {skipped} skipped."
        ),
    )
