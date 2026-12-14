# Zemicon Workspace API

FastAPI backend for the Zemicon Workspace employee management system. Local accounts, invitation links, and password recovery are managed by this API. Supabase Auth is not used for application sign-in.

## Requirements

- Python 3.12 or newer
- [uv](https://docs.astral.sh/uv/)
- PostgreSQL

## Setup

Copy `.env.example` to `.env`, then configure `DATABASE_URL`, `AUTH_SECRET_KEY`, `ZOHO_SMTP_HOST`, `ZOHO_SMTP_PORT`, `ZOHO_SMTP_USERNAME`, `ZOHO_SMTP_PASSWORD`, `ZOHO_FROM_EMAIL`, `FRONTEND_ORIGIN`, `SUPABASE_URL`, and the backend-only `SUPABASE_SECRET_KEY`. Authentication uses the local `users` table and signed workspace tokens; Supabase Auth is not used. Generate a strong signing secret with:

```bash
python -c 'import secrets; print(secrets.token_urlsafe(48))'
```

Keep the signing secret and Zoho SMTP password only in the backend environment. Use the same `DATABASE_URL` for application access and Alembic migrations. Outbound email is sent directly through authenticated Zoho Mail SMTP. The default for a paid domain mailbox is `smtppro.zoho.com` on port 465 with SSL; port 587 with STARTTLS is also supported. Zoho's account configuration page is authoritative for the correct host for your data center. The authenticated username and `ZOHO_FROM_EMAIL` must be the mailbox address or one of its configured aliases. Use an app-specific password when two-factor authentication requires it. See [Zoho's SMTP configuration guide](https://www.zoho.com/mail/help/zoho-smtp.html). Install dependencies:

```bash
uv sync
```

Apply the additive schema migration before starting local authentication:

```bash
uv run alembic upgrade head
```

The migrations preserve profile IDs and employee data, create `users` and `password_reset_tokens`, and backfill accounts with no password hash. The leave-policy migration creates any missing policy rows without overwriting rules already configured by an administrator. The MoM migration extends the existing meeting schema and adds private attachment metadata. Existing users must use **Forgot password** once to set a local password. No Supabase password can be transferred.

## Run locally

```bash
uv run uvicorn app.main:app --reload
```

The API runs at `http://127.0.0.1:8000`. Health: `/health`; Swagger UI: `/docs`.

## Authentication and access

New sign-ins last 30 minutes by default. Set `AUTH_SESSION_MINUTES=720` in the backend `.env` for a 12-hour session, then restart FastAPI and sign in again. Accepted values are 30 to 1440 minutes. The browser cookie and signed token use the same lifetime, measured from sign-in. Explicit sign-out continues to revoke the session.

- `POST /api/v1/auth/login` checks the local Argon2id password hash and returns a short-lived signed bearer token. The frontend stores it in an HttpOnly cookie.
- `POST /api/v1/auth/logout` revokes the current token version.
- `POST /api/v1/auth/password-reset` requests an email reset link; responses do not reveal whether an account exists.
- `POST /api/v1/auth/password-reset/complete` consumes a one-time link and updates the hash.
- `/api/v1/auth/me` returns the active profile, assigned roles, team memberships, and permissions.
- Admin invitation create/list/resend/revoke routes send one-time links through Zoho Mail SMTP. Invitation tokens are stored only as SHA-256 digests and are consumed on acceptance.
- `/api/v1/users` manages profiles, roles, and local account activation. Deactivation revokes existing tokens.
- `/api/v1/leave` provides leave policies, requests, summaries, and lead decisions. Leave access uses the same local bearer token and database-backed roles.
- `/api/v1/notifications` provides a per-user notification feed and read-state controls. Approved leave decisions notify active workspace users without including leave reasons or other sensitive details.
- Workspace notifications can use private Supabase Realtime Broadcast even when `DATABASE_URL` points to local PostgreSQL. Set the Realtime credentials in the backend environment; PostgreSQL remains the notification source of truth.
- `/api/v1/meetings` provides MoM list, detail, draft, publish, archive, and private attachment operations. Hidden MoMs are filtered in database queries according to creator, attendee, Lead, and Admin access.
- `/api/v1/dashboard/summary` returns role-scoped employee, team, leave, task, and meeting counts for the dashboards.
- `/api/v1/tasks/from-action-point/{action_point_id}` creates and links a task transactionally; it uses the shared task creation service and assignment notification flow.
- Any active workspace member can create tasks for other active members through `POST /api/v1/tasks`. `GET /api/v1/tasks/assignees` provides names and employee codes for the picker. Creating tasks and reassigning them to new recipients share a limit of 20 actions per account per hour.

Supabase Auth is not used for application authentication. `SUPABASE_URL` and the backend-only `SUPABASE_SECRET_KEY` can remain configured for Storage and server-side Realtime publishing. Do not expose any Supabase secret key to the frontend.

Leave request endpoints include `GET /policies`, `PATCH /policies/{leave_type}`, `POST /requests`, `GET /requests`, `GET /requests/{id}`, `PATCH /requests/{id}/decision`, and `GET /summary` under `/api/v1/leave`. Only Admins can change the minimum advance notice. The API records policy changes in the audit log and checks the current rule when each request is submitted. Notice values are expressed in whole hours in the Settings page and as minutes in the API. Remaining leave balances are not calculated because entitlement accounting has not been implemented.

MoM attachments use the private `SUPABASE_MOM_BUCKET` (default `mom-attachments`). The backend provisions the bucket as private on first upload, enforces a 10 MiB default limit and file type allowlist, and returns five-minute signed downloads only after checking MoM visibility. `SUPABASE_SECRET_KEY` must have Storage permissions. Configure `SUPABASE_MOM_BUCKET` or `MOM_ATTACHMENT_MAX_BYTES` only when changing the defaults.

## Attendance QR location pilot

Clock-in and clock-out are initiated from the signed-in workspace on a computer. The displayed QR opens a minimal phone page (not the dashboard), asks for a one-time precise location reading, and submits a short-lived token. Tokens expire after two minutes and are stored only as SHA-256 hashes. The API accepts readings with at most 100 m reported accuracy and requires the full reported accuracy circle to fit within the configured office radius. This validates only the coordinates reported by the browser; browser location can be inaccurate or spoofed and does not prove that the employee is physically at the office. Stronger anti-spoofing requires a trusted managed device or staffed kiosk.

The current office center is `17.3266944, 76.8284722` (17°19′36.1″N, 76°49′42.5″E), with a 200 m pilot radius. These values are configurable with `ATTENDANCE_OFFICE_LATITUDE`, `ATTENDANCE_OFFICE_LONGITUDE`, `ATTENDANCE_GEOFENCE_RADIUS_METERS`, and `ATTENDANCE_MAX_LOCATION_ACCURACY_METERS`. After configuring `.env`, apply the additive attendance migrations yourself before testing:

```bash
uv run alembic upgrade head
```

For phone testing during local development, expose the frontend through HTTPS (for example, your existing ngrok tunnel) and open the workspace on the computer through that same public URL. The QR uses that origin. The phone must open the small capture page in its browser so the browser can request GPS; a QR image alone cannot read device location. Browser GPS is an attendance signal and can be inaccurate or spoofed; do not treat this geofence as proof of physical presence.

Both QR completion endpoints cap request bodies at 8 KiB. The application does not apply IP-based throttling to the public completion routes; configure request-rate limits at the deployment ingress/reverse proxy for `POST /api/attendance/scan` and `POST /api/v1/attendance/challenges/complete`. The per-user challenge-creation limit applies only to authenticated QR issuance, not public completion.

## Attendance exclusions

Apply Alembic revision `019_attendance_exclusions` before starting the updated API and Celery worker. In **Settings → Attendance exclusions**, an Admin can add a workspace email to disable attendance access and exclude that email from attendance reporting and short-hours checks from the current workspace date. Removing the email resumes tracking on the removal date. Previous exclusions and existing attendance records are retained.

## Existing Admin account

After the migration, existing profiles receive local account rows with a null password. Use **Forgot password** from the frontend to set the first password through Zoho Mail. If email delivery is unavailable, an operator can set it interactively without placing the password in shell history:

```bash
uv run python -m app.cli set-password --email admin@example.com
```

The command only updates an existing active local account; it does not create roles or profiles.

## Database history

`001_leave`, `002_auth_access_management`, and `003_unique_employee_codes` preserve their existing schema/data changes. `004_local_user_auth` adds local user accounts and reset-token storage while preserving existing profile and invitation records. `005_leave_policy_setup` ensures the leave policy table and default policy rows exist without replacing configured rules. `006_minutes_of_meeting` adds publication/archive metadata, indexes, reference links, and attachment metadata. `007_mom_status_constraints` allows the workflow's invited-attendee and archived-meeting statuses. Migrations are not run automatically at API startup.

## Notification delivery

See [notification delivery and EC2 rollout](docs/notification-delivery.md) for the event policy, worker configuration and staging checks.
