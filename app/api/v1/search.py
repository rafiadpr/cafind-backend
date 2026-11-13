from typing import Literal

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.search_input import SearchInput
from app.db.database import get_db
from app.schemas.cafe import SearchResponse
from app.services import cafe_service

router = APIRouter(prefix="/search", tags=["Search"])


class SearchRequest(SearchInput):
    review_max_age_years: Literal[1, 2] = 2


@router.post("", response_model=SearchResponse)
async def semantic_search(
    body: SearchRequest,
    db: AsyncSession = Depends(get_db),
) -> SearchResponse:
    """Return evidence-backed matches, with popular suggestions in a separate field."""
    return await cafe_service.semantic_search(
        db, body.query, limit=body.limit, review_max_age_years=body.review_max_age_years,
    )
