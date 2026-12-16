from typing import Annotated
from app.api.query_options import CafeQuery
"""
GET  /api/v1/cafes           — Paginated cafe list
GET  /api/v1/cafes/{cafe_id} — Single cafe detail
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.schemas.cafe import (
    CafeDetailSchema,
    CafeListResponse,
    CafeNotificationRequest,
    CafeNotificationSuggestion,
    VibeSearchRequest,
    VibeSearchResponse,
)
from app.services import cafe_notifications, cafe_service

router = APIRouter(prefix="/cafes", tags=["Cafes"])


@router.get("", response_model=CafeListResponse)
async def list_cafes(
    params: Annotated[CafeQuery, Query()],
    db: AsyncSession = Depends(get_db),
) -> CafeListResponse:
    return await cafe_service.get_cafes(
        db, page=params.page, limit=params.limit, shuffle=params.random_order
    )


@router.post("/notification-suggestion", response_model=CafeNotificationSuggestion | None)
async def get_notification_suggestion(
    body: CafeNotificationRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> CafeNotificationSuggestion | None:
    response.headers["Cache-Control"] = "no-store"
    return await cafe_notifications.suggest(db, body)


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

