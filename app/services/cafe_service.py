"""
Cafind Backend — Cafe Service
================================
Business logic for cafe and review queries.
All methods take an AsyncSession and return Pydantic schemas
ready to be returned directly from route handlers.

ABSA summary strategy:
  For each cafe, we GROUP BY (aspect, sentiment) and pick the dominant
  sentiment per aspect (highest count). Average confidence across all
  reviews for that aspect+sentiment pair is reported as the score.
  This runs in a single query per cafe using the composite index
  ix_aspect_sentiments_cafe_aspect.
"""

import re
import uuid
from collections import defaultdict

from sqlalchemy import func, or_, select
from sqlalchemy.orm import noload, selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AspectEnum, AspectSentiment, Cafe, Review
from app.schemas.cafe import (
    AspectSentimentSchema,
    CafeDetailSchema,
    CafeListItemSchema,
    CafeListResponse,
    CafeSchema,
    PaginatedCafesResponse,
    RecommendResponse,
    SearchResponse,
    VibeSearchItemSchema,
    VibeSearchRequest,
    VibeSearchResponse,
)
from app.schemas.review import ReviewSchema, ReviewsResponse


# ─── ABSA Helper ──────────────────────────────────────────────────────────────

async def _get_absa_summary(
    db: AsyncSession, cafe_id: uuid.UUID
) -> list[AspectSentimentSchema]:
    """
    Aggregate AspectSentiment rows for a cafe into one dominant
    AspectSentimentSchema per aspect.
    """
    stmt = (
        select(
            AspectSentiment.aspect,
            AspectSentiment.sentiment,
            func.count().label("cnt"),
            func.avg(AspectSentiment.confidence).label("avg_conf"),
        )
        .where(AspectSentiment.cafe_id == cafe_id)
        .group_by(AspectSentiment.aspect, AspectSentiment.sentiment)
        .order_by(AspectSentiment.aspect, func.count().desc())
    )
    rows = (await db.execute(stmt)).all()

    # Keep only the dominant (first) sentiment row per aspect
    seen: set[str] = set()
    result: list[AspectSentimentSchema] = []
    for row in rows:
        aspect_val = row.aspect if isinstance(row.aspect, str) else row.aspect.value
        if aspect_val not in seen:
            seen.add(aspect_val)
            result.append(
                AspectSentimentSchema(
                    aspect=row.aspect,
                    sentiment=row.sentiment,
                    confidence=round(float(row.avg_conf), 4),
                )
            )
    return result


async def _get_batch_absa_summaries(
    db: AsyncSession, cafe_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[AspectSentimentSchema]]:
    """
    Batch aggregate AspectSentiment rows for multiple cafes in a SINGLE SQL query.
    Avoids N+1 queries during cafe listing.
    """
    if not cafe_ids:
        return {}

    stmt = (
        select(
            AspectSentiment.cafe_id,
            AspectSentiment.aspect,
            AspectSentiment.sentiment,
            func.count().label("cnt"),
            func.avg(AspectSentiment.confidence).label("avg_conf"),
        )
        .where(AspectSentiment.cafe_id.in_(cafe_ids))
        .group_by(AspectSentiment.cafe_id, AspectSentiment.aspect, AspectSentiment.sentiment)
        .order_by(AspectSentiment.cafe_id, AspectSentiment.aspect, func.count().desc())
    )
    rows = (await db.execute(stmt)).all()

    seen_per_cafe: dict[uuid.UUID, set[str]] = defaultdict(set)
    result: dict[uuid.UUID, list[AspectSentimentSchema]] = defaultdict(list)

    for row in rows:
        cid = row.cafe_id
        aspect_val = row.aspect if isinstance(row.aspect, str) else row.aspect.value
        if aspect_val not in seen_per_cafe[cid]:
            seen_per_cafe[cid].add(aspect_val)
            result[cid].append(
                AspectSentimentSchema(
                    aspect=row.aspect,
                    sentiment=row.sentiment,
                    confidence=round(float(row.avg_conf), 4),
                )
            )
    return result


