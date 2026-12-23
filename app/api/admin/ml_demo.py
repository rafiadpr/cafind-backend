"""Authenticated ML dashboard endpoints and preprocessing import."""
import csv
import logging
import os
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.api.admin.web import templates
from app.config import get_settings
from app.db.database import get_db
from app.ml_paths import ML_DIR, create_absa_pipeline
from app.services import cafe_service, ml_demo as data
from app.services.ml_jobs import ROOT, JobBusy, MLJobs
from app.services.preprocessing_import import import_payloads, read_payloads, refresh_raw_csv
from app.services.review_pagination import pagination_context

router = APIRouter()
logger = logging.getLogger(__name__)
scraping = MLJobs(ROOT / ".runtime/ml-scraping", ML_DIR / "scripts/scraper.py")
preprocessing = MLJobs(ROOT / ".runtime/ml-preprocessing", ML_DIR / "scripts/preprocess.py")
evaluation = MLJobs(ROOT / ".runtime/ml-evaluation", ML_DIR / "evaluation/compare_absa.py")
JOBS = {"scraping": scraping, "preprocessing": preprocessing, "evaluation": evaluation}
ML_VENV_PYTHON = ML_DIR / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
SCRAPER_PYTHON = ML_VENV_PYTHON if ML_VENV_PYTHON.is_file() else Path(sys.executable)

EXAMPLES = {
    "Negasi": "WiFi tidak cepat, tetapi kopinya enak.",
    "Kata penguat": "Kopinya enak banget, tapi tempatnya agak panas.",
    "Ragam informal": "Kopinya wenak dan harganya murce.",
    "Hiperbola": "Kopinya enak sampai ingin beli satu galon!",
    "Sarkasme": "WiFi-nya cepat sekali, cuma butuh sejam untuk buka satu halaman.",
}
ASPECTS = {
    "ambience": "Suasana", "facility": "Fasilitas",
    "price": "Harga", "food_beverage": "Makanan dan minuman",
}
POLARITIES = {"positive": "Positif", "negative": "Negatif", "neutral": "Netral", "absent": "Tidak ada"}


def page(request, section, **context):
    return templates.TemplateResponse(request=request, name=f"ml_{section}.html", context={
        "section": section, "aspects": ASPECTS, "polarities": POLARITIES,
        "date_label": data.date_label, **context,
    })


def require_dashboard_request(request):
    if request.headers.get("x-cafind-request") != "dashboard":
        raise HTTPException(403, "Jalankan proses dari dashboard Cafind.")


def start_job(request, job, arguments, label, run_id, *, fallback_python=None, metadata=None):
    require_dashboard_request(request)
    try:
        settings = get_settings()
        state = job.start(1, label, "", "", settings.ML_PYTHON or fallback_python,
                          runner_args=arguments, metadata={"run_id": run_id, **(metadata or {})})
    except JobBusy as error:
        raise HTTPException(409, str(error)) from error
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    except OSError as error:
        logger.exception("Cannot start local ML job")
        raise HTTPException(500, "Proses gagal dimulai. Periksa ML_PYTHON dan izin folder .runtime.") from error
    return {"job": state}


@router.get("/scraping", response_class=HTMLResponse)
def scraping_page(request: Request, source: Literal["raw", "latest"] = "raw",
                  kind: Literal["cafes", "reviews"] = "reviews",
                  q: Annotated[str, Query(max_length=200)] = "",
                  number: Annotated[int, Query(alias="page", ge=1)] = 1):
    job = scraping.snapshot()
    run_id = job.get("metadata", {}).get("run_id")
    directory = data.RAW if source == "raw" else scraping.directory / "runs" / (run_id or "pending")
    error = None
    try:
        cafes = data.raw_rows(directory, "cafes")
        reviews = data.raw_rows(directory, "reviews")
    except (OSError, ValueError, csv.Error):
        logger.exception("Cannot read scraper CSV files")
        cafes, reviews = [], []
        error = "CSV gagal dibaca. Periksa izin dan format berkas, lalu muat ulang halaman."
    names = {row.get("cafe_id"): row.get("name") for row in cafes}
    rows = cafes if kind == "cafes" else reviews
    if kind == "reviews":
        rows = [{**row, "name": names.get(row.get("cafe_id"))} for row in rows]
    term = q.strip().casefold()
    if term:
        rows = [row for row in rows if any(term in value.casefold() for value in row.values()
                                          if isinstance(value, str))]
    pagination = pagination_context(len(rows), number)
    timestamps = [row["scraped_at"] for row in [*cafes, *reviews] if row.get("scraped_at")]
    queries = sorted({row["source_query"] for row in cafes if row.get("source_query")})
    return page(request, "scraping", job=job, source=source, kind=kind, q=q, error=error,
                cafes=len(cafes), reviews=len(reviews), pagination=pagination, queries=queries,
                rows=rows[pagination["start"] - 1:pagination["end"]] if rows else [],
                scraped_at=max(timestamps, default=None))


