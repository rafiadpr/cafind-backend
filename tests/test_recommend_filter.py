import unittest

from pydantic import ValidationError

from app.api.v1.recommend import RecommendRequest
from app.services.recommend_filter import compile_criterion


class RecommendFilterTests(unittest.TestCase):
    def test_wifi_has_to_be_fast(self):
        wifi = compile_criterion("Wi-Fi cepat")
        self.assertEqual(wifi.excerpt("Wi-Fi di sini kenceng."), "Wi-Fi di sini kenceng")
        for text in (
            "Banyak colokan dan Wi-Fi tersedia",
            "Wi-Fi tidak begitu cepat",
            "Wi-Fi lambat dan pelayanannya cepat",
        ):
            with self.subTest(text=text):
                self.assertIsNone(wifi.excerpt(text))

    def test_price_has_to_be_affordable(self):
        price = compile_criterion("harga murah")
        self.assertEqual(price.excerpt("Harganya sangat terjangkau."), "Harganya sangat terjangkau")
        self.assertIsNone(price.excerpt("Harga mahal, tapi pelayanannya bagus"))
        self.assertIsNone(price.excerpt("Harganya kurang ramah di kantong"))

    def test_supported_review_windows(self):
        self.assertEqual(RecommendRequest(aspects=["wifi cepat"]).review_max_age_years, 2)
        self.assertEqual(RecommendRequest(aspects=["wifi cepat"], review_max_age_years=1).review_max_age_years, 1)
        with self.assertRaises(ValidationError):
            RecommendRequest(aspects=["wifi cepat"], review_max_age_years=3)

    def test_explicit_negated_slow_wifi_does_not_prove_fast_wifi(self):
        self.assertIsNone(compile_criterion("wifi cepat").excerpt("Wifinya tidak lambat"))
        self.assertEqual(
            compile_criterion("Wi-Fi tidak lambat").excerpt("Wifinya tidak lambat"),
            "Wifinya tidak lambat",
        )
        self.assertIsNone(compile_criterion("meja luas").excerpt("Meja sempit dan parkiran luas"))
