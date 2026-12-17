import os
from pathlib import Path
from uuid import uuid4

import httpx
from playwright.sync_api import expect, sync_playwright
import pytest


@pytest.fixture
def browser_page(request):
    url = os.environ.get("CAFIND_PMPL_BASE_URL")
    if not url:
        pytest.skip("Start the isolated PMPL fixture server")
    assert httpx.get(f"{url}/health").json()["env"] == "pmpl"
    evidence = Path(os.environ.get("CAFIND_PMPL_EVIDENCE", ".runtime/pmpl-evidence"))
    evidence.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        visible = os.environ.get("CAFIND_PMPL_HEADED") == "1"
        with playwright.chromium.launch(headless=not visible, slow_mo=650 if visible else 0) as browser:
            page = browser.new_page(
                base_url=url, http_credentials={"username": "admin", "password": "pmpl-test-key"},
                viewport={"width": 1440, "height": 1000},
            )
            page.set_default_timeout(120_000)
            yield page
            page.screenshot(path=evidence / f"{request.node.name}.png", full_page=True, timeout=15_000)


def test_admin_login(browser_page):
    with browser_page.context.browser.new_context() as visitor:
        response = visitor.new_page().goto(f'{os.environ["CAFIND_PMPL_BASE_URL"]}/admin')
        assert response.status == 401
        assert response.headers["www-authenticate"].startswith("Basic")
    assert browser_page.goto("/admin").status == 200
    expect(browser_page.get_by_role("link", name="Data kafe")).to_be_visible()


def test_scraping_data_dashboard_reads_csv(browser_page):
    browser_page.goto("/admin/ml/scraping")
    expect(browser_page.get_by_role("heading", name="Scraping data", exact=True)).to_be_visible()
    browser_page.locator('select[name="kind"]').select_option("cafes")
    browser_page.locator('input[name="q"]').fill("zxq-pmpl-no-such-cafe")
    browser_page.get_by_role("button", name="Tampilkan data").click()
    expect(browser_page.get_by_text("Tidak ada baris yang cocok.", exact=False)).to_be_visible()
    browser_page.locator('input[name="q"]').clear()
    browser_page.get_by_role("button", name="Tampilkan data").click()
    expect(browser_page.locator("table tbody tr").first).to_be_visible()
    assert browser_page.locator("table tbody tr td").count() > 3


def test_preprocessing(browser_page):
    browser_page.goto("/admin/ml/preprocessing")
    browser_page.locator('textarea[name="text"]').fill("WiFi nggak lambat bgt. https://example.test")
    browser_page.get_by_role("button", name="Lihat tahapan").click()
    result = browser_page.locator("#review-result")
    expect(result.get_by_text("Normalisasi ragam informal", exact=True)).to_be_visible()
    expect(result.get_by_text("wifi tidak lambat banget.", exact=True).last).to_be_visible()


def test_absa_analysis(browser_page):
    browser_page.goto("/admin/ml/analysis")
    browser_page.locator('textarea[name="text"]').fill("Wifi tidak cepat, tetapi kopinya enak.")
    browser_page.get_by_role("button", name="Analisis ulasan").click()
    result = browser_page.locator("#review-result")
    expect(result.get_by_role("row").filter(has_text="Fasilitas").filter(has_text="Negatif").first).to_be_visible()
    expect(result.get_by_role("row").filter(has_text="Makanan dan minuman").filter(has_text="Positif").first).to_be_visible()


def test_sbert_analysis(browser_page):
    browser_page.goto("/admin/ml/analysis")
    browser_page.locator('select[name="mode"]').select_option("sbert")
    browser_page.locator('input[name="query"]').fill("kopi enak dan harga murah")
    browser_page.get_by_role("button", name="Jalankan pencarian").click()
    result = browser_page.locator("#search-result")
    expect(result.get_by_role("heading", name="Peringkat kosinus indeks")).to_be_visible(timeout=45_000)
    result.get_by_text("Embedding kueri dan perhitungan kosinus", exact=True).click()
    expect(result.get_by_text("Cosine similarity", exact=False)).to_be_visible()
    expect(result.locator("tbody tr").first).to_contain_text("Kafe PMPL Utara")


def test_model_evaluation_runs_and_renders_metrics(browser_page):
    browser_page.goto("/admin/ml/evaluation")
    with browser_page.expect_response(lambda response: response.url.endswith("/evaluation/start")) as started:
        browser_page.get_by_role("button", name="Jalankan evaluasi ulang").click()
    assert started.value.status == 202
    expect(browser_page.locator("[data-job-status]")).to_have_text("Selesai", timeout=35_000)
    browser_page.locator("[data-job-result] a").click()
    result = browser_page.locator("#latest-evaluation")
    expect(result.get_by_text("ABSA · hasil evaluasi ulang", exact=True)).to_be_visible(timeout=120_000)
    expect(result.get_by_text("Macro-F1", exact=False).first).to_be_visible()


