"""
GET /api/v1/reviews?cafe_id=<uuid> — Reviews for a specific cafe
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.schemas.review import ReviewsResponse
from app.services import cafe_service

router = APIRouter(prefix="/reviews", tags=["Reviews"])


@router.get("", response_model=ReviewsResponse)
async def list_reviews(
    cafe_id: uuid.UUID = Query(..., description="UUID of the cafe to fetch reviews for"),
    limit: int = Query(default=50, ge=1, le=200, description="Max reviews to return"),
    db: AsyncSession = Depends(get_db),
) -> ReviewsResponse:
    """
    Returns all reviews for a given cafe, ordered by date (newest first).
    Each review includes a list of detected ABSA aspect names.
    """
    result = await cafe_service.get_reviews(db, cafe_id=cafe_id, limit=limit)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Cafe '{cafe_id}' not found.",
        )
    return result
