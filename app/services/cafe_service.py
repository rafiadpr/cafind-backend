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

import logging
import uuid
from asyncio import to_thread
from collections import defaultdict
from datetime import datetime, timezone

from sqlalchemy import extract, func, select
from sqlalchemy.orm import noload, selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.ml_paths import create_semantic_engine
from app.db.models import AspectEnum, AspectSentiment, Cafe, Review
from app.schemas.cafe import (
    AspectSentimentSchema,
    CafeDetailSchema,
    CafeListItemSchema,
    CafeListResponse,
    CafeSchema,
    PaginatedCafesResponse,
    RecommendCafeItem,
    RecommendEvidence,
    RecommendResponse,
    SearchCafeItem,
    SearchResponse,
    VibeSearchItemSchema,
    VibeSearchRequest,
    VibeSearchResponse,
)
from app.schemas.review import ReviewSchema, ReviewsResponse
from app.services.recommend_filter import compile_criterion
from app.services.search_matching import (
    MatchType,
    REVIEW_PRIORITY,
    analyze_search_query,
    find_review_match,
    review_cutoff,
    review_group_patterns,
)

logger = logging.getLogger(__name__)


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

    reviews = (
        await db.execute(
            select(Review)
            .where(Review.cafe_id == cafe_id)
            .order_by(Review.published_at.desc())
            .limit(limit)
        )
    ).scalars().all()

    # For each review, collect the distinct aspects that have any sentiment
    review_schemas: list[ReviewSchema] = []
    for review in reviews:
        aspect_rows = (
            await db.execute(
                select(AspectSentiment.aspect)
                .where(AspectSentiment.review_id == review.id)
                .distinct()
            )
        ).scalars().all()

        review_schemas.append(
            ReviewSchema(
                id=review.id,
                cafe_id=review.cafe_id,
                author_name=review.author_name,
                text=review.text,
                rating=review.rating,
                published_at=review.published_at,
                aspects=aspect_rows,
            )
        )

    return ReviewsResponse(
        data=review_schemas,
        cafe_id=cafe_id,
        total=len(review_schemas),
    )


def _eligible_review_date(now: datetime, years: int):
    # Legacy imports used the insertion time as the publication timestamp.
    return (
        Review.published_at.between(review_cutoff(now, years), now),
        func.abs(extract("epoch", Review.published_at - Review.created_at)) >= 1,
    )


