# Workspace notification delivery

FastAPI uses local workspace accounts and keeps the HttpOnly session flow. Alembic 017 adds delivery tables and PostgreSQL triggers without changing existing notifications or their three-day history. No historical events are queued on upgrade. The notification list, unread counts and read state still use the authenticated FastAPI API through the Next.js proxy.

| Event | In-app / Realtime | Web Push | Zoho Mail SMTP |
| --- | --- | --- | --- |
| New assignment, reassignment and MoM action-point task assignment | Yes | Opt-in | Yes |
| Leave approved or rejected, to the requester | Yes | Opt-in | Yes |
| Coworker leave and WFH updates | Yes | Opt-in | |
| Task edits, status changes, completion and comments | Yes | Opt-in | |
| Daily task reminders and overdue alerts to Leads/assigner | Yes | Opt-in | Previously emailed |
| New leave requests to Leads, excluding WFH as before | Yes | Opt-in | Previously emailed |
| Daily update reminders | Yes | Opt-in | Previously emailed |
| Consecutive short hours alerts to Leads | Yes | Opt-in | |
| MoM publication and edits, to attendees | Yes | Opt-in | |
| Invitation and resend, account setup via invitation, password recovery | | | Direct SMTP |

Status, completion and comment notices go to the other assignees and task assigner. MoM notices go to attendees, including for private meetings. There was no existing standalone meeting reminder, attendance reminder, announcement or general administrative notification producer to migrate. Future producers can insert the same notification records and use the default policy.

Existing invitation and recovery mail flows retain their response semantics. In particular, an invitation email failure can still be reported to the operator. Assignments and leave decisions queue email even if a recipient has no push device. Per-user category and sound preferences affect device alerts. Additional operational event overrides are a JSON object keyed by event type, for example `{"task_deadline_reminder":["in_app"]}`. Required email events and the in-app channel remain enabled.

## How delivery works

### VPS deployment without Supabase

Set `NOTIFICATION_REALTIME_ENABLED=false` in the backend `.env` to disable the hosted bridge. The frontend uses the authenticated `/api/backend/notifications/events` stream instead. The stream uses PostgreSQL notification revisions from migration 020 and works when the Supabase outbox trigger is disabled. Keep the route on the Next.js proxy. A successful response uses `text/event-stream` and `X-Accel-Buffering: no`.

Device alerts use Web Push separately. For a checkout at `/home/ubuntu/Zemicon_HRMS_backend`, install and start the included units:

```bash
cd ~/Zemicon_HRMS_backend
sudo install -m 644 deploy/systemd/zemicon-notifications-{worker,beat}.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now zemicon-notifications-worker zemicon-notifications-beat
sudo rabbitmqctl list_queues -p zemicon name messages consumers
```

Set `NOTIFICATION_BROKER_URL`, the VAPID public key, an absolute private PEM path readable by `ubuntu`, and the VAPID subject in `.env`. From the backend checkout, verify the keys without printing them:

```bash
.venv/bin/python - <<'PY'
from app.core.config import get_settings
from app.services.notification_push import load_vapid_signer

settings = get_settings()
load_vapid_signer(
    settings.notification_vapid_public_key,
    settings.notification_vapid_private_key,
    settings.notification_vapid_subject,
)
print('VAPID configuration is valid')
PY
```

Restart the API and both Celery services after changing these settings. Open **Notifications** on the recipient’s device, enable notifications and confirm **This device** appears. On iPhone or iPad, do this from the installed Home Screen app. Assign a new task to that recipient and verify both the live feed and a device alert.

### Supabase Realtime deployment

Migration 022 writes private Realtime signals to a PostgreSQL outbox in the same transaction as each notification insert or read-state change. The FastAPI process forwards only an opaque notification ID (or an empty invalidation) to Supabase Realtime's Broadcast REST API. This works when `DATABASE_URL` points to a local PostgreSQL server; that database does not need Supabase's `realtime` schema. The browser shares one private WebSocket connection across the navbar, dashboard and Notifications page, then refreshes its data through FastAPI after a signal, reconnect or return to the tab. When Realtime is unavailable, visible tabs continue fetching every 20 seconds.

