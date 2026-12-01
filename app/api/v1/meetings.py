from __future__ import annotations

import logging
import re
from datetime import date, datetime, timezone
from pathlib import PurePosixPath
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import Principal, get_principal
from app.core.config import get_settings
from app.db.session import get_db
from app.models import (
    ActionPoint,
    AuditLog,
    Meeting,
    MeetingAgendaItem,
    MeetingAttachment,
    MeetingAttendee,
    MeetingLink,
    Profile,
    Role,
    UserAccount,
    UserRole,
)
from app.schemas.meetings import MeetingUpsert
from app.services.meeting_storage import (
    ALLOWED_MIME_TYPES,
    SIGNED_URL_TTL_SECONDS,
    create_private_download_url,
    delete_private_file,
    upload_private_file,
)

router = APIRouter(prefix='/meetings', tags=['minutes of meeting'])
logger = logging.getLogger(__name__)

_EXTENSION_MIME_TYPES = {
    '.pdf': 'application/pdf',
    '.doc': 'application/msword',
    '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    '.xls': 'application/vnd.ms-excel',
    '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    '.csv': 'text/csv',
    '.txt': 'text/plain',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.png': 'image/png',
}


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _iso(value: datetime | None) -> str | None:
    normalized = _utc(value)
    return normalized.isoformat() if normalized else None


def _visible_condition(user: Principal):
    if {'Admin', 'Lead'} & user.roles:
        return True
    public_published = and_(
        Meeting.status == 'Published',
        or_(Meeting.is_hidden.is_(False), Meeting.is_hidden.is_(None)),
        Meeting.archived_at.is_(None),
    )
    attendee = exists(select(MeetingAttendee.id).where(
        MeetingAttendee.meeting_id == Meeting.id,
        MeetingAttendee.user_id == user.id,
    ))
    return or_(public_published, Meeting.created_by == user.id, attendee)


def _can_edit(meeting: Meeting, user: Principal) -> bool:
    return meeting.created_by == user.id or bool({'Admin', 'Lead'} & user.roles)


def _get_visible_meeting(db: Session, meeting_id: UUID, user: Principal, *, lock: bool = False) -> Meeting:
    query = select(Meeting).where(Meeting.id == meeting_id, _visible_condition(user))
    if lock:
        query = query.with_for_update()
    meeting = db.scalar(query)
    if meeting is None:
        raise HTTPException(404, 'Meeting not found')
    return meeting


def _audit(db: Session, actor_id: UUID, event: str, record_type: str, record_id: UUID,
           request: Request, details: dict | None = None) -> None:
    db.add(AuditLog(
        actor_id=actor_id,
        action=event,
        record_type=record_type,
        record_id=str(record_id),
        details=details or {},
        ip_address=request.client.host if request.client else None,
    ))


def _profiles_with_roles(db: Session, ids: set[UUID]) -> tuple[dict[UUID, Profile], dict[UUID, set[str]]]:
    if not ids:
        return {}, {}
    rows = db.execute(
        select(Profile, Role.name)
        .outerjoin(UserRole, UserRole.user_id == Profile.id)
        .outerjoin(Role, Role.id == UserRole.role_id)
        .where(Profile.id.in_(ids))
    ).all()
    profiles: dict[UUID, Profile] = {}
    roles: dict[UUID, set[str]] = {}
    for profile, role_name in rows:
        profiles[profile.id] = profile
        roles.setdefault(profile.id, set())
        if role_name:
            roles[profile.id].add(role_name.title())
    return profiles, roles


def _person_json(profile: Profile | None, roles: set[str] | None = None) -> dict | None:
    if profile is None:
        return None
    return {
        'id': str(profile.id),
        'name': profile.name,
        'email': profile.email,
        'employee_code': profile.employee_code,
        'department': profile.department,
        'roles': sorted(roles or set()),
    }


