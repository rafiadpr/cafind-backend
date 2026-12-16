import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock, patch
from uuid import UUID

from sqlalchemy.dialects import postgresql

from app.db.models import AspectEnum, Cafe
from app.services import cafe_service


class EvidenceServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_search_uses_freshest_review_within_match_type(self):
        older, newer, partial = make_cafes("Lama", "Baru", "Sebagian")
        stream = Mock(close=AsyncMock())
        stream.__aiter__ = Mock(return_value=iterate([
            (partial.id, "Suasana tenang", stamp(10)),
            (newer.id, "Cocok buat ngedate", stamp(9)),
            (older.id, "Tempat romantis", stamp(8)),
        ]))
        db = Mock(stream=AsyncMock(return_value=stream))
        db.execute = AsyncMock(return_value=Mock(scalars=Mock(return_value=Mock(
            all=Mock(return_value=[older, newer, partial]),
        ))))
        with patch.object(cafe_service, "_get_batch_absa_summaries", AsyncMock(return_value={})):
            result = await cafe_service.semantic_search(db, "Cafe untuk ngedate")
        self.assertEqual([row.id for row in result.results], [newer.id, older.id, partial.id])
        self.assertEqual([row.match_type for row in result.results], ["review", "review", "partial"])
        self.assertEqual(result.results[0].review_excerpt, "Cocok buat ngedate")
        self.assertEqual(result.results[0].review_published_at, stamp(9))
        self.assert_date_filter(db, 2)

    async def test_filter_counts_separate_evidence_and_ignores_unrelated_positive_facilities(self):
        both, one, neither = make_cafes("Lengkap", "Harga saja", "Parkir saja")
        stream = Mock(close=AsyncMock())
        stream.__aiter__ = Mock(return_value=iterate([
            (one.id, "Harganya murah", stamp(10), [AspectEnum.price]),
            (both.id, "Harganya terjangkau", stamp(9), []),
            (both.id, "WiFi kenceng", stamp(8), []),
            (both.id, "Harganya murah", stamp(7), [AspectEnum.price]),
            (neither.id, "Parkiran luas dan toilet bersih", stamp(6), [AspectEnum.facility]),
        ]))
        db = Mock(stream=AsyncMock(return_value=stream))
        db.execute = AsyncMock(return_value=Mock(scalars=Mock(return_value=Mock(
            all=Mock(return_value=[one, both, neither]),
        ))))
        with patch.object(cafe_service, "_get_batch_absa_summaries", AsyncMock(return_value={})):
            result = await cafe_service.recommend_cafes(
                db, ["Wi-Fi cepat", "harga murah"], review_max_age_years=1,
            )
        self.assertEqual([row.id for row in result.recommendations], [both.id, one.id])
        self.assertEqual([row.matches_all for row in result.recommendations], [True, False])
        self.assertEqual(
            [row.excerpt for row in result.recommendations[0].review_evidence],
            ["WiFi kenceng", "Harganya terjangkau"],
        )
        self.assert_date_filter(db, 1)

    def assert_date_filter(self, db, years):
        query = db.stream.await_args.args[0].compile(dialect=postgresql.dialect())
        self.assertIn("reviews.published_at BETWEEN", str(query))
        self.assertIn("EXTRACT(epoch FROM reviews.published_at - reviews.created_at)", str(query))
        self.assertIn("ORDER BY reviews.published_at DESC", str(query))
        self.assertEqual(query.params["abs_1"], 1)
        now = query.params["published_at_2"]
        self.assertEqual(query.params["published_at_1"], cafe_service.review_cutoff(now, years))


async def iterate(rows):
    for row in rows:
        yield row


def stamp(hour):
    return datetime(2026, 10, 2, hour, tzinfo=timezone.utc)


def make_cafes(*names):
    return [
        Cafe(
            id=UUID(int=index), name=name, address="Malang", latitude=-7.95,
            longitude=112.62, rating=4.0, review_count=1, categories=[],
        )
        for index, name in enumerate(names, 1)
    ]
