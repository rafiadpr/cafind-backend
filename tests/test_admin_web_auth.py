from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app


class AdminWebAuthTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.auth = ("admin", "browser-test-key")
        settings = patch(
            "app.middleware.admin_web_auth.get_settings",
            return_value=SimpleNamespace(ADMIN_API_KEY=self.auth[1]),
        )
        settings.start()
        self.addCleanup(settings.stop)
        self.addCleanup(self.client.close)

    def test_dashboard_and_ml_routes_require_basic_auth(self):
        for path in ("/admin", "/admin/cafes", "/admin/ml/status", "/admin/ml/compare/status"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 401)
                self.assertIn("Basic", response.headers["WWW-Authenticate"])
        self.assertEqual(self.client.get("/health").status_code, 200)

    @patch("app.api.admin.ml.artifact_info", return_value={})
    @patch("app.api.admin.ml.jobs.snapshot", return_value={})
    def test_browser_can_log_in_with_the_admin_key(self, _snapshot, _artifact_info):
        self.assertEqual(self.client.get("/admin/ml/status", auth=self.auth).status_code, 200)
        response = self.client.get("/admin/ml/status", auth=("admin", "wrong-key"))
        self.assertEqual(response.status_code, 401)

    @patch("app.api.admin.ml.jobs.start", return_value={})
    def test_browser_write_requires_same_origin(self, start_job):
        response = self.client.post(
            "/admin/cafes/create",
            auth=self.auth,
            headers={"Origin": "https://other.example"},
        )
        self.assertEqual(response.status_code, 403)

        for origin, expected_status in (("https://other.example", 403), ("http://testserver", 202)):
            with self.subTest(origin=origin):
                response = self.client.post(
                    "/admin/ml/start",
                    auth=self.auth,
                    headers={"Origin": origin, "X-Cafind-Request": "dashboard"},
                    data={"query": "wifi cepat"},
                )
                self.assertEqual(response.status_code, expected_status)
        start_job.assert_called_once()
