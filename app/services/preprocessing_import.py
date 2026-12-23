"""Validate preprocessing CSVs and import them through the scraper ingest service."""
import ast
import asyncio
import csv
from collections import defaultdict
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ml_paths import _use_ml_checkout
from app.schemas.ingest import IngestCafePayload, IngestReviewPayload
from app.services.ingest_service import ingest_cafe
from app.services.ml_jobs import JobBusy

IMPORT_LOCK = 0x43414649


def refresh_raw_csv(directory: Path, database_url: str):
    _use_ml_checkout()
    from scripts.export_database_csv import export_database

    return asyncio.run(export_database(directory, database_url=database_url))


def csv_rows(path: Path, required: set[str]):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if not required.issubset(reader.fieldnames or []):
            raise ValueError(f"Kolom wajib tidak lengkap di {path.name}.")
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"Baris {reader.line_num} di {path.name} tidak lengkap.")
            yield row


def categories_from_csv(value: str) -> list[str]:
    value = value.strip()
    if not value:
        return []
    if not value.startswith("["):
        return [value]
    try:
        categories = ast.literal_eval(value)
    except (SyntaxError, ValueError) as error:
        raise ValueError("Format kategori kafe tidak valid.") from error
    if not isinstance(categories, list) or not all(isinstance(item, str) for item in categories):
        raise ValueError("Format kategori kafe tidak valid.")
    return categories


def read_payloads(directory: Path) -> list[IngestCafePayload]:
    reviews = defaultdict(list)
    for row in csv_rows(directory / "reviews_clean.csv",
                        {"review_id", "cafe_id", "author_name", "text", "text_clean", "published_at"}):
        reviews[row["cafe_id"]].append(IngestReviewPayload(
            review_id=row["review_id"], author_name=row["author_name"],
            text=row["text_clean"], raw_text=row["text"], rating=row.get("rating") or None,
            published_at=row["published_at"], scraped_at=row.get("scraped_at") or None,
            likes=row.get("likes") or 0,
        ))

    cafes = []
    cafe_fields = {"cafe_id", "name", "address", "latitude", "longitude", "review_count"}
    optional_fields = ("place_id", "image_url", "phone", "website", "price_range",
                       "price_min", "price_max", "opening_hours")
    for row in csv_rows(directory / "cafes_clean.csv", cafe_fields):
        if not row["cafe_id"] or not row["name"].strip():
            raise ValueError("ID dan nama kafe wajib terisi.")
        cafes.append(IngestCafePayload(
            cafe_id=row["cafe_id"], name=row["name"], address=row["address"],
            latitude=row["latitude"] or None, longitude=row["longitude"] or None,
            review_count=row["review_count"], rating=row.get("rating") or None,
            categories=categories_from_csv(row.get("categories", "")),
            reviews=reviews.pop(row["cafe_id"], []),
            **{field: row.get(field) or None for field in optional_fields},
        ))
    if reviews:
        raise ValueError("Ada ulasan bersih tanpa kafe yang cocok.")
    if not cafes:
        raise ValueError("Hasil preprocessing tidak memuat kafe untuk diimpor.")
    return cafes


async def import_payloads(db: AsyncSession, payloads: list[IngestCafePayload]):
    if not await db.scalar(select(func.pg_try_advisory_xact_lock(IMPORT_LOCK))):
        raise JobBusy("Impor sebelumnya masih berjalan. Tunggu hingga selesai.")
    inserted = skipped = invalid_dates = 0
    for payload in payloads:
        result = await ingest_cafe(db, payload, match_normalized_name=True)
        await db.flush()
        inserted += result.reviews_inserted
        skipped += result.reviews_skipped
        invalid_dates += result.reviews_invalid_date
    return {"cafes": len(payloads), "inserted": inserted, "skipped": skipped, "invalid_dates": invalid_dates}
