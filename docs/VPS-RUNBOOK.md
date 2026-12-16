# Zemicon VPS runbook

The Ubuntu 24.04 VPS at `51.79.144.213` hosts three applications behind Nginx. Certbot manages HTTPS.

| System | Public address | Local upstream | Data and background services |
| --- | --- | --- | --- |
| HRMS | `https://workspace.zemicon.in/login` | Next.js `127.0.0.1:3000` → FastAPI `127.0.0.1:8000` | VPS PostgreSQL 17 on `5433`, RabbitMQ, VPS Redis DB 0, Zoho SMTP |
| Docmost | `https://docmost.zemicon.in` and `https://workspace.zemicon.in:8443` | Docker container `127.0.0.1:3001` | Supabase PostgreSQL and S3-compatible Storage, VPS Redis DB 1, Zoho SMTP |
| Raven | `https://chat.zemicon.in/raven` | Frappe Docker frontend `127.0.0.1:8082` | Docker MariaDB, Redis, WebSocket service, scheduler and workers, Zoho SMTP via Frappe |

The `workspace`, `docmost`, and `chat` DNS records point to the VPS. Standard HTTPS uses `443`, and the HRMS Docmost embed uses `8443`. Keep port `80` available for certificate validation and redirects. Keep the application, Redis, RabbitMQ, and database ports private.

On 2026-12-16, external HTTPS requests returned HTTP 200 for the HRMS login page, both Docmost addresses, and Raven. Those checks confirm public reachability. Authentication, email, push, collaborative editing, and capacity under load need separate checks.

## HRMS

The browser reaches Next.js through Nginx. Next.js forwards authenticated API requests to FastAPI over loopback. FastAPI uses local PostgreSQL 17 for accounts, attendance, leave, tasks, and notification records. The PostgreSQL 16 cluster also installed on the VPS uses `5432`. Check `pg_lsclusters` before running administrative commands.

The backend environment is `~/Zemicon_HRMS_backend/.env`. It uses one `DATABASE_URL` pointing to `127.0.0.1:5433/zemicon`, `FRONTEND_ORIGIN=https://workspace.zemicon.in`, and the local broker and Redis settings. The agreed session duration is `AUTH_SESSION_MINUTES=720`, or 12 hours from sign-in. The frontend `~/Zemicon_HRMS_frontend/.env.local` uses `APP_TRUSTED_ORIGINS=https://workspace.zemicon.in` and `INTERNAL_API_BASE_URL=http://127.0.0.1:8000`.

HRMS runs without Supabase. PostgreSQL feeds the authenticated live notification stream. Celery workers send eligible task emails and Web Push using RabbitMQ, Zoho, and VAPID credentials. A recipient can get an alert after their session expires and sign in to open the task. The HRMS meeting-attachment feature still requires a local storage implementation. Docmost attachments use Docmost's own Supabase bucket.

### Deploy an update

```bash
cd ~/Zemicon_HRMS_backend
git pull --ff-only origin main
"$HOME/.local/bin/uv" sync --locked --no-dev --python /usr/bin/python3.12
.venv/bin/alembic current
.venv/bin/alembic heads
```

If the update has new migrations, back up the PostgreSQL 17 database and run `.venv/bin/alembic upgrade head` during the update window. Restart the backend and any installed Celery services after updating the backend checkout.

```bash
sudo systemctl restart zemicon-api
sudo systemctl restart zemicon-notifications-worker zemicon-notifications-beat

cd ~/Zemicon_HRMS_frontend
git pull --ff-only origin main &&
npm run build &&
sudo systemctl restart zemicon-web
```

### Debug HRMS

```bash
sudo systemctl is-active zemicon-api zemicon-web
curl -fsS http://127.0.0.1:8000/health
curl -fsS -o /dev/null -w 'Next.js: HTTP %{http_code}\n' http://127.0.0.1:3000/login
sudo journalctl -u zemicon-api -u zemicon-web --since '15 minutes ago' --no-pager
pg_lsclusters
```

