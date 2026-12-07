"""Drain the PostgreSQL outbox through the dedicated RabbitMQ Celery queue."""

from datetime import datetime, timedelta, timezone
from functools import lru_cache
from html import escape
import json
import logging

from celery import Celery
from celery.schedules import crontab
from py_vapid import Vapid
from pywebpush import WebPushException, webpush
import requests
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.services.email import _send_email
from app.services.notification_policy import channels_for, push_category
from app.services.notification_push import load_vapid_signer, push_endpoint

logger = logging.getLogger(__name__)
settings = get_settings()
celery_app = Celery("zemicon_notifications", broker=settings.notification_broker_url or None)
celery_app.conf.update(
    task_default_queue="notifications", task_ignore_result=True, task_acks_late=True,
    task_reject_on_worker_lost=True, worker_prefetch_multiplier=1,
    accept_content=["json"], task_serializer="json", timezone="Asia/Kolkata",
    beat_schedule={
        "drain-notifications": {
            "task": "workspace.notifications.drain", "schedule": 10.0,
            "options": {"expires": 30},
        },
        "finalize-daily-attendance-ist": {
            "task": "workspace.attendance.finalize_daily",
            "schedule": crontab(hour=0, minute=0),
        },
    },
)


class PushSession(requests.Session):
    def request(self, method, url, **kwargs):
        kwargs["allow_redirects"] = False
        response = super().request(method, push_endpoint(url), **kwargs)
        if response.is_redirect:
            raise WebPushException("Push provider redirected", response=response)
        return response


def _expand():
    with SessionLocal() as db:
        rows = db.execute(text("""
            SELECT o.notification_id, n.event_type, n.user_id
            FROM notification_outbox o JOIN notifications n ON n.id = o.notification_id
            WHERE NOT o.expanded ORDER BY n.created_at LIMIT 100 FOR UPDATE OF o SKIP LOCKED
        """)).mappings().all()
        for row in rows:
            channels = channels_for(row.event_type, settings.notification_channel_overrides)
            destinations = ["email"] if "email" in channels else []
            if "push" in channels:
                destinations.extend(str(device) for device in db.scalars(text(
                    "SELECT id FROM push_subscriptions WHERE user_id = :user_id"
                ), {"user_id": row.user_id}))
            for destination in destinations:
                db.execute(text("""
                    INSERT INTO notification_deliveries (notification_id, destination)
                    VALUES (:id, :destination) ON CONFLICT DO NOTHING
                """), {"id": row.notification_id, "destination": destination})
            db.execute(text("UPDATE notification_outbox SET expanded = true WHERE notification_id = :id"),
                       {"id": row.notification_id})
        db.commit()


def _route(value):
    if value and value.startswith("/") and not value.startswith("//") and "\\" not in value and not any(ord(c) < 32 for c in value):
        return value
    return "/notifications"


def _push_payload(row, route: str, *, silent: bool, show_details: bool) -> str:
    payload = {
        "id": str(row.id),
        "route": route,
        "silent": silent,
        "timestamp": int(row.created_at.timestamp() * 1000),
    }
    if show_details:
        # Bound the preview so even multibyte text fits within push provider limits.
        def preview(value: str, limit: int) -> str:
            return value if len(value) <= limit else f"{value[:limit - 1]}…"

        payload["show_details"] = True
        payload["title"] = preview(row.title, 120)
        payload["message"] = preview(row.message, 450)
    return json.dumps(payload, ensure_ascii=False)


def _send(db, row, vapid_signer: Vapid | None):
    if not row.profile_active or not row.account_active:
        return "skipped"
    route = _route(row.link_url)
    if row.destination == "email":
        if row.email.casefold() != row.account_email.casefold():
            return "skipped"
        link = settings.frontend_origin.rstrip("/") + route
        _send_email(row.account_email, row.title, f"{row.message}\n\n{link}",
                    f'<p>{escape(row.message)}</p><p><a href="{escape(link, quote=True)}">Open Zemicon Workspace</a></p>',
                    idempotency_key=f"notification/{row.id}")
        return "sent"

    prefs = db.execute(text("SELECT categories, sound, show_details FROM notification_preferences WHERE user_id = :id"),
                       {"id": row.user_id}).mappings().first()
    if prefs and prefs.categories.get(push_category(row.event_type)) is False:
        return "skipped"
    device = db.execute(text("""
        SELECT endpoint, p256dh, auth FROM push_subscriptions
        WHERE id = CAST(:device AS uuid) AND user_id = :user_id
    """), {"device": row.destination, "user_id": row.user_id}).mappings().first()
    if not device:
        return "skipped"
    try:
        with PushSession() as session:
            webpush(
                subscription_info={"endpoint": device.endpoint,
                                   "keys": {"p256dh": device.p256dh, "auth": device.auth}},
                data=_push_payload(row, route, silent=bool(prefs and not prefs.sound),
                                   show_details=bool(prefs and prefs.show_details)),
                vapid_private_key=vapid_signer,
                vapid_claims={"sub": settings.notification_vapid_subject},
                ttl=3600, timeout=10, requests_session=session,
                headers={"Topic": row.id.hex},
            )
    except WebPushException as exc:
        status = exc.response.status_code if exc.response is not None else None
        # Only record the status, since the provider URL and response can contain secrets.
        logger.warning("Push provider rejected delivery: id=%s status=%s", row.id, status)
        if status in (404, 410):
            db.execute(text("DELETE FROM push_subscriptions WHERE id = CAST(:id AS uuid)"),
                       {"id": row.destination})
            return "skipped"
        if status is not None and status < 500 and status not in (408, 429):
            return "failed"
        raise
    return "sent"


