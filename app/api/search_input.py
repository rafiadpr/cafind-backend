from pydantic import BaseModel, ConfigDict, Field

class SearchInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=15, ge=1, le=50)
