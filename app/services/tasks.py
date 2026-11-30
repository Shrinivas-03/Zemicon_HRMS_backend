from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlparse
from uuid import UUID

from fastapi import HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies import Principal
from app.models import (
    ActionPoint,
    AuditLog,
    Meeting,
    NotificationRecord,
    Profile,
    TaskLinkRecord,
    TaskRecord,
    TaskUpdateRecord,
    TeamMembership,
)
from app.schemas.meetings import ActionPointTaskCreate
from app.schemas.tasks import Task, TaskCreateRequest, TaskLink, TaskPriority, TaskStatus, TaskUpdate
from app.services.email import send_task_assignment_email

logger = logging.getLogger(__name__)


def _enforce_task_creation_limit(db: Session, principal: Principal) -> None:
    since = datetime.now(timezone.utc) - timedelta(hours=1)
    created_count = db.scalar(
        select(func.count(AuditLog.id)).where(
            AuditLog.actor_id == principal.id,
            AuditLog.action.in_(("task_created", "mom_action_point_task_created")),
            AuditLog.created_at >= since,
        )
    ) or 0
    if created_count >= 20:
        raise HTTPException(429, "Task creation limit reached. Try again later.")


def _ensure_assignee_scope(db: Session, principal: Principal, assignee: Profile) -> None:
    if "Admin" in principal.roles or assignee.id == principal.id:
        return

    if "Lead" in principal.roles and principal.lead_team_ids:
        is_team_member = db.scalar(
            select(TeamMembership.user_id).where(
                TeamMembership.user_id == assignee.id,
                TeamMembership.team_id.in_(principal.lead_team_ids),
            ).limit(1)
        )
        if is_team_member:
            return

    raise HTTPException(403, "You can assign tasks only to yourself or members of your teams")


def _active_creator(db: Session, principal: Principal) -> Profile:
    profile = db.get(Profile, principal.id)
    if not profile or not profile.is_active:
        raise HTTPException(403, 'Active workspace profile required')
    return profile


def _active_assignee(db: Session, user_id: UUID) -> Profile:
    profile = db.get(Profile, user_id)
    if not profile or not profile.is_active:
        raise HTTPException(422, 'Choose an active workspace member as the task assignee')
    return profile


