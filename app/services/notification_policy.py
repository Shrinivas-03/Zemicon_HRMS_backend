"""Delivery rules for workspace events. Security mail stays on its existing paths."""

import json
from uuid import UUID, uuid5

from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.models import NotificationRecord

POLICY = {
    event: frozenset({"in_app", "push", "email"})
    for event in ("task_assigned", "leave_request_approved", "leave_request_rejected")
}
DEFAULT_CHANNELS = frozenset({"in_app", "push"})
NAMESPACE = UUID("8e33eefc-5898-4398-840c-d937dad21b3b")


def channels_for(event: str, overrides: str = "{}") -> frozenset[str]:
    if event in POLICY:
        return POLICY[event]
    configured = json.loads(overrides).get(event)
    if configured is None:
        return DEFAULT_CHANNELS
    if not isinstance(configured, list) or not all(
        isinstance(channel, str) and channel in ("in_app", "push") for channel in configured
    ):
        raise ValueError("Operational channels may only contain in_app and push")
    return frozenset({"in_app", *configured})


def notify_once(db: Session, *, key: str, user_id: UUID, event_type: str,
                title: str, message: str, link_url: str) -> bool:
    row_id = uuid5(NAMESPACE, f"{event_type}:{user_id}:{key}")
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else postgres_insert
    return db.scalar(insert(NotificationRecord).values(
        id=row_id, user_id=user_id, event_type=event_type,
        title=title, message=message, link_url=link_url,
    ).on_conflict_do_nothing(index_elements=["id"]).returning(NotificationRecord.id)) is not None


PUSH_CATEGORIES = ("tasks", "leave", "attendance", "meetings", "announcements", "workspace")


def push_category(event: str) -> str:
    return next((category for prefix, category in (
        ("task_", "tasks"), ("leave_", "leave"), ("wfh_", "leave"),
        ("attendance_", "attendance"), ("mom_", "meetings"), ("meeting_", "meetings"),
        ("community_announcement", "announcements"), ("announcement_", "announcements"),
    ) if event.startswith(prefix)), "workspace")
