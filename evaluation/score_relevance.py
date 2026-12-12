import argparse
import json
from collections import defaultdict
from math import log2
from pathlib import Path
from statistics import mean

from openpyxl import load_workbook


def dcg(grades):
    return sum((2**grade - 1) / log2(position + 1) for position, grade in enumerate(grades[:5], 1))


def score(snapshot, rows, score_column):
    labels = defaultdict(dict)
    for row in rows:
        if row[11] and isinstance(row[score_column], int) and row[score_column] in (0, 1, 2):
            labels[row[0]][row[11]] = row[score_column]

    rankings = {
        name: version["benchmark_top_5"] for name, version in snapshot["versi"].items()
    }
    scored, excluded = {}, {}
    for qid in rankings["sebelum"]:
        judged = labels.get(qid, {})
        candidates = {r["id"] for version in rankings.values() for r in version[qid]}
        if not judged or (missing := candidates - judged.keys()):
            excluded[qid] = {
                "jumlah_label": len(judged),
                "kandidat_tanpa_label": sorted(candidates - judged.keys()),
            }
            continue
        ideal = dcg(sorted(judged.values(), reverse=True))
        scored[qid] = {}
        for version, ranking in rankings.items():
            grades = [judged[row["id"]] for row in ranking[qid]]
            scored[qid][version] = {
                "precision@5": grades.count(2) / 5,
                "ndcg@5": dcg(grades) / ideal if ideal else None,
            }
    averaged = {}
    for version in rankings:
        averaged[version] = {}
        for metric in ("precision@5", "ndcg@5"):
            values = [r[version][metric] for r in scored.values() if r[version][metric] is not None]
            averaged[version][metric] = {"skor": mean(values) if values else None, "jumlah_kueri": len(values)}
    return {
        "jumlah_label": sum(map(len, labels.values())),
        "rata_rata": averaged, "kueri_dinilai": scored, "kueri_dikeluarkan": excluded,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("workbook", type=Path)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    book = load_workbook(args.workbook, read_only=True, data_only=True)
    try:
        rows = list(book["Penilaian"].iter_rows(min_row=7, values_only=True))
    finally:
        book.close()
    snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"))
    results = {
        "jumlah_kueri": len({row[0] for row in rows}),
        "skor_akhir": score(snapshot, rows, 7),
        "skor_draf_penilai_1": score(snapshot, rows, 5),
    }
    args.output.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
