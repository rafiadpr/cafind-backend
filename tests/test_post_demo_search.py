import unittest
from datetime import datetime, timezone

from pydantic import ValidationError
from app.api.search_input import SearchInput
from app.api.v1.search import SearchRequest
from app.services.search_matching import analyze_search_query, find_review_match, review_cutoff, review_group_patterns

class SearchTests(unittest.TestCase):
    def test_trimmed_text(self):
        self.assertEqual(SearchInput(query='  cafe nyaman  ').query, 'cafe nyaman')

    def test_empty_and_long_text(self):
        for query in ['', '   ', 'x' * 501]:
            with self.assertRaises(ValidationError):
                SearchInput(query=query)

    def test_limits(self):
        for limit in [0, 51]:
            with self.assertRaises(ValidationError):
                SearchInput(query='cafe', limit=limit)

    def test_date_aliases_require_evidence(self):
        for query in ('cafe buat ngedate', 'cafe untuk ngedate', 'kafe buat nge-date', 'tempat untuk kencan'):
            with self.subTest(query=query):
                intent = analyze_search_query(query)
                self.assertTrue(intent.date)
                self.assertEqual(intent.text, 'kafe untuk kencan')
                self.assertEqual(self.match(query, 'Tempatnya cocok buat ngedate.')[0], 'review')
                self.assertEqual(self.match(query, 'Suasana tenang dan teduh.')[0], 'partial')
                self.assertIsNone(self.match(query, 'Bukan tempat yang romantis.'))
                self.assertIsNone(self.match(query, 'Lampunya redup, tapi kurang cocok buat ngedate.'))
                self.assertIsNone(self.match(query, 'Cafenya Sangat Nyaman Untuk Bersantai'))
                self.assertIsNone(self.match(query, 'Makanannya enak.'))

    def test_combined_search_uses_affirmative_review_evidence(self):
        self.assertEqual(self.match('wifi cepat', 'Wi-Fi di sini kenceng.')[0], 'review')
        self.assertIsNone(self.match('wifi cepat', 'WiFi tidak begitu cepat.'))
        self.assertIsNone(self.match('wifi cepat', 'WiFi lambat, tetapi pelayanannya cepat.'))
        self.assertIsNone(self.match('wifi cepat', 'Cocok buat nugas.'))
        self.assertIsNone(self.match('kopi enak', 'Nasinya enak.'))
        self.assertEqual(self.match('tempat nugas tenang', 'Nyaman buat belajar dan hening.')[0], 'review')
        self.assertEqual(self.match('meja luas', 'Mejanya luas dan muat laptop serta buku.')[0], 'review')
        self.assertIsNone(self.match('meja luas', 'Mejanya sempit, tetapi parkirnya luas.'))

    def test_review_age_windows_include_the_cutoff_date(self):
        leap_day = datetime(2028, 2, 29, 12, tzinfo=timezone.utc)
        self.assertEqual(review_cutoff(leap_day, 1), datetime(2027, 2, 28, tzinfo=timezone.utc))
        self.assertEqual(review_cutoff(leap_day, 2), datetime(2026, 2, 28, tzinfo=timezone.utc))
        self.assertEqual(SearchRequest(query='wifi cepat').review_max_age_years, 2)
        self.assertEqual(SearchRequest(query='wifi cepat', review_max_age_years=1).review_max_age_years, 1)
        with self.assertRaises(ValidationError):
            SearchRequest(query='wifi cepat', review_max_age_years=3)

    def test_wifi_speed_requires_the_right_subject_and_polarity(self):
        self.assertIsNone(self.match('wifi cepat', 'WiFi lambat dan pelayanannya cepat.'))
        self.assertIsNone(self.match('wifi cepat', 'WiFi tidak lambat.'))
        self.assertIsNone(self.match('wifi tidak lambat', 'Parkiran luas dan toilet bersih.'))
        self.assertIsNone(self.match('wifi tidak lambat', 'WiFi lemot.'))
        self.assertIsNone(self.match('wifi tidak lambat', 'WiFi tidak terlalu cepat.'))
        self.assertEqual(self.match('wifi tidak lambat', 'WiFi ga lemot.')[0], 'review')
        self.assertEqual(self.match('Wi-Fi tidak lambat', 'WiFinya cukup cepat.')[0], 'review')
        self.assertEqual(self.match('Wi-Fi cepat dan harga murah', 'WiFi kenceng dan harganya terjangkau.')[0], 'review')
        self.assertIsNone(self.match('meja luas', 'Mejanya sempit dan parkirannya luas.'))
        self.assertIsNone(self.match('harga murah', 'Harganya mahal dan parkirnya murah.'))

    def test_cafe_name_accepts_punctuation_and_keeps_the_branch(self):
        intent = analyze_search_query('Nakoa Cafe Mayjend Panjaitan')
        self.assertTrue(intent.matches_name('Nakoa Cafe - Mayjend Panjaitan'))
        self.assertFalse(intent.matches_name('Nakoa Cafe - Cabang Lain'))
        self.assertFalse(analyze_search_query('cafe').matches_name('Cafe Nakoa'))

    def test_excerpt_keeps_the_match_near_the_start(self):
        review = 'Tempat ini mudah ditemukan karena lokasinya di tepi jalan besar, cocok juga buat ngedate.'
        kind, excerpt = self.match('cafe untuk ngedate', review)
        self.assertEqual(kind, 'review')
        self.assertLess(excerpt.index('ngedate'), 45)

    @staticmethod
    def match(query, review):
        intent = analyze_search_query(query)
        return find_review_match(intent, review_group_patterns(intent), review)