def _parse_date(value: str | None, field: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(422, f'{field} must be a valid ISO date') from None


def _parse_links(raw_links: list[dict] | None) -> list[tuple[str, str]]:
    links: list[tuple[str, str]] = []
    for item in raw_links or []:
        if not isinstance(item, dict):
            continue
        title = str(item.get('title') or 'Link').strip()[:300]
        url = str(item.get('url') or '').strip()
        parsed = urlparse(url)
        if parsed.scheme in {'http', 'https'} and parsed.netloc:
            links.append((title or 'Link', url))
    return links


def _create_task_rows(
    db: Session,
    *,
    creator: Profile,
    assignee: Profile,
    title: str,
    description: str,
    priority: str,
    start_date: date | None,
    due_date: date | None,
    is_hidden: bool,
    links: list[tuple[str, str]],
) -> tuple[TaskRecord, TaskUpdateRecord, list[TaskLinkRecord], NotificationRecord]:
    task = TaskRecord(
        title=title,
        description=description,
        assigned_by_id=creator.id,
        assigned_by_name=creator.name,
        assigned_to_id=assignee.id,
        assigned_to_name=assignee.name,
        priority=priority,
        status=TaskStatus.NEW.value,
        start_date=start_date,
        due_date=due_date,
        is_hidden=is_hidden,
    )
    db.add(task)
    db.flush()

    link_rows = [TaskLinkRecord(task_id=task.id, title=link_title, url=url) for link_title, url in links]
    db.add_all(link_rows)
    update = TaskUpdateRecord(
        task_id=task.id,
        user_id=creator.id,
        user_name=creator.name,
        update_type='COMMENT',
        comment=f'Task created and assigned to {assignee.name}.',
    )
    notification = NotificationRecord(
        user_id=assignee.id,
        event_type='task_assigned',
        title='New task assigned',
        message=f'{creator.name} assigned you a task: {task.title}.',
        link_url='/tasks',
    )
    db.add_all([update, notification])
    return task, update, link_rows, notification


def _task_response(task: TaskRecord, update: TaskUpdateRecord, links: list[TaskLinkRecord]) -> Task:
    return Task(
        id=str(task.id),
        title=task.title,
        description=task.description or '',
        assigned_by_id=str(task.assigned_by_id),
        assigned_by_name=task.assigned_by_name,
        assigned_to_id=str(task.assigned_to_id),
        assigned_to_name=task.assigned_to_name,
        priority=TaskPriority(task.priority),
        status=TaskStatus(task.status),
        start_date=task.start_date.isoformat() if task.start_date else None,
        due_date=task.due_date.isoformat() if task.due_date else None,
        is_hidden=task.is_hidden,
        links=[TaskLink(id=str(link.id), title=link.title, url=link.url, created_at=link.created_at) for link in links],
        updates=[TaskUpdate(
            id=str(update.id), task_id=str(task.id), user_id=str(update.user_id),
            user_name=update.user_name, update_type=update.update_type,
            comment=update.comment, created_at=update.created_at,
        )],
        created_at=task.created_at,
        updated_at=task.updated_at,
    )


def _commit_and_notify(db: Session, notification: NotificationRecord, assignee: Profile,
                       task: TaskRecord, due_date: date | None) -> None:
    try:
        send_task_assignment_email(
            recipient=assignee.email,
            full_name=assignee.name,
            task_title=task.title,
            due_date=due_date.isoformat() if due_date else 'not specified',
        )
        notification.email_sent = True
    except Exception:
        logger.exception('Task assignment email delivery failed')
        notification.email_error = 'Task assignment email delivery failed'
    try:
        db.commit()
    except Exception:
        db.rollback()
        logger.exception('Could not record task assignment email delivery status')


def create_workspace_task(db: Session, data: TaskCreateRequest, principal: Principal,
                          request: Request) -> Task:
    if not ({'Lead', 'Admin'} & principal.roles):
        raise HTTPException(403, 'Lead or Admin role required')
    if not data.title.strip():
        raise HTTPException(400, 'Title cannot be empty')
    _enforce_task_creation_limit(db, principal)
    creator = _active_creator(db, principal)
    try:
        assignee_id = UUID(data.assigned_to_id)
    except ValueError:
        raise HTTPException(422, 'Choose a valid task assignee') from None
    assignee = _active_assignee(db, assignee_id)
    _ensure_assignee_scope(db, principal, assignee)
    start_date = _parse_date(data.start_date, 'Start date')
    due_date = _parse_date(data.due_date, 'Due date')
    if start_date and due_date and due_date < start_date:
        raise HTTPException(422, 'Task due date cannot be before its start date')

    task, update, links, notification = _create_task_rows(
        db,
        creator=creator,
        assignee=assignee,
        title=data.title.strip(),
        description=(data.description or '').strip(),
        priority=data.priority.value,
        start_date=start_date,
        due_date=due_date,
        is_hidden=data.is_hidden,
        links=_parse_links(data.links),
    )
    db.add(AuditLog(
        actor_id=creator.id, action='task_created', record_type='task', record_id=str(task.id),
        details={'assigned_to_id': str(assignee.id)},
        ip_address=request.client.host if request.client else None,
    ))
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(task)
    db.refresh(update)
    db.refresh(notification)
    for link in links:
        db.refresh(link)
    response = _task_response(task, update, links)
    _commit_and_notify(db, notification, assignee, task, due_date)
    return response


def create_task_from_action_point(
    db: Session,
    action_point_id: UUID,
    data: ActionPointTaskCreate,
    principal: Principal,
    request: Request,
) -> Task:
    if not ({'Lead', 'Admin'} & principal.roles):
        raise HTTPException(403, 'Lead or Admin role required')

    _enforce_task_creation_limit(db, principal)

    point = db.scalar(select(ActionPoint).where(ActionPoint.id == action_point_id).with_for_update())
    if point is None:
        raise HTTPException(404, 'Action point not found')
    meeting = db.scalar(select(Meeting).where(Meeting.id == point.meeting_id).with_for_update())
    if meeting is None:
        raise HTTPException(404, 'Action point not found')
    if point.created_task_id is not None:
        raise HTTPException(409, 'A task has already been created for this action point')

    creator = _active_creator(db, principal)
    assignee = _active_assignee(db, data.assigned_to_id)
    _ensure_assignee_scope(db, principal, assignee)
    start_date = data.start_date or datetime.now(timezone.utc).date()
    task, update, links, notification = _create_task_rows(
        db,
        creator=creator,
        assignee=assignee,
        title=data.title.strip(),
        description=data.description.strip(),
        priority=data.priority,
        start_date=start_date,
        due_date=data.due_date,
        is_hidden=data.is_hidden,
        links=[(link.title, str(link.url)) for link in data.links],
    )
    point.created_task_id = task.id
    now = datetime.now(timezone.utc)
    db.add_all([
        AuditLog(
            actor_id=creator.id, action='mom_action_point_task_created', record_type='task',
            record_id=str(task.id), details={'action_point_id': str(point.id), 'meeting_id': str(meeting.id)},
            ip_address=request.client.host if request.client else None,
        ),
        AuditLog(
            actor_id=creator.id, action='mom_action_point_task_linked', record_type='action_point',
            record_id=str(point.id), details={'task_id': str(task.id)},
            ip_address=request.client.host if request.client else None,
        ),
    ])
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(task)
    db.refresh(update)
    db.refresh(notification)
    for link in links:
        db.refresh(link)
    response = _task_response(task, update, links)
    _commit_and_notify(db, notification, assignee, task, data.due_date)
    return response
