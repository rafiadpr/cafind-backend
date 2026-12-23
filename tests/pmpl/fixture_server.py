"""Serve the real application against a disposable PostgreSQL cluster and SBERT index."""
import asyncio
import csv
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sys
import subprocess
from uuid import UUID

from sqlalchemy.engine import make_url


def main():
    database = make_url(os.environ["DATABASE_URL"])
    if (database.drivername, database.host, database.database, database.username) != (
        "postgresql+asyncpg", "127.0.0.1", "cafind_pmpl", "cafind_pmpl"
    ):
        raise SystemExit("Expected the isolated Cafind PMPL database")

    directory = Path(os.environ["CAFIND_PMPL_WORKDIR"]).resolve()
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    raw = directory / "raw"
    raw.mkdir()
    labels = directory / "labels"
    subprocess.run([os.environ["ML_PYTHON"], str(Path(__file__).with_name("fixture_labels.py")), str(labels), str(raw / "reviews.csv")], check=True)
    os.environ["ML_EVALUATION_DATA_DIR"] = str(labels)
    from app import ml_paths

    ml_paths.ML_DATA_DIR = directory / "index"
    ml_paths._use_ml_checkout()
    from app.db.database import async_session, engine
    from app.db.models import Cafe, Review
    from app.main import app
    from app.api.admin import ml_demo
    from app.services import review_comparison
    from src.absa_pipeline import process_reviews_and_save_to_db
    from src.sbert_embedder import SemanticVibeEngine
    import uvicorn

    from app.services import ml_demo as demo_data
    from app.services.ml_jobs import MLJobs

    demo_data.RAW = raw
    scraper_script = Path(__file__).with_name("scraper_fixture.py")
    ml_demo.scraping = MLJobs(directory / "ml-scraping", scraper_script)
    ml_demo.preprocessing = MLJobs(directory / "ml-preprocessing", ml_demo.preprocessing.script)
    ml_demo.evaluation = MLJobs(directory / "ml-evaluation", ml_demo.evaluation.script)
    ml_demo.JOBS.update(scraping=ml_demo.scraping, preprocessing=ml_demo.preprocessing, evaluation=ml_demo.evaluation)
    review_comparison.DIRECTORY = directory / ".runtime/ml-comparisons"
    review_comparison.comparison_jobs = MLJobs(review_comparison.DIRECTORY, Path(__file__).with_name("comparison_fixture.py"))

    wifi = "Wifi cepat dan stabil untuk bekerja. Kopinya enak dan harganya murah."
    garden = "Wifi cepat dan stabil untuk bekerja. Taman luas, sejuk, banyak tanaman."
    published = datetime.now(timezone.utc) - timedelta(days=7)
    samples = [("Kafe PMPL Utara", wifi), ("Kafe PMPL Selatan", garden)]

    with (raw / "cafes.csv").open("w", encoding="utf-8", newline="") as stream:
        rows = csv.writer(stream)
        rows.writerow(["cafe_id", "name", "address", "categories", "rating", "review_count"])
        for number, (name, _) in enumerate(samples, 1):
            rows.writerow([UUID(int=number), name, "Malang", "Kafe", 4.5, 6])

    async def seed():
        async with async_session() as session:
            for index, (name, text) in enumerate(samples, 1):
                cafe_id = UUID(int=index)
                session.add(Cafe(id=cafe_id, name=name, address="Malang", latitude=-7.98,
                                 longitude=112.63 + index / 100, rating=4.5, review_count=6))
                session.add_all([
                    Review(cafe_id=cafe_id, author_name="Penguji PMPL", text=text, rating=5,
                           published_at=published - timedelta(days=offset if offset < 5 else 550))
                    for offset in range(6)
                ])
            await session.commit()
            stats = await process_reviews_and_save_to_db(session)
            assert stats["processed_reviews"] == 12 and stats["inserted_aspects"] >= 12, stats
        await engine.dispose()

    asyncio.run(seed())
    index = SemanticVibeEngine(ml_paths.ML_DATA_DIR / "cafe_embeddings.npy",
                               ml_paths.ML_DATA_DIR / "cafe_id_map.json")
    index.build_and_save_index([
        {"cafe_id": UUID(int=number), "name": name, "document_text": text, "sample_reviews": [text]}
        for number, (name, text) in enumerate(samples, 1)
    ])
    uvicorn.run(app, host="127.0.0.1",
                port=int(os.environ.get("CAFIND_PMPL_PORT", "18091")))


if __name__ == "__main__":
    main()