@router.post("/scraping/start", status_code=202)
def start_scraping(request: Request,
                   query: Annotated[str, Form(min_length=1, max_length=150)],
                   max_cafes: Annotated[int, Form(ge=1, le=50)] = 3,
                   reviews_per_cafe: Annotated[int, Form(ge=1, le=30)] = 5,
                   browser: Annotated[Literal["chrome", "chromium"], Form()] = "chromium",
                   browser_mode: Annotated[Literal["visible", "headless"], Form()] = "headless"):
    if not query.strip():
        raise HTTPException(400, "Isi kueri Google Maps.")
    run_id = uuid4().hex
    output = scraping.directory / "runs" / run_id
    arguments = [
        f"--query={query.strip()}", "--max-cafes", str(max_cafes),
        "--reviews-per-cafe", str(reviews_per_cafe), "--output-dir", str(output),
        "--browser", browser, "--no-backend",
    ]
    if browser_mode == "headless":
        arguments.append("--headless")
    return start_job(
        request, scraping, arguments, query.strip(), run_id,
        fallback_python=str(SCRAPER_PYTHON) if SCRAPER_PYTHON.is_file() else None,
    )


def preprocessing_source():
    completed = scraping.latest_completed()
    run_id = completed.get("metadata", {}).get("run_id")
    if run_id:
        return scraping.directory / "runs" / run_id, {
            "label": "Hasil scraping", "query": completed.get("query"),
            "finished_at": completed.get("finished_at"), "run_id": run_id,
        }
    return data.RAW, {"label": "Arsip data/raw"}


@router.get("/preprocessing", response_class=HTMLResponse)
def preprocessing_page(request: Request):
    job = preprocessing.snapshot()
    directory, source = preprocessing_source()
    path = directory / "reviews.csv"
    stats, error = None, None
    if path.is_file():
        try:
            stats = data.raw_review_stats(path, path.stat().st_mtime_ns)
        except (OSError, ValueError, csv.Error):
            logger.exception("Cannot read raw review statistics")
            error = "Statistik CSV gagal dimuat. Periksa berkas ulasan mentah."
    run_id = job.get("metadata", {}).get("run_id")
    latest, result_error = None, None
    if job["status"] == "completed" and run_id:
        try:
            latest = data.preprocessing_result(preprocessing.directory / "runs" / run_id)
        except (OSError, ValueError, KeyError, csv.Error):
            logger.exception("Cannot read preprocessing output")
            result_error = "CSV hasil preprocessing gagal dibaca. Periksa folder hasil proses."
    return page(request, "preprocessing", job=job, latest=latest, result_error=result_error,
                result_source=job.get("metadata", {}).get("source"), source=source,
                stats=stats, error=error, examples=EXAMPLES)


@router.post("/preprocessing/start", status_code=202)
def start_preprocessing(request: Request):
    directory, source = preprocessing_source()
    if not all((directory / name).is_file() for name in ("cafes.csv", "reviews.csv")):
        raise HTTPException(409, "Sumber preprocessing memerlukan cafes.csv dan reviews.csv. Periksa hasil scraping atau arsip data/raw.")
    run_id = uuid4().hex
    output = preprocessing.directory / "runs" / run_id
    return start_job(
        request, preprocessing, ["--raw-dir", str(directory), "--output-dir", str(output)],
        "Preprocessing CSV", run_id,
        fallback_python=str(SCRAPER_PYTHON) if SCRAPER_PYTHON.is_file() else None,
        metadata={"source": source},
    )


@router.post("/preprocessing/import", response_class=HTMLResponse)
async def import_preprocessing(request: Request, run_id: Annotated[str, Form(pattern=r"^[a-f0-9]{32}$")],
                               db: AsyncSession = Depends(get_db)):
    require_dashboard_request(request)
    job = await run_in_threadpool(preprocessing.snapshot)
    if job["status"] != "completed" or run_id != job.get("metadata", {}).get("run_id"):
        raise HTTPException(409, "Hasil preprocessing sudah berubah atau belum selesai. Muat ulang halaman.")
    try:
        payloads = await run_in_threadpool(read_payloads, preprocessing.directory / "runs" / run_id)
    except (OSError, ValueError, csv.Error) as error:
        logger.warning("Cannot import preprocessing CSV for run %s (%s)", run_id, type(error).__name__)
        raise HTTPException(400, "CSV hasil preprocessing kosong atau berisi data yang tidak valid.") from error
    try:
        result = await import_payloads(db, payloads)
        await db.commit()
    except JobBusy as error:
        raise HTTPException(409, str(error)) from error
    except (SQLAlchemyError, OSError) as error:
        logger.exception("Cannot save preprocessing import for run %s", run_id)
        raise HTTPException(503, "Impor gagal. Periksa koneksi dan data kafe di database, lalu coba lagi.") from error
    try:
        export = await run_in_threadpool(refresh_raw_csv, data.RAW, get_settings().DATABASE_URL)
    except Exception as error:
        # Import has committed. Report the export failure independently.
        logger.error("Cannot refresh raw CSV after import %s (%s)", run_id, type(error).__name__)
        export = None
    return page(request, "preprocessing_import", report=result, export=export)


