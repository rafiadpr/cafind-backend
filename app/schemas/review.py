"""
Cafind Backend — Review Pydantic Schemas
==========================================
Matches Flutter's ReviewModel:
  id             → id (UUID as str)
  cafe_id        → cafe_id  (@JsonKey(name: 'cafe_id'))
  author_name    → author_name (@JsonKey(name: 'author_name'))
  text           → text
  rating         → rating
  published_at   → published_at (@JsonKey(name: 'published_at'))
  aspects        → aspects (List<String> — aspect names where sentiment was detected)
"""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.db.models import AspectEnum


class ReviewSchema(BaseModel):
    """
    Review object returned by GET /api/v1/reviews?cafe_id=...
    `aspects` is a list of aspect names where IndoBERT detected any sentiment,
    matching the Flutter ReviewEntity.aspects field.
    """
    id: uuid.UUID
    cafe_id: uuid.UUID
    author_name: str
    text: str
    rating: float
    published_at: datetime
    aspects: list[AspectEnum] = []

    model_config = ConfigDict(from_attributes=True, use_enum_values=True)


class ReviewsResponse(BaseModel):
    """Response for GET /api/v1/reviews."""
    data: list[ReviewSchema]
    cafe_id: uuid.UUID
    total: int
