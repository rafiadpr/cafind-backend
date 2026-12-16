from typing import Literal
from pydantic import BaseModel, Field

class CafeQuery(BaseModel):
    page: int = Field(default=1, ge=1)
    limit: int = Field(default=20, ge=1, le=100)
    shuffle: bool = False
    sort_by: Literal['rating', 'random'] | None = None

    @property
    def random_order(self):
        return self.shuffle or self.sort_by == 'random'