- **Request origin could not be verified** — match `APP_TRUSTED_ORIGINS` and `FRONTEND_ORIGIN` to the exact browser origin, without a trailing slash. Restart the frontend and API.
- **Database login or migration failure** — test with `psql -h 127.0.0.1 -p 5433 -U zemicon -d zemicon -W`. Use the PostgreSQL password. URL-encode password characters such as `@` in `DATABASE_URL`. Check migration history before upgrading a database that has tables but no tracked revision.
- **Invitation or password reset fails** — check API logs for the SMTP exception. Zoho `554 5.7.8 Access Restricted` calls for verifying the mailbox's exact SMTP host, app password, and any approved-IP restrictions. Retry the existing invitation after fixing the account.
- **In-app notifications are slow** — in browser DevTools check that `/api/backend/notifications/events` returns `text/event-stream`. Periodic reconnection is expected. Make sure the frontend and backend updates were both deployed.
- **No phone alert or task email** — check the worker, Beat, and RabbitMQ. For push, check the VAPID pair and recipient device registration. On iOS, register from the installed Home Screen app. Assign a fresh task to verify delivery.

```bash
sudo systemctl is-active rabbitmq-server zemicon-notifications-worker zemicon-notifications-beat
sudo rabbitmqctl list_queues -p zemicon name messages consumers
sudo journalctl -u zemicon-notifications-worker -u zemicon-notifications-beat \
  --since '15 minutes ago' --no-pager
```

The `notifications` queue should have a consumer. Run one Beat instance. Beat also schedules attendance finalization. See the repository’s [notification delivery guide](notification-delivery.md) for installing the services and validating VAPID credentials without printing them.

## Docmost

One container in `~/docmost` serves both public addresses. Inside HRMS, the **Docs** page embeds `https://workspace.zemicon.in:8443`. Docmost validates its own sign-in and document permissions.

The protected `~/docmost/.env` uses `HOST=127.0.0.1`, `PORT=3001`, and `REDIS_URL=redis://127.0.0.1:6379/1`. Docker host networking allows the container to reach Redis over loopback. The original Render `APP_SECRET`, `DATABASE_URL`, and `AWS_S3_*` settings connect to the existing Supabase workspace and Storage bucket. `APP_URL=https://workspace.zemicon.in:8443` gives the base for generated links. The iframe uses `IFRAME_EMBED_ALLOWED=true` and `IFRAME_ALLOWED_ORIGINS=https://workspace.zemicon.in`. Outgoing mail uses `MAIL_DRIVER=smtp` and the Docmost `SMTP_*` settings.

### Update and debug Docmost

The first VPS launch of `docmost/docmost:latest` applied Supabase database migrations. Pin a verified release or image digest in `~/docmost/compose.yaml` before the next planned upgrade. Back up both the Supabase database and its attachment objects before upgrading. Keep the old Render service suspended while the VPS instance uses the same database.

```bash
cd ~/docmost
sudo docker compose ps
sudo docker compose logs --tail=80 docmost
redis-cli -h 127.0.0.1 -n 1 ping
curl -fsS -o /dev/null -w 'Docmost local: HTTP %{http_code}\n' http://127.0.0.1:3001/
curl -fsS -o /dev/null -w 'Docmost public: HTTP %{http_code}\n' https://docmost.zemicon.in/
```

