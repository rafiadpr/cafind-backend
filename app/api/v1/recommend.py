"""
POST /api/v1/recommend — ABSA-based recommendations (stub → real in Phase 5)

Request body:  { "aspects": ["wifi", "taste", "price"] }
Response:      { "recommendations": [...cafes...], "aspects": [...], "count": N }
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.schemas.cafe import RecommendResponse
from app.services import cafe_service

router = APIRouter(prefix="/recommend", tags=["Recommend"])


class RecommendRequest(BaseModel):
    aspects: list[str] = Field(
        ...,
        min_length=1,
        description="List of aspects to filter on: taste, price, service, ambience, wifi",
    )


@router.post("", response_model=RecommendResponse)
async def get_recommendations(
    body: RecommendRequest,
    db: AsyncSession = Depends(get_db),
) -> RecommendResponse:
    """
    Returns cafes with positive ABSA scores, matching vibe tags, and SBERT similarity
    for the requested aspects.
    """
    return await cafe_service.recommend_cafes(db, body.aspects)
