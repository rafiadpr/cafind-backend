"""Dashboard controls for the existing local ABSA + SBERT runner."""
import sys
from collections import defaultdict
from urllib.parse import urlsplit
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.admin.ml_demo import router as demo_router
from app.api.admin.web import templates
from app.config import get_settings
from app.db.database import get_db
from app.db.models import AspectSentiment, Cafe, Review
from app.ml_paths import ML_DATA_DIR
from app.services.ml_dataset import SAMPLE_LIMIT, preprocess_samples
from app.services.ml_jobs import JobBusy, jobs
from app.services.review_pagination import pagination_context

router = APIRouter(prefix='/admin/ml', tags=['Admin ML'])
router.include_router(demo_router)


def artifact_info():
    directory = ML_DATA_DIR
    result = []
    for name in ('cafe_embeddings.npy', 'cafe_id_map.json'):
        path = directory / name
        stat = path.stat() if path.is_file() else None
        result.append({'name': name, 'exists': stat is not None,
            'size': stat.st_size if stat else 0,
            'modified': stat.st_mtime if stat else None})
    return result


async def dataset_counts(db: AsyncSession):
    total, processed = (await db.execute(select(func.count(Review.id),
        func.count(Review.id).filter(Review.is_processed.is_(True))))).one()
    total_cafes = (await db.execute(select(func.count(Cafe.id)))).scalar_one()
    return {
        'total_reviews': total, 'processed_reviews': processed,
        'pending_reviews': total - processed, 'total_cafes': total_cafes,
    }


@router.get('', response_class=HTMLResponse)
async def ml_page(request: Request, db: AsyncSession = Depends(get_db)):
    return templates.TemplateResponse(request=request, name='ml.html', context={
        **await dataset_counts(db),
        'job': jobs.snapshot(), 'artifacts': artifact_info(),
        'script_exists': jobs.script.is_file(),
    })


@router.get('/dataset', response_class=HTMLResponse)
async def dataset_page(
    request: Request, db: AsyncSession = Depends(get_db),
    page: Annotated[int, Query(ge=1)] = 1,
):
    # Match ABSA's preference for Review.text, falling back to Review.raw_text.
    input_text = func.coalesce(func.nullif(Review.text, ''), Review.raw_text, '')
    has_text = input_text.regexp_match(r'\S')
    total = (await db.execute(select(func.count()).select_from(Review).where(has_text))).scalar_one()
    pagination = pagination_context(total, page, SAMPLE_LIMIT)
    has_aspects = Review.is_processed.is_(True) & select(AspectSentiment.review_id).where(
        AspectSentiment.review_id == Review.id
    ).exists()
    # Show a representative review for each cafe before showing its other reviews.
    ranked = (
        select(
            Review.id, Cafe.name.label('cafe_name'), Review.is_processed,
            input_text.label('input_text'), Review.published_at,
            has_aspects.label('has_aspects'),
            func.row_number().over(
                partition_by=Review.cafe_id,
                order_by=(has_aspects.desc(), Review.published_at.desc(), Review.id),
            ).label('cafe_order'),
        )
        .join_from(Review, Cafe)
        .where(has_text)
        .subquery()
    )
    reviews = (await db.execute(
        select(ranked.c.id, ranked.c.cafe_name, ranked.c.is_processed, ranked.c.input_text)
        .order_by(ranked.c.cafe_order, ranked.c.has_aspects.desc(), ranked.c.published_at.desc(), ranked.c.id)
        .limit(SAMPLE_LIMIT)
        .offset((pagination['page'] - 1) * SAMPLE_LIMIT)
    )).all()
    aspects_by_review = defaultdict(list)
    processed_ids = [review.id for review in reviews if review.is_processed]
    if processed_ids:
        results = await db.execute(
            select(AspectSentiment.review_id, AspectSentiment.aspect, AspectSentiment.sentiment)
            .where(AspectSentiment.review_id.in_(processed_ids))
            .distinct()
            .order_by(AspectSentiment.aspect, AspectSentiment.sentiment)
        )
        for review_id, aspect, sentiment in results.all():
            aspects_by_review[review_id].append((aspect.value, sentiment.value))

    samples = preprocess_samples(reviews)
    for review, sample in zip(reviews, samples, strict=True):
        sample['aspects'] = aspects_by_review.get(review.id, [])
    return templates.TemplateResponse(request=request, name='dataset.html', context={
        **await dataset_counts(db),
        'samples': samples,
        'pagination': pagination,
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