def _deliver_one(vapid_signer: Vapid | None):
    with SessionLocal() as db:
        row = db.execute(text("""
            SELECT n.id, n.event_type, n.title, n.message, n.link_url, n.created_at, n.user_id,
                   d.destination, d.attempts, p.email, p.is_active profile_active,
                   u.email account_email, u.is_active account_active
            FROM notification_deliveries d JOIN notifications n ON n.id = d.notification_id
            JOIN profiles p ON p.id = n.user_id LEFT JOIN users u ON u.id = p.id
            WHERE d.state = 'pending' AND d.next_attempt <= now()
              AND (:push_available OR d.destination = 'email')
            ORDER BY d.next_attempt LIMIT 1 FOR UPDATE OF d SKIP LOCKED
        """), {"push_available": vapid_signer is not None}).mappings().first()
        if row is None:
            return False
        attempts = row.attempts + 1
        try:
            state = _send(db, row, vapid_signer)
        except Exception:
            state = "failed" if attempts >= 6 else "pending"
            # Provider error text can contain private URLs or subscription keys.
            logger.warning("Notification delivery failed: id=%s attempt=%s state=%s", row.id, attempts, state)
        db.execute(text("""
            UPDATE notification_deliveries SET state = :state, attempts = :attempts,
            next_attempt = :next_attempt WHERE notification_id = :id AND destination = :destination
        """), {"state": state, "attempts": attempts, "id": row.id, "destination": row.destination,
               "next_attempt": datetime.now(timezone.utc) + timedelta(seconds=30 * 2 ** (attempts - 1))})
        if row.destination == "email" and state in ("sent", "failed"):
            db.execute(text("UPDATE notifications SET email_sent = :sent, email_error = :error WHERE id = :id"),
                       {"id": row.id, "sent": state == "sent", "error": None if state == "sent" else "Delivery failed"})
        db.commit()
        return True


@lru_cache(maxsize=8)
def _warn_invalid_push_config(reason: str) -> None:
    logger.warning("Push deliveries remain queued: %s", reason)


@celery_app.task(name="workspace.notifications.drain", time_limit=150)
def drain_notifications():
    if not settings.notification_broker_url:
        raise RuntimeError("NOTIFICATION_BROKER_URL must be configured for the worker")
    # Validate the configuration before taking any pending rows.
    channels_for("__configuration_check__", settings.notification_channel_overrides)
    _expand()
    vapid_signer = None
    try:
        vapid_signer = load_vapid_signer(
            settings.notification_vapid_public_key, settings.notification_vapid_private_key,
            settings.notification_vapid_subject,
        )
    except ValueError as exc:
        with SessionLocal() as db:
            if db.scalar(text("""
                SELECT EXISTS (SELECT 1 FROM notification_deliveries
                WHERE state = 'pending' AND destination <> 'email')
            """)):
                _warn_invalid_push_config(str(exc))
    for _ in range(5):
        if not _deliver_one(vapid_signer):
            break


@celery_app.task(
    name="workspace.attendance.finalize_daily",
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 5},
)
def finalize_previous_day_attendance():
    """Finalize the previous IST calendar day at midnight Asia/Kolkata."""
    from zoneinfo import ZoneInfo

    from app.services.attendance import finalize_daily_attendance

    attendance_timezone = ZoneInfo("Asia/Kolkata")
    target_date = datetime.now(attendance_timezone).date() - timedelta(days=1)
    with SessionLocal() as db:
        # Serialize duplicate deliveries across workers. The transaction lock
        # remains held until the summary and notification changes are committed.
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            locked = db.execute(
                text("SELECT pg_try_advisory_xact_lock(:lock_id)"),
                {"lock_id": 84720119},
            ).scalar_one()
            if not locked:
                logger.info("Attendance finalization is already running; skipping duplicate task")
                return {"skipped": True, "reason": "already_running", "date": target_date.isoformat()}

        stats = finalize_daily_attendance(db, target_date, tz_name="Asia/Kolkata")
    logger.info("Daily IST attendance finalization completed: %s", stats)
    return stats