- **502 just after startup** — wait for the Redis and database connections and migrations. Look for `Listening on http://127.0.0.1:3001` before retrying.
- **Local 200, public 502** — confirm the Nginx upstream. If only `8443` fails, check that listener and the VPS and provider firewall rules.
- **New workspace setup screen** — verify that `DATABASE_URL` points to the existing Supabase database before creating anything.
- **Blank or blocked iframe** — check the embed response for `Content-Security-Policy: frame-ancestors 'self' https://workspace.zemicon.in`. After editing Docmost’s environment, run `sudo docker compose up -d` to apply the settings.
- **Read-only editor or broken collaboration** — verify WebSocket Upgrade and Connection headers in the Nginx sites for both Docmost addresses. Test editing the same page from two accounts. [Docmost reverse proxy guide](https://docmost.com/docs/self-hosting/reverse-proxy)
- **Pages load but attachments fail** — verify the S3 endpoint, region, bucket, credentials, and path-style setting against the working Render configuration.
- **Invitation fails** — check container logs and the account’s Zoho SMTP host and app password. Port `465` uses `SMTP_SECURE=true`. Port `587` uses STARTTLS with `SMTP_SECURE=false`.

## Raven Chat

Raven is installed on the Frappe site `chat.zemicon.in` in the Docker project `raven` at `~/raven`. The custom image combines Frappe v16 with Raven v3.2.0. Nginx forwards requests to the Frappe Docker frontend. Frappe runs the backend, WebSocket server, scheduler, and queue workers behind that frontend. MariaDB and the Raven Redis services are private to this stack.

Raven uses Frappe accounts. Configure mail in **Frappe Desk → Email Account**. Set the Zoho sender and credentials, enable **Outgoing** and **Default Outgoing**, and use the account address as sender. Leave **Enable Incoming** off for outbound-only email. Use **SSL** with port `465` or **TLS** with port `587`.

### Update and debug Raven

Before an upgrade, back up the Frappe site and its files. Build a compatible Frappe and Raven image, set the new image tag in `~/raven/.env`, and use the same Compose project and overrides. Follow the [Frappe site operations guide](https://github.com/frappe/frappe_docker/blob/main/docs/04-operations/01-site-operations.md) for backups and migrations. Retain the previous image and pre-upgrade backup for recovery.

```bash
cd ~/raven
sudo docker compose -p raven -f compose.yaml -f overrides/compose.mariadb.yaml \
  -f overrides/compose.redis.yaml -f compose.raven.yaml ps -a
sudo docker exec raven-backend-1 bench --site chat.zemicon.in list-apps
sudo docker exec raven-backend-1 bench doctor
curl -fsS -o /dev/null -w 'Raven local: HTTP %{http_code}\n' http://127.0.0.1:8082/raven
curl -fsS -o /dev/null -w 'Raven public: HTTP %{http_code}\n' https://chat.zemicon.in/raven
```

- **Scheduler disabled** — run `sudo docker exec raven-backend-1 bench --site chat.zemicon.in enable-scheduler`. Then check `bench doctor` for worker status. [Frappe scheduler commands](https://docs.frappe.io/framework/user/en/bench/frappe-commands#scheduler-commands)
- **Invitation missing** — open **Email Queue**. **Not Sent** means it is pending. **Error** shows the cause. **Sent** means Frappe handed it to the mail server. To send pending mail immediately, run `sudo docker exec raven-backend-1 bench --site chat.zemicon.in execute frappe.email.queue.flush`. This flushes pending email for the site. [Frappe email queue troubleshooting](https://docs.frappe.io/framework/help/emails-are-stuck-in-the-email-queue-or-sent-late-how-do-i-retry-them)
- **IMAP/POP error** — turn off **Enable Incoming** for the outgoing Zoho account.
- **Messages arrive only after refreshing** — check browser WebSocket requests, Nginx Upgrade headers, and the Docker `websocket` service logs. Test with two signed-in accounts.
- **404 or wrong site** — check `FRAPPE_SITE_NAME_HEADER=chat.zemicon.in` and the Frappe site name. The first-run `configurator` container is expected to exit with code 0 when done.

## Shared VPS checks and backups

Start with the public URL, then check its matching local upstream. A refused upstream connection to `3000` points to Next.js, `3001` to Docmost, and `8082` to the Raven frontend.

```bash
sudo nginx -t
sudo tail -n 30 /var/log/nginx/error.log
sudo /snap/bin/certbot certificates
sudo /snap/bin/certbot renew --dry-run
sudo ss -ltnp
uptime
free -h
df -h
sudo docker stats --no-stream
```

- **DNS or HTTPS error** — verify `getent ahostsv4 HOSTNAME` shows the VPS IP and the certificate covers the hostname. `workspace.zemicon.in` uses the same certificate on `443` and `8443`. The Docmost and Raven subdomains have their own certificates.
- **Capacity** — a quiet VPS snapshot before Raven showed 7.6 GiB RAM, 6.1 GiB available, and 768 Nginx connections per worker. Check these metrics during busy hours. That snapshot does not establish capacity for 50 active users.
- **Backup coverage** — keep off-VPS backups of HRMS PostgreSQL 17, Docmost’s Supabase database and Storage objects, and Raven’s database plus its public and private site files. Keep encrypted copies of deployment settings and VAPID keys. Test restores in isolation. Check pending Docmost jobs before replacing or clearing its Redis database.

Keep credentials in protected configuration files. Remove passwords, full database URLs, invitation and reset tokens, and private keys from any logs you share.
