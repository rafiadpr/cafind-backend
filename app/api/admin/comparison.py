"""Review-count experiment pages and read-only report downloads."""
from typing import Annotated
from urllib.parse import urlsplit
from fastapi import APIRouter,Depends,Form,HTTPException,Request,Response
from fastapi.responses import HTMLResponse
from sqlalchemy import select,func
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.admin.comparison_reports import report_context, router as reports_router
from app.api.admin.web import templates
from app.config import get_settings
from app.db.database import get_db
from app.db.models import Review
from app.services import review_comparison as service
from app.services.ml_jobs import JobBusy,jobs

router=APIRouter(prefix='/admin/ml/compare',tags=['Admin ML comparison'])
router.include_router(reports_router)


async def available_reviews(db):
    text=func.coalesce(func.nullif(Review.text,''),Review.raw_text,'')
    return (await db.execute(select(func.count(Review.id)).where(
        func.length(func.trim(text))>0))).scalar_one()


@router.get('',response_class=HTMLResponse)
async def comparison_page(request:Request,run:str='',db:AsyncSession=Depends(get_db)):
    job=service.comparison_jobs.snapshot()
    report=report_context(run,job.get('metadata',{}).get('run_id',''))
    return templates.TemplateResponse(request=request,name='comparison.html',context={
        **report,'available_reviews':await available_reviews(db),'job':job,
        'script_exists':service.comparison_jobs.script.is_file(),
    })


@router.get('/status')
def comparison_status(response:Response):
    response.headers['Cache-Control']='no-store'
    job=service.comparison_jobs.snapshot()
    run_id=job.get('metadata',{}).get('run_id','')
    return {'job':job,'result_ready':service.read_report(run_id) is not None}


@router.post('/start',status_code=202)
async def start_comparison(request:Request,
    sizes:Annotated[str,Form(min_length=1,max_length=128)],
    query:Annotated[str,Form(min_length=1,max_length=512)],
    seed:Annotated[int,Form(ge=0,le=2147483647)]=42,
    repeats:Annotated[int,Form(ge=1,le=5)]=3,
    db:AsyncSession=Depends(get_db)):
    origin=request.headers.get('origin')
    if (request.headers.get('x-cafind-request')!='dashboard'
        or request.headers.get('sec-fetch-site')=='cross-site'
        or (origin and (urlsplit(origin).scheme,urlsplit(origin).netloc)
            !=(request.url.scheme,request.url.netloc))):
        raise HTTPException(403,'Jalankan perbandingan dari dashboard ini.')
    try:
        requested=service.parse_sizes(sizes)
        if not query.strip():raise ValueError('Query tidak boleh kosong.')
        count=await available_reviews(db)
        if max(requested)>min(count,10000):
            raise ValueError(f'Tersedia {count} ulasan berteks; kurangi ukuran sampel terbesar.')
        if jobs.snapshot()['busy']:raise JobBusy('Pipeline utama sedang berjalan; tunggu sebelum membandingkan waktu proses.')
        state=service.start_comparison(requested,query.strip(),seed,repeats,get_settings())
    except JobBusy as error:raise HTTPException(409,str(error))
    except ValueError as error:raise HTTPException(400,str(error))
    except OSError:raise HTTPException(500,'Gagal memulai eksperimen; periksa interpreter ML dan izin folder hasil.')
    return {'job':state}
