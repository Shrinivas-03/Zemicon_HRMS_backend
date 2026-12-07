# Workspace notification delivery

FastAPI uses local workspace accounts and keeps the HttpOnly session flow. Alembic 017 adds delivery tables and PostgreSQL triggers without changing existing notifications or their three-day history. No historical events are queued on upgrade. The notification list, unread counts and read state still use the authenticated FastAPI API through the Next.js proxy.

| Event | In-app / Realtime | Web Push | Resend |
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
| Invitation and resend, account setup via invitation, password recovery | | | Existing Resend behavior |

Status, completion and comment notices go to the other assignees and task assigner. MoM notices go to attendees, including for private meetings. There was no existing standalone meeting reminder, attendance reminder, announcement or general administrative notification producer to migrate. Future producers can insert the same notification records and use the default policy.

Existing invitation and recovery mail flows retain their response semantics. In particular, an invitation email failure can still be reported to the operator. Assignments and leave decisions queue email even if a recipient has no push device. Per-user category and sound preferences affect device alerts. Additional operational event overrides are a JSON object keyed by event type, for example `{"task_deadline_reminder":["in_app"]}`. Required email events and the in-app channel remain enabled.

## How delivery works

New notification rows create an outbox entry in the same transaction. Private Supabase Broadcast sends only an opaque notification ID on insert and an invalidation on read changes. The browser shares a single connection across the navbar, dashboard and Notifications page. It refreshes through FastAPI after a signal, reconnect or return to the tab. When Realtime is unavailable, visible tabs fetch every 20 seconds. Browser JWTs expire in five minutes and carry a dedicated receive-only database role and the recipient's UUID.

Celery Beat schedules a drain every ten seconds. The worker expands outbox entries into one unique job per channel destination. PostgreSQL row locks prevent concurrent workers from processing the same job. Transient delivery failures retry with exponential delay up to six attempts. Resend uses a stable idempotency key. Push uses a stable provider topic and browser notification tag. An ambiguous failure after a provider accepts a push can still cause a redelivery. Devices returning HTTP 404 or 410 are removed. Push subscriptions are limited to ten per user, validated against known push provider hosts, and owned by the authenticated registration account. The worker follows no redirects and sends generic device text to keep work details off lock screens.

## EC2 rollout

1. Configure a staging Supabase project first. Check that `realtime.messages` and `realtime.send(jsonb,text,text,boolean)` exist. Run migrations using the project's PostgreSQL migration owner with permission to create the scoped listener role, grant it to Realtime, and set a policy on `realtime.messages`. Verify that the `workspace_notification_receive` policy and `signal_workspace_notification` trigger exist. Stock PostgreSQL without the Supabase Realtime schema runs with API refresh.
2. Configure RabbitMQ on EC2 or a private broker. Bind its listener to loopback for a single-host install, use an application user restricted to its own RabbitMQ vhost, and keep RabbitMQ ports out of public EC2 inbound rules. Use AMQPS for a remote broker.
3. Put the notification variables from `.env.example` in the backend's existing protected `.env`. Use the Supabase project URL, public publishable or anon key, and a Supabase trusted **legacy JWT signing secret** for the token issuer. The JWT signing secret is distinct from the public/secret API keys and FastAPI's `AUTH_SECRET_KEY`. If the project does not accept that signing method, leave the Realtime settings unset until a trusted signer is configured and tested. Run the cross-user test below before enabling production Realtime. Existing public or permissive Realtime policies on the project should not authorize the workspace topic.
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

5. Build the new frontend with `npm ci --include=dev && npm run build`. During the rollout, stop the old FastAPI process before applying the migration. This avoids queuing email for events the old code still sends directly. Apply the migration, start the updated API and Next.js, then start the worker and one Beat instance. Adjust the paths and user in the included unit files as needed. The API process runs the existing business schedulers.

   ```bash
   uv run --locked alembic upgrade head
   # Start the updated FastAPI and Next.js processes here.
   sudo install -m 644 deploy/systemd/zemicon-notifications-{worker,beat}.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable --now zemicon-notifications-worker zemicon-notifications-beat
   sudo journalctl -u zemicon-notifications-worker -u zemicon-notifications-beat -n 60
   ```

6. Open the workspace through its existing HTTPS Nginx URL. The browser loads the Service Worker from `/notification-sw.js` and connects directly to Supabase over WSS. Verify the Supabase certificate and allow that project host in any custom CSP `connect-src`.

## Verification

Run `uv run --locked pytest tests/test_notification_delivery.py tests/test_notifications_api.py tests/test_leave_notifications.py tests/test_meetings_api.py`. Set `ZEMICON_TEST_POSTGRES_URL` to a fresh disposable PostgreSQL database using the `postgresql+psycopg://` dialect to include the migration, worker, and retry integration test. The test creates schema and data in that database. Run `node --test tests/notification-sw.test.mjs` in the frontend.

On staging, sign in as two users and enroll two browsers on one account. Assign that user a task and approve or reject their leave. Check one history item per event, instant updates, one email and one push per enrolled device. Mark a notification read from the other browser and briefly disconnect/reconnect the first to check synchronization. Attempt to join the other account's private topic using the first account's token. Check that the join is rejected. Then pause RabbitMQ, create an eligible notification, and start it again to check outbox recovery.

On Android Chrome and an iOS 16.4+ Home Screen installation, check permission denial, enable push from Notifications, then receive an alert while the app is open, in the background, closed, and with the screen locked. Open the notification to verify its route. Remove a device and repeat. Sign out on one device and confirm the other device still receives push. Exercise an invitation and a password reset against a staging Resend account. These live checks require your provider credentials and devices.
