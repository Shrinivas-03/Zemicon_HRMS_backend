"""Optional per-recipient cache for the first page of the notification feed."""

import json
import logging
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from uuid import UUID

from fastapi.encoders import jsonable_encoder
from redis import Redis, RedisError
from redis.backoff import NoBackoff
from redis.retry import Retry
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import get_settings

logger = logging.getLogger(__name__)
NOTIFICATION_CACHE_TTL_SECONDS = 30


@lru_cache
def get_notification_cache() -> Redis | None:
    url = get_settings().notification_redis_url.strip()
    if not url:
        return None
    try:
        return Redis.from_url(
            url,
            socket_connect_timeout=0.15,
            socket_timeout=0.15,
            max_connections=16,
            retry=Retry(NoBackoff(), 0),
            decode_responses=True,
        )
    except ValueError:
        logger.warning("Invalid notification Redis URL; using PostgreSQL")
        return None


def notification_feed_revision(db: Session, user_id: UUID) -> str:
    revision = db.scalar(text("""
        SELECT revision FROM public.notification_feed_revisions WHERE user_id = :user_id
    """), {"user_id": user_id})
    return str(revision or "empty")


def notification_snapshot_key(db: Session, user_id: UUID) -> str:
    prefix = get_settings().notification_redis_prefix
    return f"{prefix}:notifications:v1:{user_id}:{notification_feed_revision(db, user_id)}"


def read_snapshot(cache: Redis, key: str) -> dict | None:
    """Return a snapshot only while all rows used to build it are in retention."""
    payload = cache.get(key)
    if payload is None:
        return None
    try:
        snapshot = json.loads(payload)
        if snapshot["expires_at"] > datetime.now(timezone.utc).timestamp():
            return snapshot["page"]
    except (KeyError, TypeError, ValueError):
        logger.debug("Ignoring an invalid notification cache entry")
    return None


def write_snapshot(cache: Redis, key: str, page: dict, retention_end: datetime | None) -> None:
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=NOTIFICATION_CACHE_TTL_SECONDS)
    if retention_end is not None:
        expires_at = min(expires_at, retention_end)
    ttl_ms = int((expires_at - now).total_seconds() * 1000)
    if ttl_ms <= 0:
        return
    try:
        cache.set(key, json.dumps({
            "expires_at": expires_at.timestamp(),
            "page": jsonable_encoder(page),
        }), px=ttl_ms)
    except RedisError:
        logger.debug("Could not cache notification feed")
