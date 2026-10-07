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


# ─── Query Intent & Keyword Mapping (ABSA & Synonym Expansion) ───────────────

QUERY_ASPECT_MAP = {
    "facility": [
        "wfc", "nugas", "kerja", "work", "colokan", "stopkontak", "wifi", "internet",
        "meja", "kursi", "meja kerja", "stop kontak", "musholla", "parkir", "ac",
        "charger", "laptop", "meeting", "zoom", "fasilitas"
    ],
    "ambience": [
        "wfc", "nugas", "tenang", "nyaman", "cozy", "estetik", "aesthetic", "adem",
        "sejuk", "pemandangan", "view", "outdoor", "indoor", "santai", "nongkrong",
        "foto", "instagramable", "suasana", "vintage", "rooftop", "homy", "asri", "vibe"
    ],
    "price": [
        "murah", "ramah kantong", "terjangkau", "hemat", "kantong pelajar", "kantong mahasiswa",
        "mahasiswa", "worth it", "harga", "murah meriah", "ekonomis", "pas dikantong"
    ],
    "food_beverage": [
        "kopi", "ngopi", "enak", "kopi enak", "makanan", "minuman", "manual brew", "espresso",
        "cappuccino", "latte", "snack", "pastry", "croissant", "manis", "roti", "cake",
        "makan", "sarapan", "lunch", "dinner", "dessert", "kuliner", "rasa"
    ],
}

QUERY_SYNONYMS = {
    "wfc": ["wfc", "wifi", "nugas", "kerja", "colokan", "laptop"],
    "nugas": ["nugas", "wfc", "wifi", "colokan", "meja", "tenang"],
    "kerja": ["kerja", "wfc", "wifi", "colokan", "laptop"],
    "ngopi": ["ngopi", "kopi", "coffee"],
    "murah": ["murah", "ramah kantong", "terjangkau", "hemat"],
    "estetik": ["estetik", "aesthetic", "foto", "cozy", "nyaman"],
    "wifi": ["wifi", "internet", "wfc", "nugas"],
    "colokan": ["colokan", "stopkontak", "charger", "wfc"],
}


def _infer_aspect_filters(query: str) -> dict[str, str]:
    """Detect implied aspects from user natural language query keywords."""
    query_lower = query.lower()
    filters = {}
    for aspect, keywords in QUERY_ASPECT_MAP.items():
        if any(kw in query_lower for kw in keywords):
            filters[aspect] = "positive"
    return filters


def _expand_search_keywords(query: str) -> list[str]:
    """Tokenize query and expand with domain synonyms for Tier 2 keyword search."""
    tokens = re.findall(r"\b\w+\b", query.lower())
    expanded = set(tokens)
    for t in tokens:
        if t in QUERY_SYNONYMS:
            expanded.update(QUERY_SYNONYMS[t])
    stopwords = {"cafe", "kafe", "buat", "untuk", "yang", "di", "ke", "dari", "dan", "dengan", "ada"}
    meaningful = [w for w in expanded if len(w) > 1 and w not in stopwords]
    return meaningful if meaningful else tokens