async def semantic_search(
    db: AsyncSession, query: str, limit: int = 15, *, review_max_age_years: int = 2,
    ranking_scores: dict[uuid.UUID, float] | None = None,
) -> SearchResponse:
    intent = analyze_search_query(query)
    if not intent.text:
        return SearchResponse(results=[], query=query, count=0)

    matches: dict[uuid.UUID, tuple[MatchType, str | None, datetime | None]] = {}
    name_words = intent.name_words
    if name_words and not intent.date:
        name_conditions = [Cafe.name.ilike(f"%{word}%") for word in dict.fromkeys(name_words)]
        names = (await db.execute(select(Cafe.id, Cafe.name).where(*name_conditions))).all()
        for cafe_id, name in names:
            if intent.matches_name(name):
                matches[cafe_id] = ("name", None, None)

    review_patterns = intent.review_patterns()
    if not matches and review_patterns:
        group_patterns = review_group_patterns(intent)
        now = datetime.now(timezone.utc)
        review_text = func.coalesce(func.nullif(func.btrim(Review.raw_text), ""), Review.text)
        reviews = await db.stream(
            select(Review.cafe_id, review_text, Review.published_at)
            .where(
                *_eligible_review_date(now, review_max_age_years),
                *(review_text.op("~*")(pattern) for pattern in review_patterns),
            )
            .order_by(Review.published_at.desc(), Review.id)
        )
        try:
            async for cafe_id, body, published_at in reviews:
                current = matches.get(cafe_id)
                if current and current[0] == "review":
                    continue
                evidence = find_review_match(intent, group_patterns, body)
                if evidence and (
                    current is None or REVIEW_PRIORITY[evidence[0]] < REVIEW_PRIORITY[current[0]]
                ):
                    matches[cafe_id] = (*evidence, published_at)
        finally:
            await reviews.close()

    def evidence_priority(cafe_id: uuid.UUID) -> tuple[int, float]:
        kind, _, published_at = matches[cafe_id]
        return REVIEW_PRIORITY[kind], -published_at.timestamp() if published_at else 0

    scores: dict[uuid.UUID, float] = {}
    priorities = {cafe_id: evidence_priority(cafe_id) for cafe_id in matches}
    if len(set(priorities.values())) < len(priorities):
        try:
            engine = create_semantic_engine()
            ranked = await to_thread(
                engine.search_vibe, intent.text, limit=max(1, len(engine.cafe_records)),
            )
            scores = {uuid.UUID(item["cafe_id"]): item["similarity_score"] for item in ranked}
        except Exception as error:
            logger.warning("Semantic ranking unavailable; using search evidence (%s)", type(error).__name__)

    if ranking_scores is not None:
        ranking_scores.update(scores)

    ranked_ids = sorted(
        matches,
        key=lambda cafe_id: (*priorities[cafe_id], -scores.get(cafe_id, 0.0), cafe_id),
    )[:limit]
    cafe_map: dict[uuid.UUID, Cafe] = {}
    if ranked_ids:
        cafes = (await db.execute(
            select(Cafe).where(Cafe.id.in_(ranked_ids)).options(noload(Cafe.reviews))
        )).scalars().all()
        cafe_map = {cafe.id: cafe for cafe in cafes}

    popular_cafes = []
    if not any(matches[cafe_id][0] != "partial" for cafe_id in cafe_map):
        popular_query = select(Cafe).options(noload(Cafe.reviews))
        if cafe_map:
            popular_query = popular_query.where(Cafe.id.not_in(list(cafe_map)))
        popular_cafes = (await db.execute(
            popular_query.order_by(Cafe.rating.desc(), Cafe.review_count.desc(), Cafe.id).limit(min(limit, 5))
        )).scalars().all()

    absa = await _get_batch_absa_summaries(db, [*cafe_map, *(cafe.id for cafe in popular_cafes)])
    results = [
        SearchCafeItem(
            **_cafe_to_schema(cafe_map[cafe_id], absa.get(cafe_id, [])).model_dump(),
            match_type=matches[cafe_id][0],
            review_excerpt=matches[cafe_id][1],
            review_published_at=matches[cafe_id][2],
        )
        for cafe_id in ranked_ids if cafe_id in cafe_map
    ]
    popular = [_cafe_to_schema(cafe, absa.get(cafe.id, [])) for cafe in popular_cafes]
    return SearchResponse(results=results, query=query, count=len(results), popular=popular)


# Backward-compatible alias for existing tests or callers
semantic_search_stub = semantic_search


async def recommend_cafes(
    db: AsyncSession, aspects: list[str], *, review_max_age_years: int = 2,
) -> RecommendResponse:
    criteria = {label: compile_criterion(label) for label in aspects if label.strip()}
    if not criteria:
        return RecommendResponse(recommendations=[], aspects=aspects, count=0)

    now = datetime.now(timezone.utc)
    body = func.coalesce(func.nullif(func.btrim(Review.raw_text), ""), Review.text)
    aspect_tags = (
        select(AspectSentiment.review_id, func.array_agg(func.distinct(AspectSentiment.aspect)).label("aspects"))
        .where(AspectSentiment.aspect.in_({rule.aspect for rule in criteria.values() if rule.aspect is not None}))
        .group_by(AspectSentiment.review_id)
        .subquery()
    )
    reviews = await db.stream(
        select(Review.cafe_id, body, Review.published_at, aspect_tags.c.aspects)
        .outerjoin(aspect_tags, aspect_tags.c.review_id == Review.id)
        .where(*_eligible_review_date(now, review_max_age_years))
        .order_by(Review.published_at.desc(), Review.id)
    )
    matches: dict[uuid.UUID, dict[str, tuple[RecommendEvidence, bool]]] = defaultdict(dict)
    try:
        async for cafe_id, text, published_at, tagged_aspects in reviews:
            for label, criterion in criteria.items():
                previous = matches.get(cafe_id, {}).get(label)
                has_aspect = criterion.aspect in (tagged_aspects or ())
                if previous and (previous[0].published_at > published_at or previous[1] or not has_aspect):
                    continue
                excerpt = criterion.excerpt(text)
                if excerpt:
                    matches[cafe_id][label] = (
                        RecommendEvidence(criterion=label, excerpt=excerpt, published_at=published_at),
                        has_aspect,
                    )
    finally:
        await reviews.close()

    def rank(cafe_id: uuid.UUID) -> tuple[int, float, uuid.UUID]:
        evidence = matches[cafe_id]
        oldest = min(item.published_at for item, _ in evidence.values())
        return -len(evidence), -oldest.timestamp(), cafe_id

    ranked_ids = sorted(matches, key=rank)[:20]
    if not ranked_ids:
        return RecommendResponse(recommendations=[], aspects=aspects, count=0)

    cafes = (await db.execute(
        select(Cafe).where(Cafe.id.in_(ranked_ids)).options(noload(Cafe.reviews))
    )).scalars().all()
    by_id = {cafe.id: cafe for cafe in cafes}
    summaries = await _get_batch_absa_summaries(db, list(by_id))
    items = [
        RecommendCafeItem(
            **_cafe_to_schema(by_id[cafe_id], summaries.get(cafe_id, [])).model_dump(),
            matches_all=len(matches[cafe_id]) == len(criteria),
            review_evidence=[
                matches[cafe_id][label][0] for label in criteria if label in matches[cafe_id]
            ],
        )
        for cafe_id in ranked_ids if cafe_id in by_id
    ]
    return RecommendResponse(recommendations=items, aspects=aspects, count=len(items))


