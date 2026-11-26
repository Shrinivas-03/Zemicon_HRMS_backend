from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.dependencies import Principal, get_principal
from app.db.session import get_db
from app.models import NotificationRecord

router = APIRouter(prefix='/notifications', tags=['notifications'])


@router.get('')
def list_notifications(
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    user: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    query = select(NotificationRecord).where(NotificationRecord.user_id == user.id)
    unread_count = db.scalar(
        select(func.count()).select_from(NotificationRecord).where(
            NotificationRecord.user_id == user.id,
            NotificationRecord.is_read.is_(False),
        )
    ) or 0
    rows = db.scalars(
        query.order_by(NotificationRecord.created_at.desc(), NotificationRecord.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return {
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
