# Cafind Backend

FastAPI service for cafe lists, cafe details, reviews, and search.

## Setup

```bash
python -m venv .venv
python -m pip install -r requirements.txt
```

Copy `.env.example` to `.env` and configure the PostgreSQL connection locally.
Apply migrations before starting the API:

```bash
alembic upgrade head
uvicorn app.main:app --reload
```

Open `/docs` on the running server to inspect request and response schemas.

## Structure

- `app/api/`: API routes and request handling.
- `app/schemas/`: request and response models.
- `app/services/`: cafe, review, and search queries.
- `app/db/`: database models and session setup.
- `alembic/`: schema migrations.

Keep credentials in the local environment and use `.env.example` as the template.
