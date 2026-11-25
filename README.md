# Zemicon Workspace API

FastAPI leave management service using PostgreSQL and Supabase Auth.

## Setup

Install Python 3.12 and uv. Copy `.env.example` to `.env` and configure `DATABASE_URL`, `MIGRATION_DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `FRONTEND_ORIGIN`, and `APP_TIMEZONE`. The migration URL should use a direct connection or Supabase session pooler; credentials must never be committed.

Run `uv sync`, then `uv run uvicorn app.main:app --reload`. Health: `/health`; interactive API documentation: `/docs`.

Inspect the development database and its project reference before running `uv run alembic upgrade head`. Confirm there are no conflicting tables. The migration enables row level security without direct client policies; the backend database role needs appropriate privileges. Do not use this migration against an unidentified or production database. Migrations are never run at startup.

## API contracts

All `/api/v1/leave` endpoints require a Supabase bearer access token and active profile. User identities are verified with Supabase Auth; roles and team membership are read from the database.

- `GET /policies`: active leave types and minimum notice minutes.
- `PATCH /policies/{leave_type}`: Admin updates `minimum_notice_minutes` (nonnegative integer), with audit record.
- `POST /requests`: accepts `leave_type`, `team_id`, timezone-aware `start_at`, `end_at`, `reason`, and optional `supporting_information`. The selected team must contain the authenticated employee. Types are `casual`, `sick`, `emergency`, `wfh`, `half_day`. New requests are pending; notice is captured at submission.
- `GET /requests`: accepts `scope` (`mine`, `team`, `organization`), `status`, `leave_type`, `employee_id`, `start_at`, `end_at`, `limit`, and `offset`. Date filters select overlapping requests. Team and organization scopes require Lead and Admin roles respectively.
- `GET /requests/{id}`: returns a request visible to the caller.
- `PATCH /requests/{id}/decision`: accepts `decision` (`approved` or `rejected`) and `reason`; only the assigned team Lead may decide a pending request. Self-approval is disallowed. Decisions and policy changes are audited.
- `GET /summary`: accepts the same scopes and returns status counts, the number of distinct employees currently on leave or WFH, and `remaining_leave_balance: null`.

Responses and request schemas are documented in `/docs`. Duration is elapsed whole minutes; annual entitlements, half-day duration, holiday deductions, and retroactive sick-leave limits require policy decisions. No balance deductions are implemented.

Run isolated local tests with `uv run python -m pytest -q`; tests use an in-memory SQLite database and never touch Supabase.
