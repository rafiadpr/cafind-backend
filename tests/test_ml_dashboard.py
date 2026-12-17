import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api.admin import ml_demo
from app.main import app


class MachineLearningDashboardTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.auth = ("admin", "ml-dashboard-key")
        auth = patch("app.middleware.admin_web_auth.get_settings",
                     return_value=SimpleNamespace(ADMIN_API_KEY=self.auth[1]))
        auth.start()
        self.addCleanup(auth.stop)
        self.addCleanup(self.client.close)

    def test_new_pages_and_jobs_require_admin_auth(self):
        for name in ("scraping", "preprocessing", "analysis", "evaluation", "methods", "jobs/evaluation"):
            path = "/admin/ml/" + name
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 401)
                self.assertEqual(self.client.get(path, auth=self.auth).status_code, 200)

    def test_review_uses_actual_clause_weights_and_escapes_input(self):
        response = self.client.post("/admin/ml/analysis/review", auth=self.auth, data={
            "mode": "analysis", "text": "WiFi tidak cepat, tetapi kopinya enak. <img src=x>",
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn("Negatif", response.text)
        self.assertIn("Positif", response.text)
        self.assertIn("(1.2 + 1.5) × 1.0 = 2.700", response.text)
        self.assertNotIn("<img src=x>", response.text)
        self.assertIn("&lt;img src=x&gt;", response.text)

    def test_scraper_job_uses_fixed_safe_flags_and_isolated_output(self):
        path = "/admin/ml/scraping/start"
        form = {"query": "--no-backend", "max_cafes": 1, "reviews_per_cafe": 1, "browser": "chrome"}
        with patch.object(ml_demo.scraping, "start", return_value={}) as start:
            self.assertEqual(self.client.post(path, auth=self.auth, data=form).status_code, 403)
            response = self.client.post(path, auth=self.auth, data=form,
                                        headers={"X-Cafind-Request": "dashboard"})
            self.assertEqual(response.status_code, 202)
            self.assertEqual(start.call_count, 1)
            args = start.call_args.kwargs["runner_args"]
            self.assertIn("--query=--no-backend", args)
            self.assertEqual(args[-4:], ["--browser", "chrome", "--no-backend", "--headless"])
            invalid = self.client.post(path, auth=self.auth, data=dict(form, browser="other"),
                                       headers={"X-Cafind-Request": "dashboard"})
            self.assertEqual(invalid.status_code, 422)
            self.assertEqual(start.call_count, 1)
            self.assertEqual(Path(args[args.index("--output-dir") + 1]).parent,
                             ml_demo.scraping.directory / "runs")
            self.assertEqual(start.call_args.args[2:4], ("", ""))

    def test_visible_scraper_keeps_csv_output_and_omits_headless_flag(self):
        path = "/admin/ml/scraping/start"
        form = {"query": "kafe Kayutangan Malang", "browser": "chrome", "browser_mode": "visible"}
        with patch.object(ml_demo.scraping, "start", return_value={}) as start:
            response = self.client.post(path, auth=self.auth, data=form,
                                        headers={"X-Cafind-Request": "dashboard"})
            self.assertEqual(response.status_code, 202)
            args = start.call_args.kwargs["runner_args"]
            self.assertEqual(args[-3:], ["--browser", "chrome", "--no-backend"])
            self.assertNotIn("--headless", args)

    def test_scraper_uses_the_ml_environment_unless_configured(self):
        with TemporaryDirectory() as directory:
            interpreter = Path(directory) / "python"
            interpreter.touch()
            for configured in (None, "custom-python"):
                with (
                    self.subTest(configured=configured),
                    patch.object(ml_demo, "SCRAPER_PYTHON", interpreter),
                    patch.object(ml_demo, "get_settings", return_value=SimpleNamespace(ML_PYTHON=configured)),
                    patch.object(ml_demo.scraping, "start", return_value={}) as start,
                ):
                    response = self.client.post(
                        "/admin/ml/scraping/start", auth=self.auth, data={"query": "kafe Malang"},
                        headers={"X-Cafind-Request": "dashboard"},
                    )
                    self.assertEqual(response.status_code, 202)
                    self.assertEqual(start.call_args.args[4], configured or str(interpreter))