def _attachment_json(attachment: MeetingAttachment, uploader: Profile | None) -> dict:
    return {
        'id': str(attachment.id),
        'action_point_id': str(attachment.action_point_id) if attachment.action_point_id else None,
        'uploaded_by': str(attachment.uploaded_by) if attachment.uploaded_by else None,
        'uploaded_by_name': uploader.name if uploader else None,
        'filename': attachment.original_filename,
        'mime_type': attachment.mime_type,
        'size_bytes': attachment.size_bytes,
        'created_at': _iso(attachment.created_at),
    }


def _meeting_detail(db: Session, meeting: Meeting) -> dict:
    attendee_rows = db.scalars(
        select(MeetingAttendee).where(MeetingAttendee.meeting_id == meeting.id)
    ).all()
    agenda_rows = db.scalars(
        select(MeetingAgendaItem)
        .where(MeetingAgendaItem.meeting_id == meeting.id)
        .order_by(MeetingAgendaItem.order_index, MeetingAgendaItem.created_at)
    ).all()
    action_rows = db.scalars(
        select(ActionPoint).where(ActionPoint.meeting_id == meeting.id).order_by(ActionPoint.created_at, ActionPoint.id)
    ).all()
    link_rows = db.scalars(
        select(MeetingLink).where(MeetingLink.meeting_id == meeting.id).order_by(MeetingLink.created_at, MeetingLink.id)
    ).all()
    attachments = db.scalars(
        select(MeetingAttachment).where(MeetingAttachment.meeting_id == meeting.id).order_by(MeetingAttachment.created_at)
    ).all()

    profile_ids = {meeting.organizer_id, meeting.created_by}
    profile_ids.update(value for value in (meeting.updated_by, meeting.published_by, meeting.archived_by) if value)
    profile_ids.update(item.user_id for item in attendee_rows)
    profile_ids.update(item.created_by for item in link_rows if item.created_by)
    profile_ids.update(item.uploaded_by for item in attachments if item.uploaded_by)
    profiles, roles = _profiles_with_roles(db, profile_ids)

    return {
        'id': str(meeting.id),
        'title': meeting.title,
        'department': meeting.department,
        'meeting_date': meeting.date.isoformat(),
        'start_at': _iso(meeting.start_time),
        'end_at': _iso(meeting.end_time),
        'location_or_url': meeting.location_or_url,
        'organizer_id': str(meeting.organizer_id),
        'organizer': _person_json(profiles.get(meeting.organizer_id), roles.get(meeting.organizer_id)),
        'objective': meeting.objective,
        'is_hidden': bool(meeting.is_hidden),
        'status': meeting.status,
        'created_by': str(meeting.created_by),
        'created_by_name': profiles[meeting.created_by].name if meeting.created_by in profiles else 'Former workspace member',
        'updated_by': str(meeting.updated_by) if meeting.updated_by else None,
        'updated_by_name': profiles[meeting.updated_by].name if meeting.updated_by in profiles else None,
        'published_by': str(meeting.published_by) if meeting.published_by else None,
        'published_at': _iso(meeting.published_at),
        'archived_by': str(meeting.archived_by) if meeting.archived_by else None,
        'archived_at': _iso(meeting.archived_at),
        'created_at': _iso(meeting.created_at),
        'updated_at': _iso(meeting.updated_at),
        'participants': [
            {
                **(_person_json(profiles.get(item.user_id), roles.get(item.user_id)) or {
                    'id': str(item.user_id), 'name': 'Former workspace member', 'email': '',
                    'employee_code': None, 'department': None, 'roles': [],
                }),
                'attendance_status': item.attendance_status,
            }
            for item in attendee_rows
        ],
        'agenda_items': [
            {
                'id': str(item.id),
                'agenda_title': item.agenda_title,
                'discussion_notes': item.discussion_notes,
                'decisions_made': item.decisions_made,
                'open_questions': item.open_questions,
                'order_index': item.order_index,
            }
            for item in agenda_rows
        ],
        'action_points': [
            {
                'id': str(item.id),
                'agenda_item_id': str(item.agenda_item_id) if item.agenda_item_id else None,
                'action_point': item.action_point,
                'context': item.context,
                'expected_outcome': item.expected_outcome,
                'priority': item.priority,
                'reference_link': item.reference_link,
                'created_task_id': str(item.created_task_id) if item.created_task_id else None,
            }
            for item in action_rows
        ],
        'reference_links': [
            {'id': str(item.id), 'title': item.title, 'url': item.url}
            for item in link_rows
        ],
        'attachments': [
            _attachment_json(item, profiles.get(item.uploaded_by) if item.uploaded_by else None)
            for item in attachments
        ],
    }


