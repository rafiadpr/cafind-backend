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

