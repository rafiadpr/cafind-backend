"""Read-only views of Cafind data and saved ML experiments."""
import base64
import csv
import json
import logging
import re
from datetime import datetime
from functools import lru_cache
from xml.etree import ElementTree

from app.ml_paths import ML_DIR, create_semantic_engine

RAW = ML_DIR / "data/raw"
NOTEBOOK = ML_DIR / "notebooks/Cafind_ABSA_SBERT_dan_Komparasi_Colab.ipynb"
EXECUTED_NOTEBOOK = NOTEBOOK.with_name("Cafind_ABSA_SBERT_dan_Komparasi.ipynb")
SAVED_EVALUATION = ML_DIR / "evaluation/results.json"
logger = logging.getLogger(__name__)


def raw_rows(directory, kind):
    path = directory / f"{kind}.csv"
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def read_report(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.warning("Cannot read ML report %s", path.name)
        return None


@lru_cache(maxsize=2)
def raw_review_stats(path, modified):
    rows = raw_rows(path.parent, "reviews")
    before = [row.get("text") or "" for row in rows]
    ratings = {str(rating): 0 for rating in range(1, 6)}
    for row in rows:
        try:
            rating = float(row.get("rating") or "")
        except ValueError:
            continue
        if rating in range(1, 6):
            ratings[str(int(rating))] += 1
    return {
        "total": len(rows), "cafes": len({row["cafe_id"] for row in rows if row.get("cafe_id")}),
        "with_text": sum(bool(text.strip()) for text in before),
        "ratings": ratings, "unrated": len(rows) - sum(ratings.values()),
        "average_before": sum(len(text.split()) for text in before) / max(1, len(before)),
    }


def preprocessing_result(directory):
    files = {}
    reviews = []
    for name in ("cafes_clean.csv", "reviews_clean.csv", "absa_train.csv"):
        with (directory / name).open(encoding="utf-8-sig", newline="") as stream:
            rows = csv.DictReader(stream)
            if not rows.fieldnames:
                raise ValueError(f"Missing CSV header in {name}")
            count = 0
            for count, row in enumerate(rows, start=1):
                if name == "reviews_clean.csv" and len(reviews) < 5:
                    reviews.append([row["text"], row["text_clean"], row["word_count"]])
            files[name] = count
    return {"files": files, "reviews": reviews}


def date_label(value):
    try:
        day = datetime.fromisoformat(value)
        if day.tzinfo is not None:
            from app.services.review_comparison import completed_time_wib
            return completed_time_wib(value)
        return day.strftime("%d/%m/%Y")
    except (TypeError, ValueError):
        return value or "Tidak tersedia"


def stored_comparison():
    from app.services.review_comparison import history, read_report

    reports = history()
    return read_report(reports[0]["run_id"]) if reports else None


def notebook_output():
    try:
        executed_mtime = EXECUTED_NOTEBOOK.stat().st_mtime_ns if EXECUTED_NOTEBOOK.is_file() else None
        return saved_notebook(NOTEBOOK.stat().st_mtime_ns, executed_mtime)
    except (OSError, ValueError, KeyError, IndexError, StopIteration, ElementTree.ParseError):
        logger.warning("Cannot read Cafind notebook outputs", exc_info=True)
        return {}


@lru_cache(maxsize=2)
def saved_notebook(modified, executed_mtime):
    cells = json.loads(NOTEBOOK.read_text(encoding="utf-8"))["cells"]
    archived_outputs = {}
    if executed_mtime is not None:
        executed_cells = json.loads(EXECUTED_NOTEBOOK.read_text(encoding="utf-8"))["cells"]
        archived_outputs = {"".join(cell["source"]): cell["outputs"] for cell in executed_cells
                            if cell.get("outputs")}
    sections = {
        "recommendation": "ranking = cafes", "variants": 'varian = ["ABSA"',
        "retrieval": "workbook = load_workbook",
        "classification": "hasil_sentimen = run_sentiment_comparison()",
        "matrices": 'keys = ["naive_bayes"',
    }
    overview = {"sources": set()}
    for name, prefix in sections.items():
        cell = next((cell for cell in cells if "".join(cell["source"]).startswith(prefix)), {})
        tables, images = [], []
        outputs = cell.get("outputs") or []
        if outputs:
            overview["sources"].add(NOTEBOOK.name)
        else:
            outputs = archived_outputs.get("".join(cell.get("source", [])), [])
            if outputs:
                overview["sources"].add(EXECUTED_NOTEBOOK.name)
        for output in outputs:
            data = output.get("data", {})
            html = "".join(data.get("text/html", []))
            match = re.search(r"<table\b.*?</table>", html, flags=re.S)
            if match:
                root = ElementTree.fromstring(match.group())
                tables.append(notebook_table(root))
            encoded = "".join(data.get("image/png", []))
            if encoded and base64.b64decode(encoded, validate=True).startswith(b"\x89PNG\r\n\x1a\n"):
                images.append(encoded)
        overview[name] = {"tables": tables, "images": images}
    config = "\n".join("".join(cell["source"]) for cell in cells if cell["cell_type"] == "code")
    query = re.search(r'^KUERI = "([^"]+)"', config, re.M)
    overview["query"] = query.group(1) if query else None
    return overview if any(overview["sources"]) else {}


def notebook_table(root):
    columns = []
    for row in root.findall("./thead/tr"):
        labels = [label for cell in row for label in
                  [" ".join("".join(cell.itertext()).split())] * int(cell.get("colspan", 1))]
        columns.append(labels)
    headers = [next((label for label in column if label), "Peringkat")
               for column in zip(*columns, strict=True)]
    values, spanning = [], {}
    for row in root.findall("./tbody/tr"):
        cells = iter(row)
        rendered = []
        for column in range(len(headers)):
            if column in spanning:
                label, remaining = spanning.pop(column)
            else:
                cell = next(cells)
                label = " ".join("".join(cell.itertext()).split())
                remaining = int(cell.get("rowspan", 1))
            rendered.append(label)
            if remaining > 1:
                spanning[column] = (label, remaining - 1)
        values.append(rendered)
    return [headers, *values]


def sbert_demo(query):
    import numpy as np

    engine = create_semantic_engine()
    vector, scores = engine.score_query(query)
    if not len(scores) or len(scores) != len(engine.cafe_records):
        raise ValueError("Indeks SBERT dan daftar kafe tidak cocok.")
    ordering = sorted(range(len(scores)), key=lambda index: (-scores[index], index))
    ranked = []
    for index in ordering[:10]:
        record = engine.cafe_records[index]
        ranked.append({"cafe_id": record["cafe_id"], "name": record["name"], "score": float(scores[index]),
                       "quote": (record.get("sample_reviews") or [""])[0]})
    review_dates = {}
    for row in raw_rows(RAW, "reviews"):
        key = (row.get("cafe_id"), (row.get("text") or "").strip())
        published = row.get("published_at")
        if published:
            review_dates.setdefault(key, set()).add(published)
    for item in ranked:
        dates = review_dates.get((item["cafe_id"], item["quote"].strip()), set())
        item["published_at"] = next(iter(dates)) if len(dates) == 1 else None
    index = ordering[0]
    record = engine.cafe_records[index]
    demo_document = engine.construct_cafe_document(
        record, [{"text": text} for text in record.get("sample_reviews", [])],
        record.get("absa_profile"),
    )
    closest_vector = engine.embeddings[index]
    return {
        "model": engine.model_name, "ranked": ranked, "document": demo_document,
        "dimension": len(vector), "vector": vector.tolist(), "norm": float(np.linalg.norm(vector)),
        "cafe_vector": closest_vector[:6].tolist(), "cafe_norm": float(np.linalg.norm(closest_vector)),
        "dot": float(scores[index]), "index_size": len(ordering),
    }
