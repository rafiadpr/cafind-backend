"""Dashboard controls for the existing local ABSA + SBERT runner."""
import sys
from urllib.parse import urlsplit
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.admin.web import templates
from app.config import get_settings
from app.db.database import get_db
from app.db.models import Cafe, Review
from app.services.ml_jobs import JobBusy, PROJECT_ROOT, jobs

router = APIRouter(prefix='/admin/ml', tags=['Admin ML'])


def artifact_info():
    directory = PROJECT_ROOT / 'machine_learning/data/processed'
    result = []
    for name in ('cafe_embeddings.npy', 'cafe_id_map.json'):
        path = directory / name
        stat = path.stat() if path.is_file() else None
        result.append({'name': name, 'exists': stat is not None,
            'size': stat.st_size if stat else 0,
            'modified': stat.st_mtime if stat else None})
    return result


@router.get('', response_class=HTMLResponse)
async def ml_page(request: Request, db: AsyncSession = Depends(get_db)):
    total, processed = (await db.execute(select(func.count(Review.id),
        func.count(Review.id).filter(Review.is_processed.is_(True))))).one()
    total_cafes = (await db.execute(select(func.count(Cafe.id)))).scalar_one()
    return templates.TemplateResponse(request=request, name='ml.html', context={
        'total_reviews': total, 'processed_reviews': processed,
        'pending_reviews': total - processed, 'total_cafes': total_cafes,
        'job': jobs.snapshot(), 'artifacts': artifact_info(),
        'script_exists': jobs.script.is_file(),
    })


@router.get('/status')
def ml_status(response: Response):
    response.headers['Cache-Control'] = 'no-store'
    return {'job': jobs.snapshot(), 'artifacts': artifact_info()}


@router.post('/start', status_code=202)
def start_ml(request: Request,
    batch_size: Annotated[int, Form(ge=1, le=1000)] = 100,
    query: Annotated[str, Form(min_length=1, max_length=512)] = 'tempat nongkrong estetik kopi enak colokan banyak',
):
    # Custom header prevents cross-site HTML form submissions to this local runner.
    origin = request.headers.get('origin')
    if (request.headers.get('x-cafind-request') != 'dashboard'
            or request.headers.get('sec-fetch-site') == 'cross-site'
            or (origin and (urlsplit(origin).scheme, urlsplit(origin).netloc)
                != (request.url.scheme, request.url.netloc))):
        raise HTTPException(403, 'Jalankan proses dari halaman Machine Learning pada dashboard ini.')
    settings = get_settings()
    try:
        state = jobs.start(batch_size, query, settings.DATABASE_URL,
            settings.ADMIN_API_KEY, settings.ML_PYTHON or sys.executable)
    except JobBusy as error:
        raise HTTPException(409, str(error))
    except ValueError as error:
        raise HTTPException(400, str(error))
    except OSError:
        raise HTTPException(500, 'Gagal memulai proses. Periksa interpreter ML dan izin folder .runtime.')
    return {'job': state}