async def semantic_search(
    db: AsyncSession, query: str, limit: int = 15
) -> SearchResponse:
    """
    Multi-tiered Intelligent Semantic Search:
      Tier 1: SBERT Multilingual Embeddings + ABSA Intent Ranking Boost.
      Tier 2: Multi-field & Review Full-Text Keyword Search (fallback if SBERT unavailable/low score).
      Tier 3: Top-rated Popular Cafes (graceful degradation if no matches found).
    """
    clean_query = query.strip()
    if not clean_query:
        return SearchResponse(results=[], query=query, count=0)

    # ── Tier 1: SBERT Semantic Vector Search + ABSA Intent Boost ──────────────
    try:
        import sys
        from pathlib import Path
        backend_dir = Path(__file__).resolve().parent.parent.parent
        project_root = backend_dir.parent
        if str(project_root) not in sys.path:
            sys.path.insert(0, str(project_root))

        from machine_learning.src.sbert_embedder import SemanticVibeEngine
        engine = SemanticVibeEngine()

        aspect_filters = _infer_aspect_filters(clean_query)
        raw_results = engine.search_vibe(
            query=clean_query,
            aspect_filters=aspect_filters,
            limit=limit,
            min_similarity=0.15,
            strict_aspects=False,
        )

        if raw_results:
            cafe_id_map = {uuid.UUID(r["cafe_id"]): r for r in raw_results}
            cafe_ids = list(cafe_id_map.keys())

            stmt = select(Cafe).options(noload(Cafe.reviews)).where(Cafe.id.in_(cafe_ids))
            cafes = (await db.execute(stmt)).scalars().all()
            cafe_db_dict = {c.id: c for c in cafes}
            absa_map = await _get_batch_absa_summaries(db, cafe_ids)

            # Preserve SBERT ranking order
            tier1_results: list[CafeListItemSchema] = []
            for cid in cafe_ids:
                c_obj = cafe_db_dict.get(cid)
                if c_obj:
                    tier1_results.append(_cafe_to_schema(c_obj, absa_map.get(c_obj.id, [])))

            if tier1_results:
                return SearchResponse(
                    results=tier1_results,
                    query=query,
                    count=len(tier1_results),
                )
    except Exception:
        # Gracefully proceed to Tier 2 on any embedding/model error
        pass

    # ── Tier 2: Keyword & Review Matching (Fallback) ──────────────────────────
    try:
        keywords = _expand_search_keywords(clean_query)
        tier2_cafe_ids = []

        # 1. Match cafe name and address
        name_conds = [Cafe.name.ilike(f"%{kw}%") for kw in keywords]
        addr_conds = [Cafe.address.ilike(f"%{kw}%") for kw in keywords]
        if name_conds or addr_conds:
            direct_matches = (
                await db.execute(
                    select(Cafe.id)
                    .where(or_(*name_conds, *addr_conds))
                    .order_by(Cafe.rating.desc())
                    .limit(limit)
                )
            ).scalars().all()
            for mid in direct_matches:
                if mid not in tier2_cafe_ids:
                    tier2_cafe_ids.append(mid)

        # 2. Match review text
        rev_conds = [Review.text.ilike(f"%{kw}%") for kw in keywords]
        if rev_conds:
            rev_matches = (
                await db.execute(
                    select(Review.cafe_id)
                    .where(or_(*rev_conds))
                    .group_by(Review.cafe_id)
                    .order_by(func.count(Review.id).desc())
                    .limit(limit)
                )
            ).scalars().all()
            for rmid in rev_matches:
                if rmid not in tier2_cafe_ids:
                    tier2_cafe_ids.append(rmid)

        if tier2_cafe_ids:
            cafes_stmt = (
                select(Cafe)
                .options(noload(Cafe.reviews))
                .where(Cafe.id.in_(tier2_cafe_ids))
                .order_by(Cafe.rating.desc())
                .limit(limit)
            )
            tier2_cafes = (await db.execute(cafes_stmt)).scalars().all()
            cafe_db_dict = {c.id: c for c in tier2_cafes}
            cafe_ids_present = [cid for cid in tier2_cafe_ids if cid in cafe_db_dict]
            absa_map = await _get_batch_absa_summaries(db, cafe_ids_present)
            tier2_results = [
                _cafe_to_schema(cafe_db_dict[cid], absa_map.get(cid, []))
                for cid in cafe_ids_present
            ]
            if tier2_results:
                return SearchResponse(
                    results=tier2_results,
                    query=query,
                    count=len(tier2_results),
                )
    except Exception:
        pass

    # ── Tier 3: Popular Top-Rated Cafes (Graceful Degradation Fallback) ───────
    top_stmt = (
        select(Cafe)
        .options(noload(Cafe.reviews))
        .order_by(Cafe.rating.desc(), Cafe.review_count.desc())
        .limit(limit)
    )
    top_cafes = (await db.execute(top_stmt)).scalars().all()
    cafe_ids = [c.id for c in top_cafes]
    absa_map = await _get_batch_absa_summaries(db, cafe_ids)
    tier3_results = [
        _cafe_to_schema(c, absa_map.get(c.id, [])) for c in top_cafes
    ]
    return SearchResponse(
        results=tier3_results,
        query=query,
        count=len(tier3_results),
    )


# Backward-compatible alias for existing tests or callers
semantic_search_stub = semantic_search


# ─── Recommendation Phrase Normalization & Tag Mapping ───────────────────────

