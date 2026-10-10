"""
PATCH /api/admin/cafes/{cafe_id} — Protected cafe update endpoint
GET   /api/admin/cafes           — Protected cafe list endpoint for admin/script queries

Requires header:  X-API-Key: <ADMIN_API_KEY>
"""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.db.models import Cafe
from app.middleware.api_key_auth import require_admin_api_key
from app.schemas.cafe import CafeListItemSchema, CafeUpdateSchema

router = APIRouter(
    prefix="/cafes",
    tags=["Admin Cafes"],
    dependencies=[Depends(require_admin_api_key)],
)


@router.get("", response_model=list[CafeListItemSchema])
async def list_admin_cafes(
    missing_hours_or_price: bool = Query(
        default=False,
        description="If True, only return cafes missing opening_hours or price_range",
    ),
    limit: int = Query(default=100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
) -> list[CafeListItemSchema]:
    """List cafes with optional filtering for backfill tasks."""
    query = select(Cafe)
    if missing_hours_or_price:
        query = query.where(
            (Cafe.opening_hours.is_(None)) | (Cafe.price_range.is_(None))
        )
    query = query.limit(limit)
    result = await db.execute(query)
    return result.scalars().all()


@router.patch("/{cafe_id}", response_model=CafeListItemSchema)
async def update_cafe(
    cafe_id: uuid.UUID,
    payload: CafeUpdateSchema,
