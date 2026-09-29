"""
GET  /api/v1/cafes           — Paginated cafe list
GET  /api/v1/cafes/{cafe_id} — Single cafe detail
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.schemas.cafe import (
    CafeDetailSchema,
    CafeListResponse,
    VibeSearchRequest,
    VibeSearchResponse,
)
from app.services import cafe_service

router = APIRouter(prefix="/cafes", tags=["Cafes"])


@router.get("", response_model=CafeListResponse)
async def list_cafes(
    page: int = Query(default=1, ge=1, description="Page number (1-indexed)"),
    limit: int = Query(default=20, ge=1, le=100, description="Items per page"),
    shuffle: bool = Query(default=False, description="Randomize cafe order on refresh"),
    sort_by: str | None = Query(default=None, description="Sorting mode ('random', 'rating', etc.)"),
    db: AsyncSession = Depends(get_db),
) -> CafeListResponse:
    """
    Returns a lightweight paginated list of cafes sorted by rating (desc) or randomized if shuffle=True.
    Excludes the full reviews relationship to keep payload minimal and prevent timeouts.
    """
    is_shuffled = shuffle or (sort_by == "random")
    return await cafe_service.get_cafes(db, page=page, limit=limit, shuffle=is_shuffled)


@router.get("/{cafe_id}", response_model=CafeDetailSchema)
async def get_cafe(
    cafe_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> CafeDetailSchema:
    """
    Returns a single cafe by its UUID, including full ABSA summary and full reviews.
    """
    cafe = await cafe_service.get_cafe_by_id(db, cafe_id)
    if cafe is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Cafe '{cafe_id}' not found.",
        )
    return cafe
 
 
@router.post("/search-vibe", response_model=VibeSearchResponse)
async def search_vibe(
    body: VibeSearchRequest,
    db: AsyncSession = Depends(get_db),
) -> VibeSearchResponse:
    """
    Semantic Vibe Search endpoint using SBERT vector similarity and ABSA aspect filters.
    Returns ranked cafes with relevance scores, ABSA profiles, and review highlights.
    """
    return await cafe_service.search_vibe(
        db,
        query=body.query,
        aspect_filters=body.aspect_filters,
        limit=body.limit,
    )

