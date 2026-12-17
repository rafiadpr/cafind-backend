"""Minimal labeled corpus that satisfies the dashboard evaluation input format."""
import csv

from openpyxl import Workbook


def write_fixture_labels(directory, reviews_path):
    directory.mkdir()
    cases = [
        ("Wifi cepat dan stabil untuk bekerja.", ["Tidak ada", "Positif", "Tidak ada", "Tidak ada"]),
        ("Kopinya enak tetapi harganya mahal.", ["Tidak ada", "Tidak ada", "Negatif", "Positif"]),
        ("Wifi lambat dan taman sejuk.", ["Positif", "Negatif", "Tidak ada", "Tidak ada"]),
    ]
    aspects = ("ambience", "facility", "price", "food_beverage")
    with (directory / "dataset-validasi-absa-f3-cafind.csv").open("w", encoding="utf-8", newline="") as stream:
        rows = csv.writer(stream)
        rows.writerow(["id_validasi", "teks", *aspects])
        for number in range(24):
            text, labels = cases[number % len(cases)]
            rows.writerow([f"PMPL-V-{number}", text, *labels])

    book = Workbook()
    sheet = book.active
    sheet.title = "Pasangan evaluasi"
    for _ in range(5):
        sheet.append(["Fixture PMPL"])
    with reviews_path.open("w", encoding="utf-8", newline="") as stream:
        rows = csv.writer(stream)
        rows.writerow(["review_id", "cafe_id", "rating", "text", "published_at"])
        for number in range(39):
            code = f"PMPL-U-{number}"
            text, labels = cases[number % len(cases)]
            rows.writerow([code, "00000000-0000-0000-0000-000000000001", 5, text, ""])
            for aspect, label in zip(aspects, labels, strict=True):
                sheet.append([code, code, aspect, label])
    book.save(directory / "hasil-evaluasi-absa-f4-cafind.xlsx")



if __name__ == "__main__":
    from pathlib import Path
    import sys

    write_fixture_labels(*(Path(argument) for argument in sys.argv[1:]))
