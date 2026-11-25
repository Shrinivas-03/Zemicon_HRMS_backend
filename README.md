# Zemicon Workspace API

FastAPI backend for the Zemicon Workspace employee management system. This repository includes the existing in-memory user and task endpoints and the Leave Management API.

## Requirements

- Python 3.12 or newer
- [uv](https://docs.astral.sh/uv/)

## Setup

Copy `.env.example` to `.env` and configure `DATABASE_URL`, `MIGRATION_DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `FRONTEND_ORIGIN`, and `APP_TIMEZONE`. Keep credentials out of Git. Then install dependencies:

```bash
uv sync
```

## Run locally

```bash
uv run uvicorn app.main:app --reload
```

The API runs at `http://127.0.0.1:8000`. Health: `/health`; Swagger UI: `/docs`.

## API areas

- `/api/v1/users` and `/api/v1/tasks` provide the existing in-memory user and task endpoints.
- `/api/v1/leave` provides leave policies, requests, summaries, and lead decisions. Leave endpoints require a Supabase bearer access token and an active profile; identity is verified with Supabase Auth, and roles/team membership come from the database.

Leave request endpoints include `GET /policies`, `PATCH /policies/{leave_type}`, `POST /requests`, `GET /requests`, `GET /requests/{id}`, `PATCH /requests/{id}/decision`, and `GET /summary` under `/api/v1/leave`. The `scope` query supports `mine`, `team`, and `organization`, subject to role checks. New requests start pending, and only the assigned team Lead can decide a pending request. Policy changes and decisions are audited. Remaining leave balances are not calculated because entitlements have not been configured.

## Database migrations and tests

Before applying migrations, inspect the development database and project reference and confirm there are no conflicting tables. The Alembic migration enables row level security without direct client policies; the backend database role needs appropriate privileges. Migrations are never run at application startup. Do not run them against an unidentified or production database.

Run the isolated leave API tests with:

```bash
uv run python -m pytest -q
```

Tests use an in-memory SQLite database and do not access Supabase.