# Alias for backward compatibility
recommend_stub = recommend_cafes


# ─── SBERT & ABSA Semantic Vibe Search ────────────────────────────────────────

async def search_vibe(
    db: AsyncSession,
    query: str,
    aspect_filters: dict[str, str] | None = None,
    limit: int = 10,
) -> VibeSearchResponse:
    """
    Semantic Vibe Search powered by SBERT sentence embeddings and ABSA filters.
    1. Runs SemanticVibeEngine vector search over indexed cafe corpus.
    2. Enriches results with database cafe metadata, ABSA profiles, and positive review highlights.
    3. Falls back gracefully to database ILIKE search if SBERT index is not yet built.
    """
    raw_results = []
    try:
        engine = create_semantic_engine()
        raw_results = engine.search_vibe(
            query=query,
            aspect_filters=aspect_filters,
            limit=limit,
        )
    except Exception as e:
        # Graceful fallback if SBERT index is unavailable
        pass

    if raw_results:
        # Fetch DB entities to ensure up-to-date metadata
        cafe_id_map = {uuid.UUID(r["cafe_id"]): r for r in raw_results}
        cafe_ids = list(cafe_id_map.keys())

        stmt = select(Cafe).options(noload(Cafe.reviews)).where(Cafe.id.in_(cafe_ids))
        cafes = (await db.execute(stmt)).scalars().all()
        cafe_db_dict = {c.id: c for c in cafes}
        absa_map = await _get_batch_absa_summaries(db, cafe_ids)

        items: list[VibeSearchItemSchema] = []
        for r in raw_results:
            cid = uuid.UUID(r["cafe_id"])
            cafe_obj = cafe_db_dict.get(cid)
            if cafe_obj:
                items.append(
                    VibeSearchItemSchema(
                        id=cafe_obj.id,
                        name=cafe_obj.name,
                        address=cafe_obj.address,
                        latitude=cafe_obj.latitude,
                        longitude=cafe_obj.longitude,
                        rating=cafe_obj.rating,
                        review_count=cafe_obj.review_count,
                        image_url=cafe_obj.image_url,
                        categories=list(cafe_obj.categories),
                        similarity_score=float(r["similarity_score"]),
                        final_score=float(r["final_score"]),
                        highlights=r.get("highlights", []),
                        absa=absa_map.get(cafe_obj.id, []),
                    )
                )
        return VibeSearchResponse(query=query, results=items, count=len(items))

    # Fallback to database text search if no vector index available
    pattern = f"%{query}%"
    cafes = (
        await db.execute(
            select(Cafe)
            .options(noload(Cafe.reviews))
            .where(Cafe.name.ilike(pattern) | Cafe.address.ilike(pattern))
            .order_by(Cafe.rating.desc())
            .limit(limit)
        )
    ).scalars().all()
    cafe_ids = [cafe.id for cafe in cafes]
    absa_map = await _get_batch_absa_summaries(db, cafe_ids)

    fallback_items = [
        VibeSearchItemSchema(
            id=c.id,
            name=c.name,
            address=c.address,
            latitude=c.latitude,
            longitude=c.longitude,
            rating=c.rating,
            review_count=c.review_count,
            image_url=c.image_url,
            categories=list(c.categories),
            similarity_score=0.5,
            final_score=0.5,
            highlights=[],
            absa=absa_map.get(c.id, []),
        )
        for c in cafes
    ]
    return VibeSearchResponse(query=query, results=fallback_items, count=len(fallback_items))

