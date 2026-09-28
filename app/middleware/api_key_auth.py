"""Admin API key authentication middleware."""

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader

from app.config import get_settings

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


async def require_admin_api_key(
    api_key: str | None = Security(_api_key_header),
) -> None:
    """
    FastAPI dependency — validates the X-API-Key header for admin endpoints.
    Attach with:  Depends(require_admin_api_key)

    The Playwright scraper must send:
        headers={"X-API-Key": "<ADMIN_API_KEY from .env>"}
    """
    settings = get_settings()
    if not api_key or api_key != settings.ADMIN_API_KEY:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Key header.",
        )
