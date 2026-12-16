from datetime import datetime, timedelta, timezone
from math import degrees
from random import choice

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Cafe
from app.schemas.cafe import (
    CafeNotificationPromo,
    CafeNotificationRequest,
    CafeNotificationSuggestion,
)

EARTH_RADIUS_KM = 6371
RADIUS_KM = 5
POPULAR_REVIEW_COUNT = 100
NEW_LISTING_AGE = timedelta(days=30)


async def suggest(
    db: AsyncSession, request: CafeNotificationRequest
) -> CafeNotificationSuggestion | None:
    latitude_window = degrees(RADIUS_KM / EARTH_RADIUS_KM)
    latitude_rad = func.radians(request.latitude)
    cafe_latitude_rad = func.radians(Cafe.latitude)
    # The spherical law of cosines also covers the longitude wrap at ±180°.
    cosine_distance = (
        func.sin(latitude_rad) * func.sin(cafe_latitude_rad)
        + func.cos(latitude_rad)
        * func.cos(cafe_latitude_rad)
        * func.cos(func.radians(Cafe.longitude - request.longitude))
    )
    query = select(
        Cafe.id, Cafe.name, Cafe.review_count, Cafe.created_at, Cafe.notification_promo
    ).where(
        Cafe.latitude.between(
            request.latitude - latitude_window, request.latitude + latitude_window
        ),
        cosine_distance >= func.cos(RADIUS_KM / EARTH_RADIUS_KM),
    )
    nearby = (await db.execute(query)).all()
    if not nearby:
        return None
    candidates = [cafe for cafe in nearby if cafe.id != request.previous_cafe_id] or nearby
    now = datetime.now(timezone.utc)
    deliver_at = max(now, request.deliver_at)
    promos = []
    for cafe in candidates:
        if cafe.notification_promo:
            promo = CafeNotificationPromo.model_validate(cafe.notification_promo)
            if promo.ends_at > deliver_at:
                promos.append((cafe, promo.summary))

    featured = {
        "popular": [(cafe, None) for cafe in candidates if cafe.review_count >= POPULAR_REVIEW_COUNT],
        "new_listing": [
            (cafe, None) for cafe in candidates if cafe.created_at >= deliver_at - NEW_LISTING_AGE
        ],
        "promo": promos,
    }
    eligible = [(kind, group) for kind, group in featured.items() if group]
    kind, group = choice(eligible) if eligible else ("nearby", [(cafe, None) for cafe in candidates])
    cafe, promo_summary = choice(group)
    return CafeNotificationSuggestion(
        cafe_id=cafe.id, name=cafe.name, kind=kind, promo_summary=promo_summary
    )
