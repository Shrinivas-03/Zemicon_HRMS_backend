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
)
from app.schemas.meetings import ActionPointTaskCreate
from app.schemas.tasks import Task, TaskCreateRequest, TaskLink, TaskPriority, TaskStatus, TaskUpdate, TaskUpdateRequest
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


def _build_task_response(task: TaskRecord, updates: list[TaskUpdateRecord], links: list[TaskLinkRecord]) -> Task:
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
        blocker_reason=task.blocker_reason,
        completion_note=task.completion_note,
        completion_result=task.completion_result,
        completed_at=task.completed_at,
        links=[TaskLink(id=str(link.id), title=link.title, url=link.url, created_at=link.created_at) for link in links],
        updates=[
            TaskUpdate(
                id=str(u.id),
                task_id=str(task.id),
                user_id=str(u.user_id),
                user_name=u.user_name,
                update_type=u.update_type,
                comment=u.comment,
                old_status=TaskStatus(u.old_status) if u.old_status else None,
                new_status=TaskStatus(u.new_status) if u.new_status else None,
                created_at=u.created_at,
            )
            for u in updates
        ],
        created_at=task.created_at,
        updated_at=task.updated_at,
    )


def _task_response(task: TaskRecord, update: TaskUpdateRecord, links: list[TaskLinkRecord]) -> Task:
    return _build_task_response(task, [update], links)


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


def update_workspace_task(
    db: Session,
    task_id: UUID,
    data: TaskUpdateRequest,
    principal: Principal,
    request: Request,
) -> Task:
    """Allow Leads and Admins to edit task details, assignee, priority, schedule, or visibility."""
    if not ({'Lead', 'Admin'} & principal.roles):
        raise HTTPException(403, 'Lead or Admin role required')

    actor = _active_creator(db, principal)
    task = db.get(TaskRecord, task_id)
    if task is None:
        raise HTTPException(404, 'Task not found')

    fields = data.model_fields_set
    changed_details: list[str] = []
    previous_assignee_id = task.assigned_to_id
    reassigned_to: Profile | None = None

    if 'title' in fields:
        if data.title is None or not data.title.strip():
            raise HTTPException(400, 'Title cannot be empty')
        cleaned_title = data.title.strip()
        if cleaned_title != task.title:
            changed_details.append(f'Title: "{task.title}" → "{cleaned_title}"')
            task.title = cleaned_title

    if 'description' in fields:
        cleaned_desc = (data.description or '').strip()
        if cleaned_desc != (task.description or ''):
            changed_details.append('Description updated')
            task.description = cleaned_desc

    if 'assigned_to_id' in fields and data.assigned_to_id is not None:
        try:
            assignee_uuid = UUID(data.assigned_to_id)
        except ValueError:
            raise HTTPException(422, 'Choose a valid task assignee') from None
        assignee = _active_assignee(db, assignee_uuid)
        if assignee.id != task.assigned_to_id:
            changed_details.append(f'Assignee: {task.assigned_to_name} → {assignee.name}')
            task.assigned_to_id = assignee.id
            task.assigned_to_name = assignee.name
            reassigned_to = assignee

    if 'priority' in fields and data.priority is not None:
        if data.priority.value != task.priority:
            changed_details.append(f'Priority: {task.priority} → {data.priority.value}')
            task.priority = data.priority.value

    if 'start_date' in fields:
        parsed_start = _parse_date(data.start_date, 'Start date')
        if parsed_start != task.start_date:
            old_start = task.start_date.isoformat() if task.start_date else 'none'
            new_start = parsed_start.isoformat() if parsed_start else 'none'
            changed_details.append(f'Start date: {old_start} → {new_start}')
            task.start_date = parsed_start

    if 'due_date' in fields:
        parsed_due = _parse_date(data.due_date, 'Due date')
        if parsed_due != task.due_date:
            old_due = task.due_date.isoformat() if task.due_date else 'none'
            new_due = parsed_due.isoformat() if parsed_due else 'none'
            changed_details.append(f'Due date: {old_due} → {new_due}')
            task.due_date = parsed_due

    if task.start_date and task.due_date and task.due_date < task.start_date:
        raise HTTPException(422, 'Task due date cannot be before its start date')

    if 'is_hidden' in fields and data.is_hidden is not None:
        if data.is_hidden != task.is_hidden:
            old_vis = 'Restricted' if task.is_hidden else 'Public'
            new_vis = 'Restricted' if data.is_hidden else 'Public'
            changed_details.append(f'Visibility: {old_vis} → {new_vis}')
            task.is_hidden = data.is_hidden

    notification: NotificationRecord | None = None
    if changed_details:
        changes_summary = '; '.join(changed_details)
        task.updated_at = datetime.now(timezone.utc)
        db.add(
            TaskUpdateRecord(
                task_id=task.id,
                user_id=actor.id,
                user_name=actor.name,
                update_type='COMMENT',
                comment=f'Task updated by {actor.name}: {changes_summary}.',
            )
        )
        db.add(
            AuditLog(
                actor_id=actor.id,
                action='task_updated',
                record_type='task',
                record_id=str(task.id),
                details={'changed': changed_details},
                ip_address=request.client.host if request.client else None,
            )
        )
        is_reassigned = reassigned_to is not None and reassigned_to.id != previous_assignee_id
        notification = NotificationRecord(
            user_id=task.assigned_to_id,
            event_type='task_assigned' if is_reassigned else 'task_updated',
            title='Task assigned to you' if is_reassigned else f'Task updated: {task.title}',
            message=(
                f'{actor.name} assigned "{task.title}" to you ({changes_summary}).'
                if is_reassigned
                else f'{actor.name} updated your task "{task.title}": {changes_summary}.'
            ),
            link_url='/tasks',
        )
        db.add(notification)

        try:
            db.commit()
        except Exception:
            db.rollback()
            raise
        db.refresh(task)

    links = list(db.scalars(select(TaskLinkRecord).where(TaskLinkRecord.task_id == task.id)).all())
    updates = list(
        db.scalars(
            select(TaskUpdateRecord)
            .where(TaskUpdateRecord.task_id == task.id)
            .order_by(TaskUpdateRecord.created_at)
        ).all()
    )
    response = _build_task_response(task, updates, links)
    if notification is not None and reassigned_to is not None:
        db.refresh(notification)
        _commit_and_notify(db, notification, reassigned_to, task, task.due_date)
    return response
