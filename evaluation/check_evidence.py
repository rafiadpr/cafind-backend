import argparse
import asyncio
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType

from sqlalchemy import text

from app.db.database import async_session, engine
from app.services import cafe_service


BASELINE = "2978a2634bfcc8b4695728e4a8d2650c1637a2d0"
SCENARIOS = {
    "ngedate": "Cafe untuk ngedate",
    "nugas": "Tempat nugas tenang",
    "wifi": "Wifi cepat",
    "wifi_negasi": "Wifi tidak lambat",
    "meja": "Meja luas",
    "harga": "Harga murah",
    "gabungan": "Wi-Fi cepat dan harga murah",
    "tanpa_bukti": "Kolam renang air panas berstandar Olimpiade",
}


def before_modules():
    package = "app.services."
    previous = {}
    originals = {}
    names = ("search_matching", "recommend_filter", "cafe_service")
    for name in names:
        full_name = package + name
        originals[full_name] = sys.modules[full_name]
    try:
        for name in names:
            full_name = package + name
            path = f"app/services/{name}.py"
            source = subprocess.check_output(["git", "show", f"{BASELINE}:{path}"])
            module = ModuleType(full_name)
            module.__file__ = str(Path(path).resolve())
            module.__package__ = "app.services"
            sys.modules[full_name] = module
            exec(compile(source, path, "exec"), module.__dict__)
            previous[name] = module
    finally:
        sys.modules.update(originals)
    return previous["cafe_service"]


def search_rows(result):
    return [
        {"id": str(cafe.id), "nama": cafe.name, "tipe": cafe.match_type,
         "kutipan": cafe.review_excerpt, "tanggal": cafe.review_published_at}
        for cafe in result.results
    ]


async def compare(queries):
    if engine.url.host not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError("Jalankan pemeriksaan hanya pada PostgreSQL lokal.")
    engine.echo = False
    as_of = datetime.now(timezone.utc)

    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return as_of.astimezone(tz) if tz else as_of.replace(tzinfo=None)

    before = before_modules()
    result = {"tanggal_uji": as_of, "baseline": BASELINE, "versi": {}}
    try:
        async with async_session() as db:
            await db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
            result["tanggal"] = dict((await db.execute(text("""
                SELECT count(*) AS total,
                       count(*) FILTER (
                           WHERE abs(extract(epoch FROM published_at - created_at)) < 1
                       ) AS tanggal_impor
                FROM reviews
            """))).one()._mapping)
            for name, service in (("sebelum", before), ("sesudah", cafe_service)):
                original_clock = service.datetime
                service.datetime = FixedClock
                try:
                    result["versi"][name] = await number_and_excerpts(db, service, queries)
                finally:
                    service.datetime = original_clock
    finally:
        await engine.dispose()
    return result


async def number_and_excerpts(db, service, queries):
    windows = {}
    for years in (1, 2):
        searches, filters = {}, {}
        for key, query in SCENARIOS.items():
            response = await service.semantic_search(db, query, limit=50, review_max_age_years=years)
            rows = search_rows(response)
            searches[key] = {"kueri": query, "jumlah_hasil": response.count, "hasil": rows[:5]}
            if key == "ngedate":
                searches[key]["kasus"] = [
                    {**row, "peringkat": i}
                    for i, row in enumerate(rows, 1) if row["nama"] in {"Cafe 55", "Kogu Café"}
                ]
            if key == "tanpa_bukti":
                searches[key]["jumlah_saran_populer"] = len(response.popular)
            aspects = ["Wi-Fi cepat", "Harga murah"] if key == "gabungan" else [query]
            filtered = await service.recommend_cafes(db, aspects, review_max_age_years=years)
            filters[key] = {
                "kriteria": aspects, "jumlah_hasil": filtered.count,
                "cocok_semua": sum(cafe.matches_all for cafe in filtered.recommendations),
                "cocok_sebagian": sum(not cafe.matches_all for cafe in filtered.recommendations),
                "hasil": [{
                    "id": str(cafe.id), "nama": cafe.name, "cocok_semua": cafe.matches_all,
                    "bukti": [evidence.model_dump(mode="json") for evidence in cafe.review_evidence],
                } for cafe in filtered.recommendations[:5]],
            }
        windows[str(years)] = {"search": searches, "filter": filters}
    benchmark = {}
    for qid, query in queries.items():
        response = await service.semantic_search(db, query, limit=5)
        benchmark[qid] = search_rows(response)
    return {"jendela": windows, "benchmark_top_5": benchmark}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("queries", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    queries = json.loads(args.queries.read_text(encoding="utf-8-sig"))
    result = asyncio.run(compare(queries))
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