For local PostgreSQL deployments, apply [`supabase-realtime-notification-policies.sql`](supabase-realtime-notification-policies.sql) once in the Supabase project's SQL Editor. Migration 017 can create these policies only when Alembic runs against a database that has Supabase's `realtime` schema; a local workspace database does not have that schema. Set `NOTIFICATION_REALTIME_ENABLED=true`, the Supabase public publishable/anon key, and the project's trusted JWT signing secret in the backend environment. Keep the signing secret and server-only `SUPABASE_SECRET_KEY` out of the browser. `NOTIFICATION_REALTIME_URL` may be blank when `SUPABASE_URL` is set. The API issues five-minute, recipient-scoped JWTs; never replace this with a public channel.

Browser JWTs expire in five minutes. They use Supabase's built-in `authenticated` role, a separate Realtime subject, and a signed recipient claim. Restrictive policies on the Supabase project's `realtime.messages` table limit workspace Broadcast reads to the recipient's exact topic and prevent client writes to workspace topics. The migration creates no roles and changes no system role memberships. Realtime's upstream authorization code can switch to the role in a token, but a custom role requires privileges for the hosted service's connection role and is not the documented portable setup. See [Supabase Realtime authorization](https://supabase.com/docs/guides/realtime/authorization) and the [Realtime authorization implementation](https://github.com/supabase/realtime/blob/main/lib/realtime/tenants/authorization.ex).

Celery Beat schedules a drain every ten seconds. The worker expands outbox entries into one unique job per channel destination. PostgreSQL row locks prevent concurrent workers from processing the same job. Transient delivery failures retry with exponential delay up to six attempts. SMTP messages carry a stable `Message-ID` derived from the delivery key, but SMTP does not provide provider-side idempotency; an ambiguous failure after Zoho accepts a message can still cause a retry and duplicate delivery. Push uses a stable provider topic and browser notification tag. An ambiguous failure after a provider accepts a push can still cause a redelivery. Devices returning HTTP 404 or 410 are removed. Push subscriptions are limited to ten per user, validated against known push provider hosts, and owned by the authenticated registration account. The worker follows no redirects. Device alerts use generic text by default. Migration 018 adds the **Show full notification details** preference, which includes the title and message in future push alerts on the account’s registered devices. Phone notification settings control whether those details are visible on the lock screen. Very long messages are shortened to fit provider limits.

The same Celery Beat instance schedules daily attendance finalization at **00:00 Asia/Kolkata**. It finalizes the prior IST calendar date, then calculates daily summaries and short-hours alerts using the existing attendance service. The task retries transient failures and takes a PostgreSQL advisory transaction lock to avoid simultaneous duplicate runs. Keep one Beat instance active, with at least one worker consuming the `notifications` queue. The API no longer runs a separate attendance finalization timer.

## Redis cache for the notification bell

Apply Alembic revision `020_notification_cache`, then set `NOTIFICATION_REDIS_URL` in the FastAPI environment and restart the API to cache the bell’s first page and unread count. Leave the URL blank to use PostgreSQL for every read. Set a distinct `NOTIFICATION_REDIS_PREFIX` per deployment if multiple environments share Redis.