def _validate_people(db: Session, organizer_id: UUID, participants: list) -> None:
    ids = {organizer_id, *(item.user_id for item in participants)}
    active_ids = set(db.scalars(select(Profile.id).where(Profile.id.in_(ids), Profile.is_active.is_(True))).all())
    if active_ids != ids:
        raise HTTPException(422, 'Organizer and participants must be active workspace members')


def _validate_agenda_links(data: MeetingUpsert, agenda_ids: set[UUID]) -> None:
    if any(item.agenda_item_id is not None and item.agenda_item_id not in agenda_ids for item in data.action_points):
        raise HTTPException(422, 'Action points must refer to an agenda item in this meeting')


def _insert_children(db: Session, meeting: Meeting, data: MeetingUpsert, actor_id: UUID) -> None:
    agenda_ids: set[UUID] = set()
    for index, item in enumerate(data.agenda_items):
        item_id = item.id or uuid4()
        if db.get(MeetingAgendaItem, item_id):
            raise HTTPException(409, 'Agenda item identifier is already in use')
        agenda_ids.add(item_id)
        db.add(MeetingAgendaItem(
            id=item_id, meeting_id=meeting.id, agenda_title=item.agenda_title,
            discussion_notes=item.discussion_notes, decisions_made=item.decisions_made,
            open_questions=item.open_questions, order_index=item.order_index if item.order_index else index,
        ))
    _validate_agenda_links(data, agenda_ids)
    for participant in data.participants:
        db.add(MeetingAttendee(
            meeting_id=meeting.id, user_id=participant.user_id,
            attendance_status=participant.attendance_status,
        ))
    for item in data.action_points:
        item_id = item.id or uuid4()
        if db.get(ActionPoint, item_id):
            raise HTTPException(409, 'Action point identifier is already in use')
        db.add(ActionPoint(
            id=item_id, meeting_id=meeting.id, agenda_item_id=item.agenda_item_id,
            action_point=item.action_point, context=item.context,
            expected_outcome=item.expected_outcome, priority=item.priority,
            reference_link=str(item.reference_link) if item.reference_link else None,
        ))
    for link in data.reference_links:
        db.add(MeetingLink(meeting_id=meeting.id, title=link.title, url=str(link.url), created_by=actor_id))


def _sync_children(db: Session, meeting: Meeting, data: MeetingUpsert, actor_id: UUID) -> None:
    old_agenda = {item.id: item for item in db.scalars(select(MeetingAgendaItem).where(MeetingAgendaItem.meeting_id == meeting.id)).all()}
    old_actions = {item.id: item for item in db.scalars(select(ActionPoint).where(ActionPoint.meeting_id == meeting.id)).all()}
    agenda_ids: set[UUID] = set()
    for index, item in enumerate(data.agenda_items):
        item_id = item.id or uuid4()
        row = old_agenda.get(item_id)
        if item.id is not None and row is None and db.get(MeetingAgendaItem, item_id):
            raise HTTPException(409, 'Agenda item does not belong to this meeting')
        if row is None:
            row = MeetingAgendaItem(id=item_id, meeting_id=meeting.id)
            db.add(row)
        row.agenda_title = item.agenda_title
        row.discussion_notes = item.discussion_notes
        row.decisions_made = item.decisions_made
        row.open_questions = item.open_questions
        row.order_index = item.order_index if item.order_index else index
        agenda_ids.add(item_id)
    _validate_agenda_links(data, agenda_ids)

    action_ids: set[UUID] = set()
    for item in data.action_points:
        item_id = item.id or uuid4()
        row = old_actions.get(item_id)
        if item.id is not None and row is None and db.get(ActionPoint, item_id):
            raise HTTPException(409, 'Action point does not belong to this meeting')
        if row is None:
            row = ActionPoint(id=item_id, meeting_id=meeting.id)
            db.add(row)
        row.agenda_item_id = item.agenda_item_id
        row.action_point = item.action_point
        row.context = item.context
        row.expected_outcome = item.expected_outcome
        row.priority = item.priority
        row.reference_link = str(item.reference_link) if item.reference_link else None
        action_ids.add(item_id)

    for action_id, row in old_actions.items():
        if action_id not in action_ids:
            if row.created_task_id:
                raise HTTPException(409, 'An action point linked to a task cannot be removed')
            db.delete(row)
    for agenda_id, row in old_agenda.items():
        if agenda_id not in agenda_ids:
            db.delete(row)

    db.execute(
        MeetingAttendee.__table__.delete().where(MeetingAttendee.meeting_id == meeting.id)
    )
    for participant in data.participants:
        db.add(MeetingAttendee(meeting_id=meeting.id, user_id=participant.user_id,
                               attendance_status=participant.attendance_status))
    db.execute(MeetingLink.__table__.delete().where(MeetingLink.meeting_id == meeting.id))
    for link in data.reference_links:
        db.add(MeetingLink(meeting_id=meeting.id, title=link.title, url=str(link.url), created_by=actor_id))


