# Cafind Backend

FastAPI service for cafe lists, cafe details, reviews, and search.

## Setup from a fresh clone on Windows

Clone this repo and `cafind-machine-learning` into the same parent directory,
using those directory names. From the backend directory:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -c ../cafind-machine-learning/requirements.txt
.\start.ps1 -Demo
```

Open `http://127.0.0.1:8002/admin` for sample data. Demo mode needs neither
PostgreSQL nor the SBERT model. Stop demo mode before starting the live dashboard
on the same port.

For the live dashboard, create a PostgreSQL database or use the team's existing
database. To reproduce the team's data on another machine, restore a private
PostgreSQL backup into the new database. Copy `.env.example` to `.env` and
set `DATABASE_URL` and `ADMIN_API_KEY` for that database and backend.

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\start.ps1
```

Open `/docs` on the running server to inspect request and response schemas.
For semantic search, run the [ML database pipeline](../cafind-machine-learning/README.md)
after loading cafe and review data, or restore an index built from the same
database snapshot. Use demo mode if you only need to show the dashboard.

## Notification promos

In the live dashboard at `http://127.0.0.1:8002/admin/cafes`, sign in as
`admin` with the backend's `ADMIN_API_KEY`. Select **Edit** on a cafe and
fill in **Promo notifikasi** with a short summary, the official source URL,
and the expiration date and time in WIB. Save to make the promo eligible for
mobile recommendations. To withdraw it, select **Hapus promo dari rekomendasi
berikutnya** and save.

Run this backend's Alembic migrations before starting it. The same promo can
also be managed through `PATCH /api/admin/cafes/{cafe_id}` using `X-API-Key`.
Mobile clients request a nearby notification through
`POST /api/v1/cafes/notification-suggestion`.

### Send a push notification from the dashboard

Set `FCM_PROJECT_ID` in the backend environment and configure Google
Application Default Credentials with permission to send FCM messages for that
project. For a short local test, `FCM_ACCESS_TOKEN` can hold a short-lived OAuth
access token. Keep credentials out of the repository.

With Cafind installed on the Android phone, open **Profil → Pengaturan →
Salin token FCM** in the debug build and grant notification permission.
Open `/admin/notifications`, select a cafe, fill the title and message, and
paste the device token. Set `FCM_DEMO_DEVICE_TOKEN` in the backend environment
and restart it to use that device for each dashboard send without pasting its
token again. The message carries the cafe ID so that tapping it opens the
associated detail screen.

## Structure

- `app/api/`: API routes and request handling.
- `app/schemas/`: request and response models.
- `app/services/`: cafe, review, and search queries.
- `app/db/`: database models and session setup.
- `alembic/`: schema migrations.

Keep credentials in the local environment and use `.env.example` as the template.

## Machine learning checkout

All backend ML imports, pipeline execution and index metadata use `app/ml_paths.py`.
The source is the sibling checkout `../cafind-machine-learning`:

```python
ML_DIR = BACKEND_ROOT.parent / "cafind-machine-learning"
```

This checkout supplies ABSA database synchronization, SBERT search/indexing and
the review-count comparison runner. The backend uses its own `.venv`, including
ML dependencies; leave `ML_PYTHON` unset to use that same interpreter for jobs.
On Linux/macOS, use `.venv/bin/python` and `.venv/bin/alembic` instead.
Embedding metadata and vectors are read from that same checkout's `data/processed`.

## Review-count comparison

Open /admin/ml/compare to benchmark nested samples such as 100, 500 and 1000
reviews from one read-only database snapshot. This is inference/indexing with
the existing rule-based ABSA and pretrained SBERT, not model training.

The worker `../cafind-machine-learning/scripts/compare_review_sizes.py` reads the selected
ML checkout configured in app/ml_paths.py. It requires the SBERT model in the
local cache and never downloads it automatically. Each run stores experimental
indexes and CSV/JSON reports separately under .runtime/ml-comparisons/runs.
Production review status, aspect rows and the active recommendation index are
not modified.

Three repeats use nested seeded samples. Timings exclude initial model loading
and warmup. Top-5 overlap is Jaccard against the largest sample in each repeat;
it measures stability, not relevance accuracy. Manual aspect/relevance labels
are needed before reporting accuracy/F1 for ABSA or retrieval quality.

## Dataset and local demo

Open `/admin/ml/dataset` to see dataset counts, preprocessing clauses, and saved
ABSA results. Review pages show six entries at a time and prioritize examples
from different cafes with saved aspects.

On Windows, run `.\start.ps1` and open `http://127.0.0.1:8002/admin/ml/dataset`
for the configured PostgreSQL dataset. Run `.\start.ps1 -Demo` for example data
when PostgreSQL is unavailable. In both modes, `/admin/ml/compare` can display
completed reports already saved in `.runtime/ml-comparisons/runs`.

## Demonstrasi Machine Learning

Jalankan `.\start.ps1`, buka `http://127.0.0.1:8002/admin/ml/analysis`, lalu
masuk sebagai `admin` dengan `ADMIN_API_KEY` dari `.env`. Sidebar membuka
Scraping data, Preprocessing, ABSA & SBERT, Evaluasi model, dan Komparasi metode.

- Siapkan CSV di `../cafind-machine-learning/data/raw` dan indeks yang sudah ada
  di `data/processed` pada repo tersebut. Semantic Search dan ABSA Filter
  membaca PostgreSQL dari konfigurasi backend. SBERT memakai model pralatih
  lokal yang sama dengan indeks.
- Scraper dan preprocessing otomatis memakai `../cafind-machine-learning/.venv`
  jika tersedia. Atur `ML_PYTHON` di `.env` jika ingin memakai interpreter lain. Scraper
  memerlukan Playwright, sedangkan evaluasi memerlukan openpyxl. Untuk pilihan
  Chromium, jalankan `python -m playwright install chromium` dari lingkungan ML.
- Buka `/admin/ml/preprocessing` dan klik **Jalankan preprocessing**. Skrip
  memakai CSV dari scraping terakhir yang berhasil, dengan arsip `data/raw`
  sebagai sumber awal jika belum pernah scraping. Skrip memerlukan pandas dan
  tqdm. Setelah selesai, klik **Lihat hasil preprocessing** lalu **Impor ke
  database** untuk menyimpan kafe dan ulasan bersih ke PostgreSQL. Hasil CSV
  preprocessing tersimpan di `.runtime/ml-preprocessing/runs`. Setelah impor
  berhasil, dashboard mengekspor katalog dan ulasan dari PostgreSQL ke
  `cafind-machine-learning/data/raw` dengan cadangan CSV lama di `.csv_backups`.
- Jika Google Maps meminta login, buka profil khusus scraper dari repo ML
  dengan `python scripts/scraper.py --login-only --browser chrome`. Masuk di
  Chrome, periksa akses ulasan, tutup jendela profil, lalu tekan Enter. Pilih
  Google Chrome dan Tampilkan jendela browser di formulir Scraping data.
  Jendela terbuka di komputer backend dan akan ditutup saat proses selesai.
- Evaluasi mencari `dataset-validasi-absa-f3-cafind.csv` dan
  `hasil-evaluasi-absa-f4-cafind.xlsx` di `../pbl-sem-5_kel-2/docs/Milestone 2/Output`.
  Atur `ML_EVALUATION_DATA_DIR` di `.env` jika disimpan di folder lain.
- Hasil scraper dan evaluasi ulang tersimpan di `.runtime/ml-scraping/runs`
  dan `.runtime/ml-evaluation/runs`. Scraper meneruskan `--no-backend`.
  Evaluasi membaca label dan CSV, lalu menulis laporan JSON.
