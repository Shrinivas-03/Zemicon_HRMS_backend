from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies import Principal, get_principal
from app.core.config import get_settings
from app.db.session import get_db
from app.models import AuditLog, DailyUpdate, Profile

router = APIRouter(prefix='/daily-updates', tags=['daily updates'])


class DailyUpdateInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    completed: str = Field(min_length=1, max_length=5000)
    planned: str = Field(default='', max_length=5000)
    blockers: str = Field(default='', max_length=5000)

    @field_validator('completed', 'planned', 'blockers', mode='before')
    @classmethod
    def strip_text(cls, value):
        return value.strip() if isinstance(value, str) else value


def _today() -> date:
    try:
        tz = ZoneInfo(get_settings().app_timezone or 'Asia/Kolkata')
    except ZoneInfoNotFoundError:
        tz = ZoneInfo('Asia/Kolkata')
    return datetime.now(tz).date()


def _can_submit(user: Principal) -> None:
    if not ({'Lead', 'Employee'} & user.roles):
        raise HTTPException(403, 'Lead or Employee role required')


def _serialize(row: DailyUpdate, author_name: str) -> dict:
    return {
        'id': row.id, 'author_id': row.author_id, 'author_name': author_name,
        'work_date': row.work_date, 'completed': row.completed, 'planned': row.planned,
        'blockers': row.blockers, 'created_at': row.created_at, 'updated_at': row.updated_at,
    }


@router.get('/today')
def get_today(user: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    _can_submit(user)
    today = _today()
    row = db.scalar(select(DailyUpdate).where(DailyUpdate.author_id == user.id, DailyUpdate.work_date == today))
    return {'today': today, 'item': _serialize(row, user.name) if row else None}


@router.put('/today')
def save_today(data: DailyUpdateInput, user: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    _can_submit(user)
    today = _today()
    # Locking the author row serializes simultaneous create requests for the same day.
    db.scalar(select(Profile.id).where(Profile.id == user.id).with_for_update())
    row = db.scalar(select(DailyUpdate).where(DailyUpdate.author_id == user.id, DailyUpdate.work_date == today))
    action = 'daily_update_updated' if row else 'daily_update_created'
    if row is None:
        row = DailyUpdate(author_id=user.id, work_date=today, completed=data.completed, planned=data.planned, blockers=data.blockers)
        db.add(row)
        db.flush()
    else:
        row.completed, row.planned, row.blockers = data.completed, data.planned, data.blockers
        row.updated_at = datetime.now(timezone.utc)
    db.add(AuditLog(actor_id=user.id, action=action, record_type='daily_update', record_id=str(row.id), details={'work_date': today.isoformat()}))
    db.commit()
    db.refresh(row)
    return _serialize(row, user.name)


@router.get('')
def list_updates(work_date: date | None = None, limit: int = Query(20, ge=1, le=100),
                 offset: int = Query(0, ge=0), user: Principal = Depends(get_principal),
                 db: Session = Depends(get_db)):
    filters = []
    if not ({'Admin', 'Lead'} & user.roles):
        _can_submit(user)
        filters.append(DailyUpdate.author_id == user.id)
    if work_date is not None:
        filters.append(DailyUpdate.work_date == work_date)
    total = db.scalar(select(func.count()).select_from(DailyUpdate).where(*filters)) or 0
    rows = db.execute(
        select(DailyUpdate, Profile.name).join(Profile, Profile.id == DailyUpdate.author_id)
        .where(*filters).order_by(DailyUpdate.work_date.desc(), DailyUpdate.updated_at.desc(), DailyUpdate.id.desc())
        .offset(offset).limit(limit)
    ).all()
    return {'items': [_serialize(row, name) for row, name in rows], 'total': total,
            'limit': limit, 'offset': offset, 'today': _today()}
