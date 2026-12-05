from pydantic import field_validator
from app.schemas.normalizers import clean_optional_image
"""
Cafind Backend — Cafe Pydantic Schemas
========================================
These schemas define the exact JSON shape the Flutter app expects.
Always keep these in sync with mobile/lib/data/models/cafe_model.dart.

Flutter model field → Python schema field:
  id             → id (UUID as str)
  name           → name
  address        → address
  latitude       → latitude
  longitude      → longitude
  rating         → rating
  review_count   → review_count  (@JsonKey(name: 'review_count'))
  image_url      → image_url     (@JsonKey(name: 'image_url'))
  categories     → categories
  absa           → absa          (List[AspectSentimentSchema])
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, HttpUrl, StringConstraints

from app.db.models import AspectEnum, SentimentEnum
from app.schemas.review import ReviewSchema


# ─── Sub-schemas ──────────────────────────────────────────────────────────────

class AspectSentimentSchema(BaseModel):
    """
    Matches Flutter's AspectSentimentModel exactly.
    Represents the dominant sentiment for one aspect aggregated across
    all reviews for a cafe.
    """
    aspect: AspectEnum
    sentiment: SentimentEnum
    confidence: float

    model_config = ConfigDict(from_attributes=True, use_enum_values=True)


# ─── Cafe List Item Schema (Lightweight, excludes reviews) ─────────────────────

class CafeListItemSchema(BaseModel):
    """
    Lightweight cafe object returned by:
      GET  /api/v1/cafes        (inside CafeListResponse.data)
      POST /api/v1/search       (inside SearchResponse.results)
      POST /api/v1/recommend    (inside RecommendResponse.recommendations)

    Excludes the full `reviews` relationship to keep payloads small and prevent
    database query timeouts (>30s) during list queries.
    """
    id: uuid.UUID
    name: str
    address: str
    latitude: float
    longitude: float
    rating: float
    review_count: int
    image_url: str | None = None
    opening_hours: str | None = None
    price_range: str | None = None
    price_min: float | None = None
    price_max: float | None = None
    categories: list[str] = []
    absa: list[AspectSentimentSchema] = []

    model_config = ConfigDict(from_attributes=True, use_enum_values=True, populate_by_name=True)

    @field_validator('image_url', mode='before')
    @classmethod
    def normalize_image_url(cls, value):
        return clean_optional_image(value)

# Backward-compatible alias for existing code
CafeSchema = CafeListItemSchema


class CafeNotificationPromo(BaseModel):
    summary: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    source_url: HttpUrl
    ends_at: AwareDatetime


class CafeNotificationRequest(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    deliver_at: AwareDatetime
    previous_cafe_id: uuid.UUID | None = None


class CafeNotificationSuggestion(BaseModel):
    cafe_id: uuid.UUID
    name: str
    kind: Literal["nearby", "popular", "new_listing", "promo"]
    promo_summary: str | None = None


class CafeUpdateSchema(BaseModel):
    """Payload for partial updates via PATCH /api/admin/cafes/{cafe_id}."""
    name: str | None = None
    address: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    rating: float | None = None
    review_count: int | None = None
    image_url: str | None = None
    categories: list[str] | None = None
    phone: str | None = None
    website: str | None = None
    price_range: str | None = None
    price_min: float | None = None
    price_max: float | None = None
    opening_hours: str | None = None
    notification_promo: CafeNotificationPromo | None = None

    model_config = ConfigDict(extra="ignore")


# ─── Cafe Detail Schema (Includes reviews exclusively for GET /cafes/{id}) ───

class CafeDetailSchema(CafeListItemSchema):
    """
    Detailed cafe object returned by GET /api/v1/cafes/{id}.
    Exclusively includes the full `reviews` relationship and contact metadata.
    """
    phone: str | None = None
    website: str | None = None
    reviews: list[ReviewSchema] = []


# ─── Paginated list response ──────────────────────────────────────────────────

class CafeListResponse(BaseModel):
    """
    Lightweight response for GET /api/v1/cafes.
    Flutter datasource reads the `data` key:
      final List<dynamic> data = response.data['data'] ?? response.data;
    """
    data: list[CafeListItemSchema]
    page: int
    limit: int
    total: int
    has_next: bool


# Backward-compatible alias
PaginatedCafesResponse = CafeListResponse


# ─── Search & Recommend responses ─────────────────────────────────────────────

class SearchCafeItem(CafeListItemSchema):
    match_type: Literal["name", "review", "partial"]
    review_excerpt: str | None = None
    review_published_at: datetime | None = None


class SearchResponse(BaseModel):
    """
    Response for POST /api/v1/search.
    Flutter datasource reads the `results` key:
      final List<dynamic> data = response.data['results'] ?? response.data;
    """
    results: list[SearchCafeItem]
    query: str
    count: int
    popular: list[CafeSchema] = Field(default_factory=list)


class RecommendEvidence(BaseModel):
    criterion: str
    excerpt: str
    published_at: datetime


class RecommendCafeItem(CafeListItemSchema):
    matches_all: bool
    review_evidence: list[RecommendEvidence]


class RecommendResponse(BaseModel):
    recommendations: list[RecommendCafeItem]
    aspects: list[str]
    count: int


# ─── Vibe Search (SBERT & ABSA) ───────────────────────────────────────────────

class VibeSearchItemSchema(BaseModel):
    """
    Individual cafe search result item for POST /api/v1/cafes/search-vibe.
    Contains metadata, similarity metrics, ABSA summary, and positive highlights.
    """
    id: uuid.UUID
    name: str
    address: str
    latitude: float
    longitude: float
    rating: float
    review_count: int
    image_url: str | None = None
    categories: list[str] = []
    similarity_score: float
    final_score: float
    highlights: list[str] = []
    absa: list[AspectSentimentSchema] = []

    model_config = ConfigDict(from_attributes=True, use_enum_values=True)


class VibeSearchRequest(BaseModel):
    """Request payload for POST /api/v1/cafes/search-vibe."""
    query: str
    aspect_filters: dict[str, str] | None = None
    limit: int = 10


class VibeSearchResponse(BaseModel):
    """Response payload for POST /api/v1/cafes/search-vibe."""
    query: str
    results: list[VibeSearchItemSchema]
    count: int

