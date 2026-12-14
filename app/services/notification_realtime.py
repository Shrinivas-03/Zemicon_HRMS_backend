"""Forward local-Postgres notification events to Supabase Realtime Broadcast."""

import asyncio
import logging
from urllib.parse import quote
from uuid import UUID

import requests
from sqlalchemy import text

from app.config import SUPABASE_KEY, SUPABASE_URL
from app.core.config import get_settings
from app.db.session import SessionLocal


logger = logging.getLogger(__name__)
REALTIME_OUTBOX_BATCH_SIZE = 10


def realtime_base_url() -> str:
    settings = get_settings()
    return (settings.notification_realtime_url.strip() or SUPABASE_URL.strip()).rstrip('/')


def realtime_is_configured() -> bool:
    settings = get_settings()
    return bool(
        settings.notification_realtime_enabled
        and realtime_base_url()
        and settings.notification_realtime_public_key.strip()
        and settings.notification_realtime_signing_secret.strip()
        and SUPABASE_KEY.strip()
    )


def publish_notification_signal(user_id: UUID | str, event_type: str, payload: dict) -> None:
    if event_type not in {'created', 'changed'}:
        raise ValueError('Unsupported workspace Realtime event')
    if not realtime_is_configured():
        raise RuntimeError('Workspace Realtime publishing is not configured')

    topic = f'workspace-notifications:{user_id}'
    endpoint = (
        f'{realtime_base_url()}/realtime/v1/api/broadcast/'
        f'{quote(topic, safe="")}/events/{event_type}?private=true'
    )
    response = requests.post(
        endpoint,
        headers={'apikey': SUPABASE_KEY, 'Content-Type': 'application/json'},
        json=payload,
        timeout=(0.5, 2),
        allow_redirects=False,
    )
    if response.is_redirect:
        raise RuntimeError('Supabase Realtime returned a redirect')
    response.raise_for_status()


def drain_notification_realtime_outbox() -> int:
    if not realtime_is_configured():
        return 0

    delivered = 0
    with SessionLocal() as db:
        rows = db.execute(text('''
            SELECT id, user_id, event_type, payload, attempts
            FROM public.notification_realtime_outbox
            WHERE next_attempt <= now()
            ORDER BY created_at, id
            LIMIT :limit
            FOR UPDATE SKIP LOCKED
        '''), {'limit': REALTIME_OUTBOX_BATCH_SIZE}).mappings().all()

        for row in rows:
            attempt = int(row.attempts) + 1
            try:
                publish_notification_signal(row.user_id, row.event_type, row.payload)
            except Exception:
                delay_seconds = min(2 ** min(attempt - 1, 6), 60)
                db.execute(text('''
                    UPDATE public.notification_realtime_outbox
                    SET attempts = :attempts,
                        next_attempt = now() + make_interval(secs => :delay_seconds)
                    WHERE id = :id
                '''), {'attempts': attempt, 'delay_seconds': delay_seconds, 'id': row.id})
                logger.warning(
                    'Supabase Realtime signal delivery failed: event_id=%s attempt=%s',
                    row.id, attempt,
                )
            else:
                db.execute(text('''
                    DELETE FROM public.notification_realtime_outbox WHERE id = :id
                '''), {'id': row.id})
                delivered += 1

        db.commit()
    return delivered


async def notification_realtime_scheduler_loop() -> None:
    """Drain durable signals without requiring the Celery/RabbitMQ worker."""
    while True:
        try:
            processed = await asyncio.to_thread(drain_notification_realtime_outbox)
        except Exception:
            logger.warning('Supabase Realtime outbox drain failed')
            processed = 0
        await asyncio.sleep(0.5 if processed else 1.0)