def _cafe_to_schema(cafe: Cafe, absa: list[AspectSentimentSchema]) -> CafeListItemSchema:
    return CafeListItemSchema(
        id=cafe.id,
        name=cafe.name,
        address=cafe.address,
        latitude=cafe.latitude,
        longitude=cafe.longitude,
        rating=cafe.rating,
        review_count=cafe.review_count,
        image_url=cafe.image_url,
        opening_hours=getattr(cafe, "opening_hours", None),
        price_range=getattr(cafe, "price_range", None),
        price_min=getattr(cafe, "price_min", None),
        price_max=getattr(cafe, "price_max", None),
        categories=cafe.categories or [],
        absa=absa,
    )


# ─── Public Service Functions ─────────────────────────────────────────────────

async def get_cafes(
    db: AsyncSession, page: int = 1, limit: int = 20, shuffle: bool = False
) -> CafeListResponse:
    """
    Lightweight paginated cafe list.
    Query avoids selecting the heavy 'reviews' table to prevent slow queries and timeouts (>30s).
    Batch-loads ABSA summaries in a single indexed query.
    If shuffle is True, order cafes randomly via func.random().
    """
    offset = (page - 1) * limit

    # Total count (for has_next calculation)
    total: int = (await db.execute(select(func.count(Cafe.id)))).scalar_one()

    # Query only cafe records, explicitly ensuring reviews relationship is NOT loaded
    stmt = (
        select(Cafe)
        .options(noload(Cafe.reviews))
    )
    if shuffle:
        stmt = stmt.order_by(func.random())
    else:
        stmt = stmt.order_by(Cafe.rating.desc(), Cafe.review_count.desc())

    stmt = stmt.offset(offset).limit(limit)
    cafes = (await db.execute(stmt)).scalars().all()

    # Batch load ABSA summaries in 1 query for all cafes
    cafe_ids = [cafe.id for cafe in cafes]
    absa_map = await _get_batch_absa_summaries(db, cafe_ids)

    data: list[CafeListItemSchema] = [
        _cafe_to_schema(cafe, absa_map.get(cafe.id, []))
        for cafe in cafes
    ]

    return CafeListResponse(
        data=data,
        page=page,
        limit=limit,
        total=total,
        has_next=(offset + limit) < total,
    )


async def get_cafe_by_id(db: AsyncSession, cafe_id: uuid.UUID) -> CafeDetailSchema | None:
    """
    Single cafe detail with ABSA summary and full reviews.
    Loads reviews exclusively for this detail endpoint.
    """
    stmt = (
        select(Cafe)
        .where(Cafe.id == cafe_id)
        .options(selectinload(Cafe.reviews))
    )
    cafe = (await db.execute(stmt)).scalar_one_or_none()

    if cafe is None:
        return None

    absa = await _get_absa_summary(db, cafe.id)

    # Reviews relationship is loaded exclusively for this detail endpoint
    review_schemas = [
        ReviewSchema(
            id=r.id,
            cafe_id=r.cafe_id,
            author_name=r.author_name,
            text=r.text,
            rating=r.rating,
            published_at=r.published_at,
            aspects=[],
        )
        for r in (cafe.reviews or [])
    ]

    return CafeDetailSchema(
        id=cafe.id,
        name=cafe.name,
        address=cafe.address,
        latitude=cafe.latitude,
        longitude=cafe.longitude,
        rating=cafe.rating,
        review_count=cafe.review_count,
        image_url=cafe.image_url,
        opening_hours=getattr(cafe, "opening_hours", None),
        price_range=getattr(cafe, "price_range", None),
        price_min=getattr(cafe, "price_min", None),
        price_max=getattr(cafe, "price_max", None),
        categories=cafe.categories or [],
        phone=cafe.phone,
        website=cafe.website,
        absa=absa,
        reviews=review_schemas,
    )


async def get_reviews(
    db: AsyncSession, cafe_id: uuid.UUID, limit: int = 50
) -> ReviewsResponse | None:
    """All reviews for a cafe (up to limit), with detected aspects list."""
    # Verify cafe exists
    cafe_exists = (
        await db.execute(select(Cafe.id).where(Cafe.id == cafe_id))
    ).scalar_one_or_none()
    if cafe_exists is None:
        return None