RECOMMEND_PHRASE_TO_ASPECT: dict[str, tuple[AspectEnum, str]] = {
    # Ambience
    "suasana nyaman": (AspectEnum.ambience, "positive"),
    "suasana": (AspectEnum.ambience, "positive"),
    "nyaman": (AspectEnum.ambience, "positive"),
    "cozy": (AspectEnum.ambience, "positive"),
    "tenang": (AspectEnum.ambience, "positive"),
    "estetik": (AspectEnum.ambience, "positive"),
    "aesthetic": (AspectEnum.ambience, "positive"),
    "adem": (AspectEnum.ambience, "positive"),
    "sejuk": (AspectEnum.ambience, "positive"),
    "santai": (AspectEnum.ambience, "positive"),
    "nongkrong": (AspectEnum.ambience, "positive"),
    "view": (AspectEnum.ambience, "positive"),
    "pemandangan": (AspectEnum.ambience, "positive"),
    "outdoor": (AspectEnum.ambience, "positive"),
    "rooftop": (AspectEnum.ambience, "positive"),
    "ambience": (AspectEnum.ambience, "positive"),

    # Facility
    "tempat luas": (AspectEnum.facility, "positive"),
    "luas": (AspectEnum.facility, "positive"),
    "colokan": (AspectEnum.facility, "positive"),
    "stopkontak": (AspectEnum.facility, "positive"),
    "stop kontak": (AspectEnum.facility, "positive"),
    "wifi": (AspectEnum.facility, "positive"),
    "fast wifi": (AspectEnum.facility, "positive"),
    "internet": (AspectEnum.facility, "positive"),
    "wfc": (AspectEnum.facility, "positive"),
    "nugas": (AspectEnum.facility, "positive"),
    "kerja": (AspectEnum.facility, "positive"),
    "meja kerja": (AspectEnum.facility, "positive"),
    "meja": (AspectEnum.facility, "positive"),
    "kursi": (AspectEnum.facility, "positive"),
    "parkir": (AspectEnum.facility, "positive"),
    "musholla": (AspectEnum.facility, "positive"),
    "ac": (AspectEnum.facility, "positive"),
    "facility": (AspectEnum.facility, "positive"),
    "fasilitas": (AspectEnum.facility, "positive"),

    # Price
    "harga murah": (AspectEnum.price, "positive"),
    "murah": (AspectEnum.price, "positive"),
    "terjangkau": (AspectEnum.price, "positive"),
    "ramah kantong": (AspectEnum.price, "positive"),
    "hemat": (AspectEnum.price, "positive"),
    "kantong pelajar": (AspectEnum.price, "positive"),
    "kantong mahasiswa": (AspectEnum.price, "positive"),
    "worth it": (AspectEnum.price, "positive"),
    "price": (AspectEnum.price, "positive"),
    "harga": (AspectEnum.price, "positive"),

    # Food & Beverage
    "kopi enak": (AspectEnum.food_beverage, "positive"),
    "makanan enak": (AspectEnum.food_beverage, "positive"),
    "kopi": (AspectEnum.food_beverage, "positive"),
    "ngopi": (AspectEnum.food_beverage, "positive"),
    "makanan": (AspectEnum.food_beverage, "positive"),
    "minuman": (AspectEnum.food_beverage, "positive"),
    "rasa": (AspectEnum.food_beverage, "positive"),
    "taste": (AspectEnum.food_beverage, "positive"),
    "food_beverage": (AspectEnum.food_beverage, "positive"),
    "pastry": (AspectEnum.food_beverage, "positive"),
    "croissant": (AspectEnum.food_beverage, "positive"),
    "snack": (AspectEnum.food_beverage, "positive"),
}

RECOMMEND_PHRASE_TO_TAGS: dict[str, list[str]] = {
    "wfc": ["WFC", "Fast Wifi"],
    "nugas": ["WFC"],
    "kerja": ["WFC"],
    "wifi": ["Fast Wifi", "WFC"],
    "colokan": ["WFC"],
    "laptop": ["WFC"],
    "suasana nyaman": ["Santai"],
    "cozy": ["Santai"],
    "santai": ["Santai"],
    "nongkrong": ["Santai"],
    "tenang": ["Santai", "WFC"],
    "estetik": ["Estetik"],
    "aesthetic": ["Estetik"],
    "foto": ["Estetik"],
    "tempat luas": ["Keluarga"],
    "luas": ["Keluarga"],
    "keluarga": ["Keluarga"],
    "murah": ["Affordable"],
    "terjangkau": ["Affordable"],
    "ramah kantong": ["Affordable"],
    "harga murah": ["Affordable"],
    "kopi enak": ["Kopi Enak"],
    "kopi": ["Kopi Enak"],
    "outdoor": ["Outdoor"],
    "rooftop": ["Outdoor"],
    "pastry": ["Pastry & Snacks"],
    "croissant": ["Pastry & Snacks"],
}


def _normalize_recommend_aspects(aspects: list[str]) -> tuple[set[AspectEnum], set[str]]:
    from app.db.models import AspectEnum
    valid_aspects: set[AspectEnum] = set()
    target_tags: set[str] = set()

    for item in aspects:
        text = item.lower().strip()
        # 1. Direct phrase map
        if text in RECOMMEND_PHRASE_TO_ASPECT:
            valid_aspects.add(RECOMMEND_PHRASE_TO_ASPECT[text][0])
        # 2. Direct AspectEnum value
        try:
            valid_aspects.add(AspectEnum(text))
        except ValueError:
            pass

        # 3. Substring check against phrases
        for phrase, (asp, _) in RECOMMEND_PHRASE_TO_ASPECT.items():
            if phrase in text or text in phrase:
                valid_aspects.add(asp)

        # 4. Target tags check
        for phrase, tags in RECOMMEND_PHRASE_TO_TAGS.items():
            if phrase in text or text in phrase:
                target_tags.update(tags)

    return valid_aspects, target_tags