def _list_item_json(meeting: Meeting, people: dict[UUID, Profile], attendee_counts: dict[UUID, int]) -> dict:
    return {
        'id': str(meeting.id),
        'title': meeting.title,
        'department': meeting.department,
        'meeting_date': meeting.date.isoformat(),
        'start_at': _iso(meeting.start_time),
        'end_at': _iso(meeting.end_time),
        'location_or_url': meeting.location_or_url,
        'organizer_id': str(meeting.organizer_id),
        'organizer_name': people[meeting.organizer_id].name if meeting.organizer_id in people else 'Former workspace member',
        'is_hidden': bool(meeting.is_hidden),
        'status': meeting.status,
        'created_by': str(meeting.created_by),
        'created_by_name': people[meeting.created_by].name if meeting.created_by in people else 'Former workspace member',
        'attendee_count': attendee_counts.get(meeting.id, 0),
        'created_at': _iso(meeting.created_at),
        'updated_at': _iso(meeting.updated_at),
    }


@router.get('/participants')
def list_participants(user: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    rows = db.execute(
        select(Profile, Role.name)
        .join(UserAccount, UserAccount.id == Profile.id)
        .outerjoin(UserRole, UserRole.user_id == Profile.id)
        .outerjoin(Role, Role.id == UserRole.role_id)
        .where(Profile.is_active.is_(True), UserAccount.is_active.is_(True))
        .order_by(Profile.name)
    ).all()
    entries: dict[UUID, dict] = {}
    for profile, role_name in rows:
        entry = entries.setdefault(profile.id, {
            'id': str(profile.id), 'name': profile.name, 'email': profile.email,
            'employee_code': profile.employee_code, 'department': profile.department, 'roles': [],
        })
        if role_name:
            entry['roles'].append(role_name.title())
    return list(entries.values())


@router.get('')
def list_meetings(
    q: str | None = Query(default=None, max_length=200),
    from_date: date | None = None,
    to_date: date | None = None,
    department: str | None = Query(default=None, max_length=200),
    organizer_id: UUID | None = None,
    participant_id: UUID | None = None,
    status: str | None = Query(default=None, pattern='^(Draft|Published|Archived)$'),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    query = select(Meeting).where(_visible_condition(user))
    if status == 'Archived':
        query = query.where(Meeting.archived_at.is_not(None))
    elif status:
        query = query.where(Meeting.status == status, Meeting.archived_at.is_(None))
    else:
        query = query.where(Meeting.archived_at.is_(None))
    if q:
        query = query.where(Meeting.title.ilike(f'%{q.strip()}%'))
    if from_date:
        query = query.where(Meeting.date >= from_date)
    if to_date:
        query = query.where(Meeting.date <= to_date)
    if department:
        query = query.where(Meeting.department.ilike(f'%{department.strip()}%'))
    if organizer_id:
        query = query.where(Meeting.organizer_id == organizer_id)
    if participant_id:
        query = query.where(exists(select(MeetingAttendee.id).where(
            MeetingAttendee.meeting_id == Meeting.id,
            MeetingAttendee.user_id == participant_id,
        )))

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(query.order_by(Meeting.date.desc(), Meeting.start_time.desc(), Meeting.created_at.desc())
                      .offset(offset).limit(limit)).all()
    if not rows:
        return {'items': [], 'total': total, 'limit': limit, 'offset': offset}
    meeting_ids = {item.id for item in rows}
    person_ids = {item.organizer_id for item in rows} | {item.created_by for item in rows}
    profiles, _ = _profiles_with_roles(db, person_ids)
    attendee_counts = dict(db.execute(
        select(MeetingAttendee.meeting_id, func.count())
        .where(MeetingAttendee.meeting_id.in_(meeting_ids))
        .group_by(MeetingAttendee.meeting_id)
    ).all())
    return {
        'items': [_list_item_json(item, profiles, attendee_counts) for item in rows],
        'total': total,
        'limit': limit,
        'offset': offset,
    }


@router.post('', status_code=201)
def create_meeting(data: MeetingUpsert, request: Request,
                   user: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    _validate_people(db, data.organizer_id, data.participants)
    agenda_ids = {item.id for item in data.agenda_items if item.id}
    _validate_agenda_links(data, agenda_ids)
    now = datetime.now(timezone.utc)
    row = Meeting(
        title=data.title,
        department=data.department,
        date=data.meeting_date,
        start_time=data.start_at.astimezone(timezone.utc),
        end_time=data.end_at.astimezone(timezone.utc),
        location_or_url=data.location_or_url,
        organizer_id=data.organizer_id,
        objective=data.objective,
        is_hidden=data.is_hidden,
        status=data.status,
        created_by=user.id,
        updated_by=user.id,
        published_by=user.id if data.status == 'Published' else None,
        published_at=now if data.status == 'Published' else None,
        created_at=now,
        updated_at=now,
    )
    db.add(row)
    try:
        db.flush()
        _insert_children(db, row, data, user.id)
        _audit(db, user.id, 'mom_created', 'meeting', row.id, request, {'status': row.status, 'is_hidden': row.is_hidden})
        if row.status == 'Published':
            _audit(db, user.id, 'mom_published', 'meeting', row.id, request)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as error:
        db.rollback()
        constraint = getattr(getattr(getattr(error, 'orig', None), 'diag', None), 'constraint_name', None)
        logger.warning('MoM creation violated a database constraint: %s', constraint or 'unknown')
        raise HTTPException(409, 'Meeting details conflict with existing workspace records') from None
    db.refresh(row)
    return _meeting_detail(db, row)


@router.get('/{meeting_id}')
def get_meeting(meeting_id: UUID, user: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    meeting = _get_visible_meeting(db, meeting_id, user)
    return _meeting_detail(db, meeting)


@router.put('/{meeting_id}')
def update_meeting(meeting_id: UUID, data: MeetingUpsert, request: Request,
                   user: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    meeting = _get_visible_meeting(db, meeting_id, user, lock=True)
    if not _can_edit(meeting, user):
        raise HTTPException(403, 'Only the creator, a Lead, or an Admin can edit this meeting')
    if meeting.archived_at is not None:
        raise HTTPException(409, 'Archived meetings cannot be edited')
    if meeting.status == 'Published' and data.status == 'Draft':
        raise HTTPException(409, 'A published meeting cannot be changed back to Draft')
    _validate_people(db, data.organizer_id, data.participants)

    was_hidden = bool(meeting.is_hidden)
    was_published = meeting.status == 'Published'
    now = datetime.now(timezone.utc)
    meeting.title = data.title
    meeting.department = data.department
    meeting.date = data.meeting_date
    meeting.start_time = data.start_at.astimezone(timezone.utc)
    meeting.end_time = data.end_at.astimezone(timezone.utc)
    meeting.location_or_url = data.location_or_url
    meeting.organizer_id = data.organizer_id
    meeting.objective = data.objective
    meeting.is_hidden = data.is_hidden
    meeting.status = data.status
    meeting.updated_by = user.id
    meeting.updated_at = now
    if data.status == 'Published' and not was_published:
        meeting.published_by = user.id
        meeting.published_at = now

    try:
        _sync_children(db, meeting, data, user.id)
        _audit(db, user.id, 'mom_updated', 'meeting', meeting.id, request, {'status': meeting.status})
        if was_hidden != meeting.is_hidden:
            _audit(db, user.id, 'mom_visibility_changed', 'meeting', meeting.id, request,
                   {'is_hidden': meeting.is_hidden})
        if not was_published and meeting.status == 'Published':
            _audit(db, user.id, 'mom_published', 'meeting', meeting.id, request)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as error:
        db.rollback()
        constraint = getattr(getattr(getattr(error, 'orig', None), 'diag', None), 'constraint_name', None)
        logger.warning('MoM update violated a database constraint: %s', constraint or 'unknown')
        raise HTTPException(409, 'Meeting details conflict with existing workspace records') from None
    db.refresh(meeting)
    return _meeting_detail(db, meeting)


@router.post('/{meeting_id}/publish')
def publish_meeting(meeting_id: UUID, request: Request,
                    user: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    meeting = _get_visible_meeting(db, meeting_id, user, lock=True)
    if not _can_edit(meeting, user):
        raise HTTPException(403, 'Only the creator, a Lead, or an Admin can publish this meeting')
    if meeting.archived_at is not None:
        raise HTTPException(409, 'Archived meetings cannot be published')
    if meeting.status == 'Published':
        raise HTTPException(409, 'Meeting is already published')
    now = datetime.now(timezone.utc)
    meeting.status = 'Published'
    meeting.published_by = user.id
    meeting.published_at = now
    meeting.updated_by = user.id
    meeting.updated_at = now
    _audit(db, user.id, 'mom_published', 'meeting', meeting.id, request)
    db.commit()
    db.refresh(meeting)
    return _meeting_detail(db, meeting)


@router.post('/{meeting_id}/archive')
def archive_meeting(meeting_id: UUID, request: Request,
                    user: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    meeting = _get_visible_meeting(db, meeting_id, user, lock=True)
    if not _can_edit(meeting, user):
        raise HTTPException(403, 'Only the creator, a Lead, or an Admin can archive this meeting')
    if meeting.archived_at is not None:
        raise HTTPException(409, 'Meeting is already archived')
    now = datetime.now(timezone.utc)
    meeting.status = 'Archived'
    meeting.archived_at = now
    meeting.archived_by = user.id
    meeting.updated_by = user.id
    meeting.updated_at = now
    _audit(db, user.id, 'mom_archived', 'meeting', meeting.id, request)
    db.commit()
    return {'status': 'Archived'}


@router.post('/{meeting_id}/attachments', status_code=201)
def upload_meeting_attachment(
    meeting_id: UUID,
    request: Request,
    file: UploadFile = File(...),
    action_point_id: UUID | None = Form(default=None),
    user: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
):
    meeting = _get_visible_meeting(db, meeting_id, user, lock=True)
    if not _can_edit(meeting, user) or meeting.archived_at is not None:
        raise HTTPException(403, 'You cannot add attachments to this meeting')
    if action_point_id is not None:
        point = db.scalar(select(ActionPoint).where(
            ActionPoint.id == action_point_id,
            ActionPoint.meeting_id == meeting.id,
        ))
        if point is None:
            raise HTTPException(422, 'The selected action point does not belong to this meeting')

    filename = (file.filename or '').replace('\\', '/').split('/')[-1]
    filename = re.sub(r'[^A-Za-z0-9._ -]', '_', filename).strip(' .')[:255]
    mime_type = _EXTENSION_MIME_TYPES.get(PurePosixPath(filename).suffix.casefold())
    if not filename or not mime_type or mime_type not in ALLOWED_MIME_TYPES:
        raise HTTPException(415, 'Choose a supported PDF, Office document, text file, or PNG/JPEG image')
    supplied_type = (file.content_type or '').split(';', 1)[0].strip().casefold()
    if supplied_type and supplied_type not in {mime_type, 'application/octet-stream'}:
        raise HTTPException(415, 'The file content type does not match its extension')
    maximum = get_settings().mom_attachment_max_bytes
    content = file.file.read(maximum + 1)
    if not content:
        raise HTTPException(422, 'The attachment is empty')
    if len(content) > maximum:
        raise HTTPException(413, f'Attachment exceeds the {maximum // (1024 * 1024)} MB size limit')

    path = f'{meeting.id}/{uuid4()}-{filename}'
    try:
        upload_private_file(path, content, mime_type)
    except Exception:
        logger.exception('Private meeting attachment upload failed')
        raise HTTPException(503, 'Private file storage is unavailable') from None

    row = MeetingAttachment(
        id=uuid4(),
        meeting_id=meeting.id,
        action_point_id=action_point_id,
        uploaded_by=user.id,
        original_filename=filename,
        storage_path=path,
        mime_type=mime_type,
        size_bytes=len(content),
    )
    db.add(row)
    _audit(db, user.id, 'mom_attachment_uploaded', 'meeting_attachment', row.id, request,
           {'meeting_id': str(meeting.id), 'size_bytes': len(content), 'mime_type': mime_type})
    try:
        db.commit()
    except Exception:
        db.rollback()
        try:
            delete_private_file(path)
        except Exception:
            logger.exception('Could not remove orphaned meeting attachment')
        raise HTTPException(500, 'Attachment metadata could not be saved') from None
    db.refresh(row)
    return _attachment_json(row, db.get(Profile, user.id))


@router.get('/{meeting_id}/attachments/{attachment_id}/download')
def download_meeting_attachment(meeting_id: UUID, attachment_id: UUID,
                                user: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    meeting = _get_visible_meeting(db, meeting_id, user)
    attachment = db.scalar(select(MeetingAttachment).where(
        MeetingAttachment.id == attachment_id,
        MeetingAttachment.meeting_id == meeting.id,
    ))
    if attachment is None:
        raise HTTPException(404, 'Attachment not found')
    try:
        url = create_private_download_url(attachment.storage_path)
    except Exception:
        logger.exception('Private meeting attachment download URL generation failed')
        raise HTTPException(503, 'Private file storage is unavailable') from None
    return JSONResponse(
        {'url': url, 'expires_in': SIGNED_URL_TTL_SECONDS},
        headers={'Cache-Control': 'no-store, private'},
    )


@router.delete('/{meeting_id}/attachments/{attachment_id}', status_code=204)
def delete_meeting_attachment(meeting_id: UUID, attachment_id: UUID, request: Request,
                              user: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    meeting = _get_visible_meeting(db, meeting_id, user, lock=True)
    if not _can_edit(meeting, user):
        raise HTTPException(403, 'Only the creator, a Lead, or an Admin can remove attachments')
    attachment = db.scalar(select(MeetingAttachment).where(
        MeetingAttachment.id == attachment_id,
        MeetingAttachment.meeting_id == meeting.id,
    ).with_for_update())
    if attachment is None:
        raise HTTPException(404, 'Attachment not found')
    try:
        delete_private_file(attachment.storage_path)
    except Exception:
        logger.exception('Private meeting attachment removal failed')
        raise HTTPException(503, 'The attachment could not be removed from private storage') from None
    attachment_id_for_audit = attachment.id
    db.delete(attachment)
    _audit(db, user.id, 'mom_attachment_deleted', 'meeting_attachment', attachment_id_for_audit,
           request, {'meeting_id': str(meeting.id)})
    try:
        db.commit()
    except Exception:
        db.rollback()
        logger.exception('Could not remove meeting attachment metadata after storage deletion')
        raise HTTPException(500, 'Attachment metadata could not be removed') from None
    return None
