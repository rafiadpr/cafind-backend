"""
POST /api/admin/insert_reviews — Protected scraper ingest endpoint

Requires header:  X-API-Key: <ADMIN_API_KEY>
Request body:     IngestCafePayload (one cafe + its reviews)
Response:         IngestResponse (counts of inserted/skipped)
"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.middleware.api_key_auth import require_admin_api_key
from app.schemas.ingest import IngestCafePayload, IngestResponse
from app.services.ingest_service import ingest_cafe

router = APIRouter(
    prefix="/insert_reviews",
    tags=["Admin"],
    dependencies=[Depends(require_admin_api_key)],
)


@router.post("", response_model=IngestResponse, status_code=201)
async def insert_reviews(
    payload: IngestCafePayload,
    db: AsyncSession = Depends(get_db),
) -> IngestResponse:
    """
    Receives a scraped cafe + reviews payload from the Playwright scraper.

    - Upserts the cafe (by place_id, then name+address fallback).
    - Inserts new reviews, skipping duplicates.
    - Marks all new reviews as `is_processed=False` for the ML pipeline.

    **Auth:** Requires `X-API-Key` header matching `ADMIN_API_KEY` in `.env`.
    The Playwright scraper must send this header with every POST.
    """
    return await ingest_cafe(db, payload)