For Redis on the same host, use a private loopback listener and a URL such as `redis://127.0.0.1:6379/0`. For a separate host, use a private Redis endpoint with authentication and TLS (`rediss://`). Keep the URL in the server environment. Cached entries contain notification previews and should be accessible only to the API. [Redis security guide](https://redis.io/docs/latest/management/security/)

PostgreSQL remains the source of truth. Its per-user revision makes the next read pick up new notifications and read-state changes after commit. Cached snapshots expire after at most 30 seconds, and the API reads PostgreSQL if Redis is unavailable. The Realtime outbox is drained by FastAPI and does not require RabbitMQ; RabbitMQ continues to handle Celery jobs.

## EC2 rollout

1. Configure a staging Supabase project for Storage and Realtime. Apply `supabase-realtime-notification-policies.sql` in its SQL Editor and confirm private-only channels are enabled. The workspace database can be local PostgreSQL; Alembic migration 022 installs the local outbox trigger while the Supabase project provides Realtime and Storage.
2. Configure RabbitMQ on EC2 or a private broker. Bind its listener to loopback for a single-host install, use an application user restricted to its own RabbitMQ vhost, and keep RabbitMQ ports out of public EC2 inbound rules. Use AMQPS for a remote broker.
3. Put the notification variables from `.env.example` in the backend's protected `.env`. Use the Supabase project URL (`NOTIFICATION_REALTIME_URL` can be blank to use `SUPABASE_URL`), public publishable or anon key, and a Supabase trusted **legacy JWT signing secret** for the token issuer. The backend uses `SUPABASE_SECRET_KEY` to publish private Broadcast signals; it is never sent to the browser. Keep the signing secret and service key server-side. Supabase services can also accept an `authenticated` JWT outside Realtime, so disable the unused Data API for the Zemicon project ([Supabase instructions](https://supabase.com/docs/guides/api/securing-your-api#disable-the-data-api)). Check that authenticated Storage policies do not grant these tokens access to private files. If another application relies on the Data API, keep Realtime issuance disabled until its Data API and Storage policies explicitly deny workspace notification tokens. Set `NOTIFICATION_REALTIME_ENABLED=true` after these checks, verify the authorized and denied subscriptions in staging, and repeat the configuration for production. Enable private-only channels in Supabase Realtime settings for this project.
4. Generate VAPID keys once from the backend checkout and copy the printed public key into `NOTIFICATION_VAPID_PUBLIC_KEY`. Keep the private key on the server and set `NOTIFICATION_VAPID_PRIVATE_KEY` to its absolute path. Use a real operator contact such as `mailto:ops@your-company.com` for `NOTIFICATION_VAPID_SUBJECT`. Reuse the same pair across deployments.

   ```bash
   uv sync --locked
   umask 077
   openssl ecparam -name prime256v1 -genkey -noout -out notification-vapid.pem
   .venv/bin/python - <<'PY'
   from base64 import urlsafe_b64encode
   from pathlib import Path
   from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_pem_private_key

   key = load_pem_private_key(Path("notification-vapid.pem").read_bytes(), password=None)
   point = key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
   print(urlsafe_b64encode(point).decode().rstrip("="))
   PY
   ```

   Store the private file outside the Git checkout after generation. The web process reads the public key and the worker reads the private file.

5. Build the new frontend with `npm ci --include=dev && npm run build`. During the rollout, stop the old FastAPI process before applying the migration. This avoids queuing email for events the old code still sends directly. Apply the migration, start the updated API and Next.js, then start the worker and one Beat instance. Adjust the paths and user in the included unit files as needed. The API runs task and daily-update reminders; Celery Beat and its worker run attendance finalization at midnight IST.

   ```bash
   uv run --locked alembic upgrade head
   # Start the updated FastAPI and Next.js processes here.
   sudo install -m 644 deploy/systemd/zemicon-notifications-{worker,beat}.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now zemicon-notifications-worker zemicon-notifications-beat
   sudo journalctl -u zemicon-notifications-worker -u zemicon-notifications-beat -n 60
   ```

6. Open the workspace through its existing HTTPS Nginx URL. The browser loads the Service Worker from `/notification-sw.js` and connects directly to Supabase over WSS. Verify the Supabase certificate and allow that project host in any custom CSP `connect-src`.

## Recovering from the reserved-role migration error

A failure in the original `017` rolls back its DDL under Alembic's PostgreSQL transaction. From the backend checkout containing the correction, run `uv run --locked alembic current`. If it reports `016_daily_update_reminders`, retry `uv run --locked alembic upgrade head`. Confirm that `current` then reports `017_notification_delivery`. Do not stamp the revision, drop delivery tables, or manually grant memberships to Supabase system roles. If the database already reports `017` but lacks the corrected policies, the earlier revision was applied or stamped separately and Alembic will skip it. Leave Realtime issuance disabled and reconcile the policy definitions with a forward migration before enabling it. An intentional downgrade of a successful `017` is blocked because dropping the outbox and delivery tables would lose queued work and device registrations.

## Verification

Run `uv run --locked pytest tests/test_notification_delivery.py tests/test_notifications_api.py tests/test_leave_notifications.py tests/test_meetings_api.py`. Set `ZEMICON_TEST_POSTGRES_URL` to a fresh disposable PostgreSQL database using the `postgresql+psycopg://` dialect to include the migration, worker, and retry integration test. The test creates schema and data in that database. Run `node --test tests/notification-sw.test.mjs` in the frontend.

On staging, sign in as two users and enroll two browsers on one account. Assign that user a task and approve or reject their leave. Check one history item per event, instant updates, one email and one push per enrolled device. Mark a notification read from the other browser and briefly disconnect/reconnect the first to check synchronization. With the first account's token, confirm its own private channel joins and a join to the second account's private topic is rejected. Test the workspace topic with a normal token lacking the scope claim, and verify that client Broadcast publishing is denied even on the first account's own topic. Test a private attachment and try to access it directly using the notification token to confirm Storage isolation. Then pause RabbitMQ, create an eligible notification, and start it again to check outbox recovery.

On Android Chrome and an iOS 16.4+ Home Screen installation, check permission denial, enable push from Notifications, then receive an alert while the app is open, in the background, closed, and with the screen locked. Open the notification to verify its route. Remove a device and repeat. Sign out on one device and confirm the other device still receives push. Exercise an invitation and a password reset against a staging Zoho Mail mailbox. These live checks require Zoho SMTP credentials and devices.

## Diagnose a registered phone that receives no push

Seeing an in-app notification confirms the event was saved. Seeing **This device** confirms the browser registered a subscription. Push also requires the worker to create and deliver a job for that subscription.

1. On EC2, check RabbitMQ, Worker, and Beat. The `notifications` queue should have subscribers and Beat should schedule the drain. Run these commands after creating a new task for the affected user.

   ```bash
   sudo systemctl is-active rabbitmq-server zemicon-notifications-worker zemicon-notifications-beat
   sudo rabbitmqctl list_queues -p zemicon name messages consumers
   sudo journalctl -u zemicon-notifications-worker -u zemicon-notifications-beat --since '15 minutes ago' --no-pager
   ```

2. In the Supabase SQL Editor, check recent task assignments for the affected recipient. Replace the example email in the editor. The result omits subscription URLs, credentials, and recipient details.

   ```sql
   SELECT n.created_at, o.expanded,
          (SELECT count(*) FROM public.push_subscriptions s WHERE s.user_id = n.user_id) AS devices,
          COALESCE(d.state, 'no push job') AS push_state,
          d.attempts
   FROM public.notifications n
   JOIN public.profiles p ON p.id = n.user_id
   LEFT JOIN public.notification_outbox o ON o.notification_id = n.id
   LEFT JOIN public.notification_deliveries d
     ON d.notification_id = n.id AND d.destination <> 'email'
   WHERE lower(p.email) = lower('employee@example.com') AND n.event_type = 'task_assigned'
   ORDER BY n.created_at DESC
   LIMIT 10;
   ```

   - **No outbox row** for a fresh event. Check migration `017` and the `queue_workspace_notification` trigger.
   - **`expanded = false`** or **`pending`**. Check the worker and Beat logs for broker, database, or retry errors.
   - **Expanded with no push job**. Check whether the recipient had a push subscription when the job ran and whether the worker had its VAPID configuration. The corrected worker keeps new push jobs pending when VAPID fails validation and continues sending email. Older events processed without a job need a fresh assignment after setup is fixed.
   - **Failed**. Check the worker log for the provider HTTP status. Verify that both VAPID keys are from the same pair, the private key file is readable by the service user, and the subject is a valid contact such as `mailto:ops@example.com`.
   - **Skipped**. Check that the Tasks category is enabled, the account is active, and the phone is still registered. Expired or revoked subscriptions can be removed by the worker.
   - **Sent**. The provider accepted the push. Check the phone's notification permission, Focus or Do Not Disturb, and whether alerts are allowed on the lock screen. On iPhone or iPad, open Zemicon from the Home Screen installation when enrolling it.

Keep the existing VAPID pair when correcting deployment settings. If you actually rotated the pair, remove the registration for that phone and enable it again using the new public key. Restart the API and the notification worker after editing backend settings.