def test_method_comparison_renders_notebook_tables(browser_page):
    browser_page.goto("/admin/ml/methods")
    expect(browser_page.get_by_role("heading", name="ABSA, SBERT, dan rekomendasi gabungan")).to_be_visible()
    for label in ("Peringkat per metode", "Metrik pencarian", "Metrik klasifikasi"):
        expect(browser_page.get_by_role("region", name=label + " 1", exact=True)).to_be_visible()
    assert browser_page.locator("table tbody tr").count() >= 3


def test_manage_cafes(browser_page):
    browser_page.goto("/admin/cafes")
    expect(browser_page.get_by_text("Kafe PMPL Utara", exact=True)).to_be_visible()
    name = f"Kafe PMPL CRUD {uuid4().hex[:8]}"
    browser_page.get_by_role("button", name="Tambah kafe").click()
    dialog = browser_page.get_by_role("dialog")
    dialog.get_by_label("Nama kafe").fill(name)
    dialog.get_by_label("Alamat").fill("Malang QA")
    dialog.get_by_label("Latitude").fill("-7.98")
    dialog.get_by_label("Longitude").fill("112.65")
    dialog.get_by_role("button", name="Simpan kafe").click()
    row = browser_page.get_by_role("row").filter(has_text=name)
    expect(row).to_contain_text("Malang QA")
    row.get_by_role("button", name="Edit").click()
    dialog.get_by_label("Alamat").fill("Alamat terverifikasi PMPL")
    dialog.get_by_role("button", name="Simpan kafe").click()
    expect(row).to_contain_text("Alamat terverifikasi PMPL")
    row.get_by_role("button", name="Hapus").click()
    browser_page.get_by_role("dialog", name="Hapus data ini?").get_by_role("button", name="Hapus").click()
    expect(row).to_have_count(0)
    browser_page.reload()
    expect(row).to_have_count(0)



def test_scraper_job_reads_one_fixture_review_and_shows_csv(browser_page):
    browser_page.goto("/admin/ml/scraping")
    browser_page.locator("#scraping-query").fill("Kafe PMPL Fixture")
    browser_page.locator('input[name="max_cafes"]').fill("1")
    browser_page.locator('input[name="reviews_per_cafe"]').fill("1")
    browser_page.locator("#scraping-browser").select_option("chromium")
    browser_page.locator("#scraping-browser-mode").select_option("headless")
    with browser_page.expect_response(lambda response: response.url.endswith("/scraping/start")) as started:
        browser_page.get_by_role("button", name="Jalankan scraper").click()
    assert started.value.status == 202
    expect(browser_page.locator("[data-job-status]")).to_have_text("Selesai", timeout=45_000)
    browser_page.locator("[data-job-result] a").click()
    table = browser_page.get_by_role("region", name="Tabel data mentah")
    expect(table.get_by_text("Kafe PMPL Fixture", exact=True)).to_be_visible()
    expect(table.get_by_text("Kopi enak dan wifi cepat.", exact=True)).to_be_visible()
    expect(table.locator("tbody tr")).to_have_count(1)


def test_comparison_job_runs_on_postgresql_samples(browser_page):
    browser_page.goto("/admin/ml/compare")
    browser_page.locator("#comparison-sizes").fill("10,12")
    browser_page.locator("#comparison-repeats").fill("1")
    with browser_page.expect_response(lambda response: response.url.endswith("/compare/start")) as started:
        browser_page.get_by_role("button", name="Jalankan perbandingan").click()
    assert started.value.status == 202
    expect(browser_page.locator("#comparison-status")).to_have_text("Selesai", timeout=50_000)
    results = browser_page.get_by_role("region", name="Perbandingan ukuran sampel")
    expect(results.get_by_role("rowheader")).to_have_text(["10", "12"])
    with browser_page.expect_download() as download:
        browser_page.get_by_role("link", name="Unduh JSON").click()
    assert download.value.suggested_filename.endswith(".json")


def test_dashboard_surfaces_invalid_preprocessing_input(browser_page):
    browser_page.goto("/admin/ml/preprocessing")
    browser_page.locator('textarea[name="text"]').fill("   ")
    with browser_page.expect_response(lambda response: response.url.endswith("/analysis/review")) as rejected:
        browser_page.get_by_role("button", name="Lihat tahapan").click()
    assert rejected.value.status == 400
    expect(browser_page.get_by_text("Isi teks ulasan.", exact=True)).to_be_visible()
    expect(browser_page.locator("#review-result")).to_be_empty()
