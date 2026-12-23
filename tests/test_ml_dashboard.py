import csv
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fastapi.testclient import TestClient

from app.api.admin import ml_demo
from app.db.database import get_db
from app.db.models import Cafe
from app.main import app
from app.services.ml_jobs import MLJobs, write_state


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
        for name in ("scraping", "preprocessing", "analysis", "evaluation", "methods",
                     "jobs/evaluation", "jobs/preprocessing"):
            path = "/admin/ml/" + name
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 401)
                self.assertEqual(self.client.get(path, auth=self.auth).status_code, 200)

    def test_preprocessing_runs_script_and_displays_generated_csv_data(self):
        start_url = "/admin/ml/preprocessing/start"
        import_url = "/admin/ml/preprocessing/import"
        header = {"X-Cafind-Request": "dashboard"}
        with TemporaryDirectory() as directory:
            scraper = MLJobs(Path(directory) / "scraper", ml_demo.scraping.script)
            job = MLJobs(Path(directory) / "jobs", ml_demo.preprocessing.script)
            with (patch.object(ml_demo.data, "RAW", Path(directory) / "archive"),
                  patch.object(ml_demo, "scraping", scraper),
                  patch.object(ml_demo, "preprocessing", job),
                  patch.dict(ml_demo.JOBS, preprocessing=job),
                  patch.object(ml_demo, "get_settings", return_value=SimpleNamespace(
                      ML_PYTHON=None, DATABASE_URL="postgresql+asyncpg://test@localhost/test",
                  ))):
                self.assertEqual(self.client.post(start_url, auth=self.auth, headers=header).status_code, 409)
                scrape_id = "1" * 32
                raw = scraper.directory / "runs" / scrape_id
                raw.mkdir(parents=True)
                write_state(scraper.completed_file, {
                    "status": "completed", "query": "Kafe Terkini", "metadata": {"run_id": scrape_id},
                })
                write_state(scraper.state_file, {"status": "failed", "metadata": {"run_id": "2" * 32}})
                (raw / "cafes.csv").write_text(
                    "cafe_id,name,address,categories,review_count,latitude,longitude\n"
                    "1,Kafe Uji,Malang,['Kafe'],2,-7.9,112.6\n"
                    "2,Kafe Uji,Malang,Kafe,1,-7.9,112.6\n", encoding="utf-8",
                )
                original = "WiFi nggak lambat bgt.\nKopinya enak!"
                reviews = ('review_id,cafe_id,text,rating,author_name,published_at\n'
                           f'1,1,"{original}",5,Pengunjung,2026-12-01\n'
                           '2,1,Kopi enak,5,Pengunjung,2026-12-02\n'
                           '3,2,Tempat ini cocok untuk kerja,5,Pengunjung,2026-12-03\n')
                (raw / "reviews.csv").write_text(reviews, encoding="utf-8", newline="")
                self.assertEqual(self.client.post(start_url, headers=header).status_code, 401)
                self.assertEqual(self.client.post(start_url, auth=self.auth).status_code, 403)
                response = self.client.post(start_url, auth=self.auth, headers=header)
                self.assertEqual(response.status_code, 202, response.text)
                metadata = response.json()["job"]["metadata"]
                self.assertEqual(metadata["source"]["run_id"], scrape_id)
                run_id = metadata["run_id"]
                deadline = monotonic() + 20
                while True:
                    status = self.client.get("/admin/ml/jobs/preprocessing", auth=self.auth).json()["job"]
                    if not status["busy"] or monotonic() >= deadline:
                        break
                    sleep(0.1)
                self.assertEqual(status["status"], "completed", status)
                self.assertIn("Preprocessing complete!", status["log"])
                output = job.directory / "runs" / run_id
                for name in ("cafes_clean.csv", "reviews_clean.csv", "absa_train.csv"):
                    with self.subTest(name=name), (output / name).open(encoding="utf-8", newline="") as stream:
                        self.assertEqual(len(list(csv.DictReader(stream))), 1)
                result = self.client.get("/admin/ml/preprocessing", auth=self.auth)
                self.assertIn("Hasil preprocessing terakhir", result.text)
                self.assertIn("Kafe Terkini", result.text)
                self.assertIn(f"/admin/ml/preprocessing?run={status['id']}#latest-preprocessing", result.text)
                self.assertIn("<td>reviews_clean.csv</td><td>1</td>", result.text)
                self.assertIn("<td>wifi tidak lambat banget. kopinya enak!</td><td>6</td>", result.text)
                self.assertEqual((raw / "reviews.csv").read_text(encoding="utf-8"), reviews)

                cafe = Cafe(name="Kafe Uji")
                db = Mock(scalar=AsyncMock(return_value=True), flush=AsyncMock(), commit=AsyncMock())
                db.execute = AsyncMock(side_effect=[
                    Mock(scalar_one_or_none=Mock(return_value=cafe)), Mock(all=Mock(return_value=[])),
                ])

                def refresh(target, database_url):
                    db.commit.assert_awaited_once()
                    self.assertEqual(target, Path(directory) / "archive")
                    self.assertEqual(database_url, "postgresql+asyncpg://test@localhost/test")
                    return {"cafes": 9, "reviews": 11, "backup": "before_export"}

                with (patch.dict(app.dependency_overrides, {get_db: lambda: db}),
                      patch.object(ml_demo, "refresh_raw_csv", side_effect=refresh) as export):
                    self.assertEqual(self.client.post(import_url, data={"run_id": run_id}).status_code, 401)
                    self.assertEqual(self.client.post(import_url, auth=self.auth,
                                                      data={"run_id": run_id}).status_code, 403)
                    self.assertEqual(self.client.post(import_url, auth=self.auth, headers=header,
                                                      data={"run_id": "0" * 32}).status_code, 409)
                    imported = self.client.post(import_url, auth=self.auth, headers=header, data={"run_id": run_id})
                self.assertEqual(imported.status_code, 200, imported.text)
                self.assertIn("1 ulasan baru disimpan", imported.text)
                self.assertIn("9 kafe dan 11 ulasan", imported.text)
                self.assertIn(".csv_backups", imported.text)
                export.assert_called_once()
                db.commit.assert_awaited_once()
                review = db.add.call_args.args[0]
                self.assertEqual(review.raw_text, original)
                self.assertEqual(review.text, "wifi tidak lambat banget. kopinya enak!")
                self.assertEqual(cafe.categories, ["kafe"])

    def test_export_failure_reports_that_database_import_committed(self):
        run_id = "1" * 32
        db = Mock(commit=AsyncMock())
        with (patch.object(ml_demo.preprocessing, "snapshot", return_value={
                  "status": "completed", "metadata": {"run_id": run_id},
              }), patch.object(ml_demo, "read_payloads", return_value=[]),
              patch.object(ml_demo, "import_payloads", return_value={
                  "cafes": 1, "inserted": 1, "skipped": 0, "invalid_dates": 0,
              }), patch.object(ml_demo, "refresh_raw_csv", side_effect=PermissionError),
              patch.dict(app.dependency_overrides, {get_db: lambda: db})):
            response = self.client.post("/admin/ml/preprocessing/import", auth=self.auth,
                                        headers={"X-Cafind-Request": "dashboard"}, data={"run_id": run_id})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("Impor ke database selesai", response.text)
        self.assertIn("CSV di <code>data/raw</code> gagal", response.text)
        db.commit.assert_awaited_once()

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
                    patch.object(ml_demo, "ML_VENV_PYTHON", interpreter),
                    patch.object(ml_demo, "get_settings", return_value=SimpleNamespace(ML_PYTHON=configured)),
                    patch.object(ml_demo.scraping, "start", return_value={}) as start,
                ):
                    response = self.client.post(
                        "/admin/ml/scraping/start", auth=self.auth, data={"query": "kafe Malang"},
                        headers={"X-Cafind-Request": "dashboard"},
                    )
                    self.assertEqual(response.status_code, 202)
                    self.assertEqual(start.call_args.args[4], configured or str(interpreter))
