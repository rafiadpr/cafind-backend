"""
POST /api/v1/search — Semantic search (SBERT stub → real in Phase 5)

Request body:  { "query": "kafe dengan wifi kencang dan kopi enak" }
Response:      { "results": [...cafes...], "query": "...", "count": N }
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.schemas.cafe import SearchResponse
from app.services import cafe_service

router = APIRouter(prefix="/search", tags=["Search"])


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=500)
    limit: int = Field(default=15, ge=1, le=50)


@router.post("", response_model=SearchResponse)
async def semantic_search(
    body: SearchRequest,
    db: AsyncSession = Depends(get_db),
) -> SearchResponse:
    """
    Multi-tiered semantic search over cafe corpus:
      - Tier 1: SBERT sentence embeddings + ABSA sentiment ranking boost.
      - Tier 2: Keyword full-text matching across cafe names, addresses, and reviews.
      - Tier 3: Popular top-rated cafes graceful degradation fallback.

    Flutter calls this with `{"query": "<user typed text>"}`.
    """
    return await cafe_service.semantic_search(db, body.query, limit=body.limit)
