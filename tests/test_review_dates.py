from datetime import datetime, timezone
import unittest
from unittest.mock import AsyncMock, Mock

from app.db.models import Cafe
from app.schemas.ingest import IngestCafePayload
from app.services.ingest_service import ingest_cafe
from app.services.review_dates import parse_review_date


class ReviewDateTests(unittest.TestCase):
    def test_absolute_dates_preserve_offset_and_optional_fractional_seconds(self):
        self.assertEqual(
            parse_review_date("2021-10-18T08:15:47.123456+07:00", None),
            datetime(2021, 10, 18, 1, 15, 47, 123456, tzinfo=timezone.utc),
        )
        self.assertEqual(
            parse_review_date("2021-10-18", None),
            datetime(2021, 10, 18, tzinfo=timezone.utc),
        )

    def test_relative_labels_use_the_scrape_date(self):
        anchor = "2026-10-18T13:15:46+00:00"
        for label, expected in (
            ("5 tahun lalu", "2021-10-18"),
            ("sebulan lalu", "2026-09-18"),
            ("seminggu lalu", "2026-10-11"),
            ("a week ago", "2026-10-11"),
            ("baru saja", "2026-10-18"),
        ):
            with self.subTest(label=label):
                self.assertEqual(parse_review_date(label, anchor).date().isoformat(), expected)
        self.assertEqual(
            parse_review_date("sebulan lalu", "2024-03-31T22:00:00Z"),
            datetime(2024, 2, 29, 22, tzinfo=timezone.utc),
        )

    def test_unknown_or_edit_dates_never_fall_back_to_now(self):
        for label, anchor in (
            ("5 tahun lalu", None),
            ("5 tahun lalu", "unknown"),
            ("diedit 2 bulan lalu", "2026-10-18"),
            ("Edited a month ago", "2026-10-18"),
            ("", "2026-10-18"),
            ("0001-01-01T00:00:00+07:00", None),
        ):
            with self.subTest(label=label, anchor=anchor):
                with self.assertRaises(ValueError):
                    parse_review_date(label, anchor)


class ReviewDateIngestTests(unittest.IsolatedAsyncioTestCase):
    async def test_ingest_keeps_valid_reviews_and_reports_missing_publication_dates(self):
        cafe = Cafe(name="Cafe 55")
        db = Mock()
        db.execute = AsyncMock(side_effect=[
            Mock(scalar_one_or_none=Mock(return_value=cafe)),
            Mock(all=Mock(return_value=[])),
        ])
        review = {
            "review_id": "source-id", "author_name": "Pengunjung", "rating": 5,
            "text": "Nyaman untuk bersantai", "scraped_at": "2026-10-18T13:15:46Z",
        }
        payload = IngestCafePayload(
            cafe_id="source-cafe", name="Cafe 55", address="Malang",
            latitude=-7.95, longitude=112.62, rating=5, review_count=2,
            reviews=[
                {**review, "published_at": "5 tahun lalu"},
                {**review, "published_at": "diedit 2 bulan lalu"},
            ],
        )

        result = await ingest_cafe(db, payload)

        self.assertEqual(result.reviews_inserted, 1)
        self.assertEqual(result.reviews_invalid_date, 1)
        db.add.assert_called_once()
        self.assertEqual(
            db.add.call_args.args[0].published_at,
            datetime(2021, 10, 18, 13, 15, 46, tzinfo=timezone.utc),
        )
