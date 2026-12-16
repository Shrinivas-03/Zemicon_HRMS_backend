import asyncio
import json
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4, uuid5

import jwt
from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from redis import RedisError
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.orm import Session

from app.api.dependencies import Principal, bearer, get_auth_identity, get_principal
from app.core.config import get_settings
from app.db.session import SessionLocal, get_db
from app.models import NotificationRecord
from app.services.notification_cache import (
    get_notification_cache, notification_feed_revision, notification_snapshot_key, read_snapshot, write_snapshot,
)
from app.services.notification_realtime import realtime_base_url, realtime_is_configured
from app.services.notification_policy import PUSH_CATEGORIES
from app.services.notification_push import PushSubscriptionInput

router = APIRouter(prefix='/notifications', tags=['notifications'])

NOTIFICATION_TTL_DAYS = 3


def _notification_cutoff() -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=NOTIFICATION_TTL_DAYS)


@router.get('')
def list_notifications(
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    user: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    cache = get_notification_cache() if limit == 50 and offset == 0 else None
    key = None
    if cache is not None and db.get_bind().dialect.name == 'postgresql':
        key = notification_snapshot_key(db, user.id)
        try:
            cached = read_snapshot(cache, key)
        except RedisError:
            cache = None
            key = None
        else:
            if cached is not None:
                return cached

    cutoff = _notification_cutoff()
    deleted = db.execute(
        delete(NotificationRecord).where(
            NotificationRecord.user_id == user.id,
            NotificationRecord.created_at < cutoff,
        )
    )
    db.commit()
    if key is not None and deleted.rowcount:
        # Cleanup changes the revision too. Read the new key before filling it.
        key = notification_snapshot_key(db, user.id)

    active_filter = (
        NotificationRecord.user_id == user.id,
        NotificationRecord.created_at >= cutoff,
    )
    query = select(NotificationRecord).where(*active_filter)
    unread_count, oldest = db.execute(
        select(
            func.count().filter(NotificationRecord.is_read.is_(False)),
            func.min(NotificationRecord.created_at),
        ).where(*active_filter)
    ).one()
    rows = db.scalars(
        query.order_by(NotificationRecord.created_at.desc(), NotificationRecord.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    page = {
        'items': [
            {
                'id': str(item.id),
                'event_type': item.event_type,
                'title': item.title,
                'message': item.message,
                'link_url': item.link_url,
                'is_read': item.is_read,
                'created_at': item.created_at,
            }
            for item in rows
        ],
        'unread_count': unread_count,
        'limit': limit,
        'offset': offset,
    }
    if cache is not None and key is not None:
        retention_end = oldest + timedelta(days=NOTIFICATION_TTL_DAYS) if oldest is not None else None
        write_snapshot(cache, key, page, retention_end)
    return page


@router.patch('/{notification_id}/read')
def mark_notification_read(
    notification_id: UUID,
    user: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    notification = db.scalar(
        select(NotificationRecord).where(
            NotificationRecord.id == notification_id,
            NotificationRecord.user_id == user.id,
        )
    )
    if notification is None:
        raise HTTPException(404, 'Notification not found')
    notification.is_read = True
    db.commit()
    return {'id': str(notification.id), 'is_read': True}


@router.post('/read-all')
def mark_all_notifications_read(
    user: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    db.execute(
        update(NotificationRecord)
        .where(NotificationRecord.user_id == user.id, NotificationRecord.is_read.is_(False))
        .values(is_read=True)
    )
    db.commit()
    return {'status': 'ok'}


@router.get('/delivery-config')
def delivery_config(user: Principal = Depends(get_principal)):
    """Issue a scoped credential; never expose the workspace session or signing keys."""
    settings = get_settings()
    realtime = None
    if realtime_is_configured():
        now = datetime.now(timezone.utc)
        realtime = {
            'url': realtime_base_url(),
            'key': settings.notification_realtime_public_key,
            'topic': f'workspace-notifications:{user.id}',
            'token': jwt.encode({
                # Use a Realtime-only subject so auth.uid() elsewhere does not
                # identify this token as a workspace account.
                'sub': str(uuid5(UUID('33e20094-4273-4a35-9c2b-38b8c9f761e0'), str(user.id))),
                'role': 'authenticated', 'aud': 'authenticated',
                'iat': now, 'exp': now + timedelta(minutes=5),
                'workspace_realtime': 'notifications',
                'workspace_notification_recipient': str(user.id),
            }, settings.notification_realtime_signing_secret, algorithm='HS256'),
        }
    return {
        'realtime': realtime,
        'live_stream': realtime is None,
        'push_public_key': settings.notification_vapid_public_key,
    }


@router.get('/events')
def notification_events(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    """Stream per-account invalidations without holding database connections open."""
    if credentials is None:
        raise HTTPException(401, 'Authentication required', headers={'WWW-Authenticate': 'Bearer'})
    with SessionLocal() as db:
        user = get_principal(get_auth_identity(credentials, db), db)
        revision = notification_feed_revision(db, user.id)

    def check_revision(last_revision: str, heartbeat: bool):
        with SessionLocal() as db:
            current = notification_feed_revision(db, user.id)
            if heartbeat or current != last_revision:
                get_principal(get_auth_identity(credentials, db), db)
            return current

    async def events():
        current = revision
        # The feed could have changed between its initial fetch and this connection.
        yield 'event: change\ndata: {}\n\n'
        for tick in range(1, 61):
            await asyncio.sleep(1)
            heartbeat = tick % 15 == 0
            try:
                next_revision = await run_in_threadpool(check_revision, current, heartbeat)
            except HTTPException:
                return
            if next_revision != current:
                current = next_revision
                yield 'event: change\ndata: {}\n\n'
            elif heartbeat:
                yield ': heartbeat\n\n'

    return StreamingResponse(
        events(),
        media_type='text/event-stream',
        headers={'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'},
    )


@router.get('/devices')
def list_devices(user: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    return [dict(row) for row in db.execute(text("""
        SELECT id, created_at FROM push_subscriptions WHERE user_id = :user_id
        ORDER BY created_at DESC
    """), {'user_id': user.id}).mappings()]


@router.post('/devices')
def register_device(data: PushSubscriptionInput, user: Principal = Depends(get_principal),
                    db: Session = Depends(get_db)):
    if not get_settings().notification_vapid_public_key:
        raise HTTPException(503, 'Push notifications are not configured')
    # Serialize registration per user so the device cap holds across concurrent requests.
    db.execute(text("SELECT id FROM profiles WHERE id = :id FOR UPDATE"), {'id': user.id})
    existing = db.execute(text("SELECT id, user_id FROM push_subscriptions WHERE endpoint = :endpoint"),
                          {'endpoint': data.endpoint}).mappings().first()
    if existing and existing['user_id'] != user.id:
        raise HTTPException(409, 'Reset this browser subscription before registering it')
    if not existing:
        count = db.scalar(text("SELECT count(*) FROM push_subscriptions WHERE user_id = :id"), {'id': user.id})
        if count >= 10:
            raise HTTPException(409, 'Remove an existing device before adding another')
    device_id = db.scalar(text("""
        INSERT INTO push_subscriptions (id, user_id, endpoint, p256dh, auth)
        VALUES (:id, :user_id, :endpoint, :p256dh, :auth)
        ON CONFLICT (endpoint) DO UPDATE SET p256dh = excluded.p256dh, auth = excluded.auth
        WHERE push_subscriptions.user_id = excluded.user_id
        RETURNING id
    """), {'id': uuid4(), 'user_id': user.id, 'endpoint': data.endpoint, **data.keys.model_dump()})
    if device_id is None:
        raise HTTPException(409, 'Reset this browser subscription before registering it')
    db.commit()
    return {'id': device_id}


@router.delete('/devices/{device_id}', status_code=204)
def remove_device(device_id: UUID, user: Principal = Depends(get_principal),
                  db: Session = Depends(get_db)):
    db.execute(text("DELETE FROM push_subscriptions WHERE id = :id AND user_id = :user_id"),
               {'id': device_id, 'user_id': user.id})
    db.commit()

class PreferencesInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    sound: StrictBool = True
    show_details: StrictBool = False
    categories: dict[str, StrictBool] = Field(default_factory=dict, max_length=len(PUSH_CATEGORIES))

    @field_validator('categories')
    @classmethod
    def validate_categories(cls, values):
        if set(values) - set(PUSH_CATEGORIES):
            raise ValueError('Unknown notification category')
        return values


@router.get('/preferences', response_model=PreferencesInput)
def notification_preferences(user: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    row = db.execute(text("SELECT categories, sound, show_details FROM notification_preferences WHERE user_id = :id"),
                     {'id': user.id}).mappings().first()
    return dict(row) if row else PreferencesInput()


@router.put('/preferences', response_model=PreferencesInput)
def update_notification_preferences(data: PreferencesInput, user: Principal = Depends(get_principal),
                                    db: Session = Depends(get_db)):
    row = db.execute(text("""
        INSERT INTO notification_preferences (user_id, categories, sound, show_details)
        VALUES (:id, CAST(:categories AS jsonb), :sound, COALESCE(:show_details, false))
        ON CONFLICT (user_id) DO UPDATE SET
            categories = excluded.categories,
            sound = excluded.sound,
            show_details = COALESCE(:show_details, notification_preferences.show_details)
        RETURNING categories, sound, show_details
    """), {'id': user.id, 'categories': json.dumps(data.categories), 'sound': data.sound,
           'show_details': data.show_details if 'show_details' in data.model_fields_set else None}).mappings().one()
    db.commit()
    return dict(row)
