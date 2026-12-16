"""Read-only dashboard demo. No database or .env required."""
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

from fastapi import FastAPI, Request, Query
from typing import Annotated, Literal
from app.api.admin.comparison_reports import report_context, router as reports_router
from app.services.ml_dataset import SAMPLE_LIMIT, preprocess_samples
from app.services.review_pagination import pagination_context
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

ROOT = Path(__file__).resolve().parent
app = FastAPI(title="Cafind Studio — Demo", docs_url=None, redoc_url=None)
app.mount('/static', StaticFiles(directory=ROOT / 'app/static'), name='static')
app.include_router(reports_router, prefix='/admin/ml/compare')
templates = Jinja2Templates(directory=ROOT / 'app/templates/admin')

cafes = [SimpleNamespace(id=UUID(int=i), name=name, address=address,
    latitude=-7.97, longitude=112.63, rating=rating, review_count=count)
    for i, (name, address, rating, count) in enumerate([
        ('Kopi Senja', 'Jl. Ijen No. 24, Malang', 4.9, 3),
        ('Ruang Teduh', 'Jl. Jakarta No. 18, Malang', 4.8, 3),
        ('Nara Coffee', 'Jl. Soekarno Hatta No. 9, Malang', 4.7, 3),
        ('Titik Temu', 'Jl. Kawi No. 12, Malang', 4.6, 3),
        ('Bumi Brew', 'Jl. Veteran No. 6, Malang', 4.5, 2),
    ], start=1)]
reviews = [SimpleNamespace(id=UUID(int=100+i), cafe_id=cafes[i % 5].id,
    cafe=cafes[i % 5], author_name=name, rating=rating, text=text,
    published_at=datetime(2026, 10, 28-i, tzinfo=timezone.utc), is_processed=i % 3 != 0)
    for i, (name, rating, text) in enumerate([
        ('Alya Putri', 5, 'Suasananya tenang dan kopinya enak. Tempat favorit untuk mengerjakan tugas di sore hari.'),
        ('Rizky Aditya', 5, 'Baristanya ramah, banyak pilihan menu dan area duduk yang nyaman.'),
        ('Nadia Salsabila', 4, 'Latte-nya lembut dan tidak terlalu manis. Cocok untuk ngobrol santai bersama teman.'),
        ('Dimas Pratama', 4, 'Tempatnya estetik dan Wi-Fi cukup stabil. Pasti akan mampir lagi.'),
        ('Sinta Dewi', 5, 'Suka sekali dengan suasananya. Pilihan pastry juga menarik.'),
        ('Fajar Ramadhan', 3, 'Kopinya enak, tetapi waktu tunggu agak lama saat ramai.'),
        ('Citra Lestari', 5, 'Pelayanannya menyenangkan dan tempatnya bersih.'),
        ('Bagas Saputra', 4, 'Nyaman untuk bekerja dan banyak stopkontak.'),
        ('Intan Permata', 2, 'Menu yang diinginkan habis dan pesanan cukup lama datang.'),
        ('Yoga Prasetyo', 5, 'Espresso favorit saya. Akan kembali lagi.'),
        ('Rani Amelia', 4, 'Musiknya pas dan pilihan makanannya enak.'),
        ('Arif Hidayat', 1, 'Pesanan tidak sesuai dan pelayanan perlu ditingkatkan.'),
        ('Dewi Anggraini', 5, 'Tempat yang menyenangkan untuk menghabiskan akhir pekan.'),
        ('Bima Wicaksono', 4, 'Kopi enak dan harga sesuai dengan kualitasnya.'),
    ])]

@app.get('/')
async def home():
    return RedirectResponse('/admin')

@app.get('/admin')
@app.get('/admin/')
async def dashboard(request: Request):
    total = len(reviews)
    counts = {stars: sum(int(review.rating) == stars for review in reviews) for stars in range(1, 6)}
    return templates.TemplateResponse(request=request, name='dashboard.html', context={
        'demo': True, 'total_cafes': len(cafes), 'total_reviews': total,
        'average_rating': sum(c.rating for c in cafes) / len(cafes),
        'processed_reviews': sum(r.is_processed for r in reviews),
        'top_cafes': cafes, 'latest_reviews': reviews[:4],
        'distribution': [(s, counts[s], round(counts[s]/total*100)) for s in range(5, 0, -1)],
    })

@app.get('/admin/cafes')
async def cafe_page(request: Request):
    return templates.TemplateResponse(request=request, name='cafes.html', context={'demo': True, 'cafes': cafes})

@app.get('/admin/reviews')
async def review_page(request: Request, page: Annotated[int, Query(ge=1)] = 1,
        page_size: Annotated[int, Query(ge=1, le=100)] = 20,
        q: Annotated[str, Query(max_length=200)] = '', status: Literal['', 'processed', 'pending'] = ''):
    q = q.strip()
    filtered = [r for r in reviews if (not q or q.casefold() in f'{r.author_name} {r.cafe.name} {r.text}'.casefold())
        and (not status or r.is_processed == (status == 'processed'))]
    pagination = pagination_context(len(filtered), page, page_size, q, status)
    offset = (pagination['page'] - 1) * page_size
    return templates.TemplateResponse(request=request, name='reviews.html', context={
        'demo': True, 'cafes': cafes, 'reviews': filtered[offset:offset+page_size], 'pagination': pagination})


@app.get('/admin/ml')
async def ml_page(request: Request):
    processed = sum(r.is_processed for r in reviews)
    return templates.TemplateResponse(request=request, name='ml.html', context={
        'demo': True, 'total_reviews': len(reviews), 'processed_reviews': processed,
        'pending_reviews': len(reviews) - processed, 'total_cafes': len(cafes),
        'job': {'status': 'idle', 'stage': 0, 'busy': False, 'log': ''},
        'artifacts': [{'name': name, 'exists': False, 'size': 0, 'modified': None}
            for name in ('cafe_embeddings.npy', 'cafe_id_map.json')], 'script_exists': True,
    })


@app.get('/admin/ml/dataset')
async def dataset_page(request: Request, page: Annotated[int, Query(ge=1)] = 1):
    processed = sum(review.is_processed for review in reviews)
    pagination = pagination_context(len(reviews), page, SAMPLE_LIMIT)
    offset = (pagination['page'] - 1) * SAMPLE_LIMIT
    samples = [SimpleNamespace(cafe_name=review.cafe.name, input_text=review.text,
                            is_processed=review.is_processed)
            for review in reviews[offset:offset + SAMPLE_LIMIT]]
    return templates.TemplateResponse(request=request, name='dataset.html', context={
        'demo': True, 'total_cafes': len(cafes), 'total_reviews': len(reviews),
        'processed_reviews': processed, 'pending_reviews': len(reviews) - processed,
        'samples': preprocess_samples(samples, demo=True),
        'pagination': pagination,
    })


@app.get('/admin/ml/compare')
async def comparison_page(request: Request, run: str = ''):
    return templates.TemplateResponse(request=request, name='comparison.html', context={
        'demo': True, **report_context(run),
    })