async def recommend_cafes(
    db: AsyncSession, aspects: list[str]
) -> RecommendResponse:
    """
    Hybrid ABSA Recommendation:
    1. Normalizes user natural phrases to canonical aspects (ambience, facility, price, food_beverage).
    2. Identifies matching category vibe tags (WFC, Santai, Estetik, etc.).
    3. Computes ABSA positive sentiment scores and SBERT semantic vibe similarity.
    4. Ranks cafes using weighted hybrid scoring, never returning an empty list.
    """
    from app.db.models import AspectEnum

    valid_aspects, target_tags = _normalize_recommend_aspects(aspects)

    # 1. SBERT semantic vibe scoring over indexed cafe corpus
    sbert_scores: dict[uuid.UUID, float] = {}
    try:
        from machine_learning.src.sbert_embedder import SemanticVibeEngine
        query_str = " ".join(aspects)
        engine = SemanticVibeEngine()
        raw_res = engine.search_vibe(query=query_str, limit=50)
        for r in raw_res:
            sbert_scores[uuid.UUID(r["cafe_id"])] = float(r.get("similarity_score", 0.5))
    except Exception:
        pass

    # 2. Fetch ABSA positive sentiment scores per cafe for target aspects
    absa_scores: dict[uuid.UUID, float] = defaultdict(float)
    if valid_aspects:
        stmt = (
            select(
                AspectSentiment.cafe_id,
                func.avg(AspectSentiment.confidence).label("avg_conf"),
                func.count(AspectSentiment.id).label("cnt"),
            )
            .where(
                AspectSentiment.aspect.in_(valid_aspects),
                AspectSentiment.sentiment == "positive",
            )
            .group_by(AspectSentiment.cafe_id)
        )
        rows = (await db.execute(stmt)).all()
        for r in rows:
            # Score combining average confidence and volume (capped at 5)
            absa_scores[r.cafe_id] = float(r.avg_conf) * min(r.cnt, 5) / 5.0

    # 3. Load cafes to rank
    cafes = (
        await db.execute(
            select(Cafe)
            .options(noload(Cafe.reviews))
        )
    ).scalars().all()

    if not cafes:
        return RecommendResponse(recommendations=[], aspects=aspects, count=0)

    # 4. Compute hybrid rank score for each cafe
    scored_cafes: list[tuple[float, Cafe]] = []
    for cafe in cafes:
        # Tag match score (does cafe.categories contain target vibe tags?)
        cafe_cats = set(cafe.categories or [])
        tag_overlap = len(target_tags.intersection(cafe_cats))
        tag_score = tag_overlap / max(len(target_tags), 1) if target_tags else 0.0

        absa_s = absa_scores.get(cafe.id, 0.0)
        sbert_s = sbert_scores.get(cafe.id, 0.4)
        rating_s = (cafe.rating or 4.0) / 5.0

        # Weighted hybrid formula:
        # ABSA aspect alignment (35%) + SBERT vibe similarity (35%) + Tag overlap (20%) + Rating (10%)
        final_score = (absa_s * 0.35) + (sbert_s * 0.35) + (tag_score * 0.20) + (rating_s * 0.10)
        scored_cafes.append((final_score, cafe))

    # Sort descending by final score
    scored_cafes.sort(key=lambda x: x[0], reverse=True)
    top_cafes = [c for _, c in scored_cafes[:20]]

    # 5. Fallback to top-rated cafes if needed (safety check)
    if not top_cafes:
        top_cafes = (
            await db.execute(
                select(Cafe)
                .options(noload(Cafe.reviews))
                .order_by(Cafe.rating.desc(), Cafe.review_count.desc())
                .limit(20)
            )
        ).scalars().all()

    cafe_ids = [c.id for c in top_cafes]
    absa_map = await _get_batch_absa_summaries(db, cafe_ids)
    data: list[CafeListItemSchema] = [
        _cafe_to_schema(c, absa_map.get(c.id, [])) for c in top_cafes
    ]

    return RecommendResponse(
        recommendations=data, aspects=aspects, count=len(data)
    )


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
        import sys
        from pathlib import Path
        backend_dir = Path(__file__).resolve().parent.parent.parent
        project_root = backend_dir.parent
        if str(project_root) not in sys.path:
            sys.path.insert(0, str(project_root))

        from machine_learning.src.sbert_embedder import SemanticVibeEngine
        engine = SemanticVibeEngine()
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

