from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.schemas.cafe import RecommendResponse
from app.services import cafe_service

router = APIRouter(prefix="/recommend", tags=["Recommend"])


class RecommendRequest(BaseModel):
    aspects: list[str] = Field(..., min_length=1)
    review_max_age_years: Literal[1, 2] = 2


@router.post("", response_model=RecommendResponse)
async def get_recommendations(
    body: RecommendRequest,
    db: AsyncSession = Depends(get_db),
) -> RecommendResponse:
    return await cafe_service.recommend_cafes(
        db, body.aspects, review_max_age_years=body.review_max_age_years,
    )
