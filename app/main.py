"""
Cafind Backend — FastAPI Application Factory
=============================================
All routes registered here. Prefixes match Flutter's ApiEndpoints constants:

  Flutter constant          Backend route
  ─────────────────────     ──────────────────────────────
  /api/v1/cafes         →   GET  /api/v1/cafes
  /api/v1/cafes/{id}    →   GET  /api/v1/cafes/{cafe_id}
  /api/v1/reviews       →   GET  /api/v1/reviews?cafe_id=
  /api/v1/search        →   POST /api/v1/search
  /api/v1/recommend     →   POST /api/v1/recommend
  /api/admin/insert_reviews → POST /api/admin/insert_reviews  (X-API-Key protected)
"""

from pathlib import Path
from fastapi.staticfiles import StaticFiles
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.admin import cafes as admin_cafes, ingest as admin_ingest, web as admin_web
from app.api.admin import ml as admin_ml, comparison as admin_comparison
from app.api.admin import notifications as admin_notifications
from app.api.v1 import cafes, recommend, reviews, search
from app.config import get_settings
from app.middleware.admin_web_auth import require_admin_web

settings = get_settings()

app = FastAPI(
    title="Cafind API",
    description=(
        "Smart cafe recommendation API for Malang, Indonesia. "
        "Rule-based aspect sentiment analysis and pretrained SBERT semantic search."
    ),
    version="0.2.0",
    docs_url="/docs" if not settings.is_production else None,
    redoc_url="/redoc" if not settings.is_production else None,
)

# ── CORS ──────────────────────────────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Public API v1 routes ──────────────────────────────────────────────────────
app.include_router(cafes.router,     prefix="/api/v1")
app.include_router(reviews.router,   prefix="/api/v1")
app.include_router(search.router,    prefix="/api/v1")
app.include_router(recommend.router, prefix="/api/v1")

# ── Protected Admin routes ────────────────────────────────────────────────────
app.include_router(admin_ingest.router, prefix="/api/admin")
app.include_router(admin_cafes.router,  prefix="/api/admin")
app.include_router(admin_web.router, dependencies=[Depends(require_admin_web)])
app.include_router(admin_notifications.router, dependencies=[Depends(require_admin_web)])
app.include_router(admin_ml.router, dependencies=[Depends(require_admin_web)])
app.include_router(admin_comparison.router, dependencies=[Depends(require_admin_web)])


# ── System endpoints ──────────────────────────────────────────────────────────

@app.get("/health", tags=["System"])
async def health_check():
    """Liveness probe — returns 200 if the server is running."""
    return {"status": "ok", "service": "cafind-api", "env": settings.APP_ENV}

app.mount("/static", StaticFiles(directory=Path(__file__).resolve().parent / "static"), name="static")


@app.get("/", include_in_schema=False)
async def admin_home():
    from fastapi.responses import RedirectResponse
    return RedirectResponse("/admin")