@router.get("/analysis", response_class=HTMLResponse)
def analysis_page(request: Request):
    return page(request, "analysis", examples=EXAMPLES)


@router.post("/analysis/review", response_class=HTMLResponse)
def review_demo(request: Request, text: Annotated[str, Form(min_length=1, max_length=4000)],
                mode: Annotated[Literal["preprocessing", "analysis"], Form()] = "analysis"):
    text = text.strip()
    if not text:
        raise HTTPException(400, "Isi teks ulasan.")
    try:
        pipeline = create_absa_pipeline()
        trace = {}
        results = [asdict(result) for result in pipeline.extract_aspects(text, trace=trace)]
        cleaning = None
        if mode == "preprocessing":
            from scripts.preprocess import MIN_REVIEW_WORDS, clean_text, compute_text_stats

            stages = []
            cleaned = clean_text(text, trace=stages)
            before = compute_text_stats(text)
            after = compute_text_stats(cleaned)
            cleaning = {"stages": stages, "before": before, "after": after,
                        "passes": after["word_count"] >= MIN_REVIEW_WORDS, "minimum": MIN_REVIEW_WORDS}
    except ImportError as error:
        raise HTTPException(503, "Pipeline ABSA gagal dimuat. Periksa repo cafind-machine-learning.") from error
    return page(request, "review_result", trace=trace, results=results, cleaning=cleaning,
                mode=mode, text=text)


@router.post("/analysis/search", response_class=HTMLResponse)
async def search_demo(request: Request,
                      mode: Annotated[Literal["sbert", "semantic", "filter"], Form()],
                      query: Annotated[str, Form(max_length=512)] = "",
                      years: Annotated[int, Form(ge=1, le=2)] = 2,
                      db: AsyncSession = Depends(get_db)):
    query = query.strip()
    if not query:
        raise HTTPException(400, "Isi kueri atau kriteria pencarian.")
    result, scores = None, {}
    try:
        if mode == "sbert":
            result = await run_in_threadpool(data.sbert_demo, query)
        elif mode == "semantic":
            result = await cafe_service.semantic_search(
                db, query, limit=10, review_max_age_years=years, ranking_scores=scores,
            )
        else:
            criteria = list(dict.fromkeys(part.strip() for part in query.split(",") if part.strip()))
            if not 1 <= len(criteria) <= 8:
                raise HTTPException(400, "Isi 1 sampai 8 kriteria, pisahkan dengan koma.")
            result = await cafe_service.recommend_cafes(db, criteria, review_max_age_years=years)
    except HTTPException:
        raise
    except Exception as error:
        logger.exception("ML search demo failed (%s)", mode)
        detail = ("SBERT gagal dimuat. Periksa model lokal dan berkas indeks."
                  if mode == "sbert" else "Pencarian gagal. Periksa koneksi ke database, lalu coba lagi.")
        raise HTTPException(503, detail) from error
    return page(request, "search_result", mode=mode, result=result, scores=scores, years=years)


def evaluation_sources():
    settings = get_settings()
    directory = Path(settings.ML_EVALUATION_DATA_DIR).expanduser() if settings.ML_EVALUATION_DATA_DIR else (
        ML_DIR / "data" / "labeled"
    )
    return directory.resolve()


@router.get("/evaluation", response_class=HTMLResponse)
def evaluation_page(request: Request):
    job = evaluation.snapshot()
    run_id = job.get("metadata", {}).get("run_id")
    latest = (data.read_report(evaluation.directory / "runs" / run_id / "results.json")
              if job["status"] == "completed" and run_id else None)
    return page(request, "evaluation", job=job, saved=data.read_report(data.SAVED_EVALUATION),
                latest=latest, notebook=data.notebook_output(), sample_report=data.stored_comparison())


@router.post("/evaluation/start", status_code=202)
def start_evaluation(request: Request):
    directory = evaluation_sources()
    reviews = data.RAW / "reviews.csv"
    if not all(path.is_file() for path in (
        directory / "dataset-validasi-absa-f3-cafind.csv",
        directory / "hasil-evaluasi-absa-f4-cafind.xlsx",
        reviews,
    )):
        raise HTTPException(409, "Berkas label evaluasi belum lengkap. Periksa ML_EVALUATION_DATA_DIR dan CSV ulasan mentah.")
    run_id = uuid4().hex
    output = evaluation.directory / "runs" / run_id / "results.json"
    return start_job(request, evaluation, [str(directory), str(reviews), str(output)],
                     "Evaluasi ABSA", run_id)


@router.get("/jobs/{kind}")
def job_status(response: Response, kind: Literal["scraping", "preprocessing", "evaluation"]):
    response.headers["Cache-Control"] = "no-store"
    return {"job": JOBS[kind].snapshot()}


@router.get("/methods", response_class=HTMLResponse)
def methods_page(request: Request):
    return page(request, "methods", notebook=data.notebook_output())
