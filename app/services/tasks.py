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
    TaskAssigneeRecord,
    TaskRecord,
    TaskUpdateRecord,
    UserAccount,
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
    account = db.get(UserAccount, user_id)
    if not profile or not profile.is_active or not account or not account.is_active:
        raise HTTPException(422, 'Choose an active workspace member as the task assignee')
    return profile


def _resolve_assignees(db: Session, requested_ids: list[str | UUID] | None,
                       legacy_id: str | UUID | None) -> list[Profile]:
    raw_ids = requested_ids or ([legacy_id] if legacy_id else [])
    if not raw_ids:
        raise HTTPException(422, 'Choose at least one task assignee')
    try:
        ids = [value if isinstance(value, UUID) else UUID(str(value)) for value in raw_ids]
    except (ValueError, TypeError):
        raise HTTPException(422, 'Choose valid task assignees') from None
    if len(ids) != len(set(ids)):
        raise HTTPException(422, 'A task assignee can only be listed once')
    return [_active_assignee(db, user_id) for user_id in ids]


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
    assignees: list[Profile],
    title: str,
    description: str,
    priority: str,
    start_date: date | None,
    due_date: date | None,
    is_hidden: bool,
    links: list[tuple[str, str]],
) -> tuple[TaskRecord, TaskUpdateRecord, list[TaskLinkRecord], list[NotificationRecord]]:
    primary_assignee = assignees[0]
    task = TaskRecord(
        title=title,
        description=description,
        assigned_by_id=creator.id,
        assigned_by_name=creator.name,
        assigned_to_id=primary_assignee.id,
        assigned_to_name=primary_assignee.name,
        priority=priority,
        status=TaskStatus.NEW.value,
        start_date=start_date,
        due_date=due_date,
        is_hidden=is_hidden,
    )
    db.add(task)
    db.flush()

    assignee_rows = [TaskAssigneeRecord(task_id=task.id, user_id=user.id) for user in assignees]
    db.add_all(assignee_rows)

    link_rows = [TaskLinkRecord(task_id=task.id, title=link_title, url=url) for link_title, url in links]
    db.add_all(link_rows)
    update = TaskUpdateRecord(
        task_id=task.id,
        user_id=creator.id,
        user_name=creator.name,
        update_type='COMMENT',
        comment=f"Task created and assigned to {', '.join(user.name for user in assignees)}.",
    )
    notifications = [
        NotificationRecord(
            user_id=assignee.id,
            event_type='task_assigned',
            title='New task assigned',
            message=f'{creator.name} assigned you a task: {task.title}.',
            link_url='/tasks',
        )
        for assignee in assignees
    ]
    db.add_all([update, *notifications])
    return task, update, link_rows, notifications


def _build_task_response(db: Session, task: TaskRecord, updates: list[TaskUpdateRecord], links: list[TaskLinkRecord]) -> Task:
    assignees = db.execute(
        select(Profile.id, Profile.name)
        .join(TaskAssigneeRecord, TaskAssigneeRecord.user_id == Profile.id)
        .where(TaskAssigneeRecord.task_id == task.id)
        .order_by(TaskAssigneeRecord.created_at, TaskAssigneeRecord.user_id)
    ).all()
    if not assignees:
        assignees = [(task.assigned_to_id, task.assigned_to_name)]
    elif task.assigned_to_id not in {user_id for user_id, _ in assignees}:
        assignees.append((task.assigned_to_id, task.assigned_to_name))
    assignees = sorted(assignees, key=lambda item: (item[0] != task.assigned_to_id, str(item[0])))
    assigned_ids = [str(user_id) for user_id, _ in assignees]
    assigned_names = [name for _, name in assignees]
    return Task(
        id=str(task.id),
        title=task.title,
        description=task.description or '',
        assigned_by_id=str(task.assigned_by_id),
        assigned_by_name=task.assigned_by_name,
        assigned_to_id=str(task.assigned_to_id),
        assigned_to_name=task.assigned_to_name,
        assigned_to_ids=assigned_ids,
        assigned_to_names=assigned_names,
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


def _task_response(db: Session, task: TaskRecord, update: TaskUpdateRecord, links: list[TaskLinkRecord]) -> Task:
    return _build_task_response(db, task, [update], links)


def _commit_and_notify(db: Session, notifications: list[NotificationRecord], assignees: list[Profile],
                       task: TaskRecord, due_date: date | None) -> None:
    assignees_by_id = {assignee.id: assignee for assignee in assignees}
    for notification in notifications:
        assignee = assignees_by_id.get(notification.user_id)
        if assignee is None:
            continue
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
    assignees = _resolve_assignees(db, data.assigned_to_ids, data.assigned_to_id)
    start_date = _parse_date(data.start_date, 'Start date')
    due_date = _parse_date(data.due_date, 'Due date')
    if start_date and due_date and due_date < start_date:
        raise HTTPException(422, 'Task due date cannot be before its start date')

    task, update, links, notifications = _create_task_rows(
        db,
        creator=creator,
        assignees=assignees,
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
        details={'assigned_to_id': str(assignees[0].id), 'assigned_to_ids': [str(user.id) for user in assignees]},
        ip_address=request.client.host if request.client else None,
    ))
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(task)
    db.refresh(update)
    for notification in notifications:
        db.refresh(notification)
    for link in links:
        db.refresh(link)
    response = _task_response(db, task, update, links)
    _commit_and_notify(db, notifications, assignees, task, due_date)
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
    assignees = _resolve_assignees(db, data.assigned_to_ids, data.assigned_to_id)
    start_date = data.start_date or datetime.now(timezone.utc).date()
    task, update, links, notifications = _create_task_rows(
        db,
        creator=creator,
        assignees=assignees,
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
    for notification in notifications:
        db.refresh(notification)
    for link in links:
        db.refresh(link)
    response = _task_response(db, task, update, links)
    _commit_and_notify(db, notifications, assignees, task, data.due_date)
    return response


def update_workspace_task(
    db: Session,
    task_id: UUID,
    data: TaskUpdateRequest,
    principal: Principal,
    request: Request,
) -> Task:
    """Allow a current assignee to edit task details, including reassignment."""
    actor = _active_creator(db, principal)
    task = db.scalar(select(TaskRecord).where(TaskRecord.id == task_id).with_for_update())
    if task is None:
        raise HTTPException(404, 'Task not found')

    assignment_rows = db.scalars(
        select(TaskAssigneeRecord)
        .where(TaskAssigneeRecord.task_id == task.id)
        .order_by(TaskAssigneeRecord.user_id)
        .with_for_update()
    ).all()
    current_assignee_ids = {row.user_id for row in assignment_rows}
    current_assignee_ids.add(task.assigned_to_id)
    if actor.id not in current_assignee_ids:
        raise HTTPException(403, 'Only a current task assignee can edit task details')

    fields = data.model_fields_set
    changed_details: list[str] = []
    newly_assigned: list[Profile] = []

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

    if 'assigned_to_ids' in fields or ('assigned_to_id' in fields and data.assigned_to_id is not None):
        assignees = _resolve_assignees(db, data.assigned_to_ids, data.assigned_to_id)
        new_ids = {user.id for user in assignees}
        if new_ids != current_assignee_ids:
            old_profiles = db.scalars(select(Profile).where(Profile.id.in_(current_assignee_ids))).all()
            old_names = ', '.join(profile.name for profile in old_profiles) or task.assigned_to_name
            new_names = ', '.join(profile.name for profile in assignees)
            changed_details.append(f'Assignees: {old_names} → {new_names}')
            newly_assigned = [profile for profile in assignees if profile.id not in current_assignee_ids]
            for row in assignment_rows:
                db.delete(row)
            db.add_all([TaskAssigneeRecord(task_id=task.id, user_id=user.id) for user in assignees])
            task.assigned_to_id = assignees[0].id
            task.assigned_to_name = assignees[0].name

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

    notifications: list[NotificationRecord] = []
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
        current_ids = new_ids if 'assigned_to_ids' in fields or ('assigned_to_id' in fields and data.assigned_to_id is not None) else current_assignee_ids
        for user_id in current_ids:
            is_newly_assigned = user_id in {profile.id for profile in newly_assigned}
            notifications.append(NotificationRecord(
                user_id=user_id,
                event_type='task_assigned' if is_newly_assigned else 'task_updated',
                title='Task assigned to you' if is_newly_assigned else f'Task updated: {task.title}',
                message=(
                    f'{actor.name} assigned "{task.title}" to you ({changes_summary}).'
                    if is_newly_assigned
                    else f'{actor.name} updated your task "{task.title}": {changes_summary}.'
                ),
                link_url='/tasks',
            ))
        db.add_all(notifications)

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
    response = _build_task_response(db, task, updates, links)
    if notifications:
        for notification in notifications:
            db.refresh(notification)
    if notifications and newly_assigned:
        assignment_notifications = [n for n in notifications if n.event_type == 'task_assigned']
        _commit_and_notify(db, assignment_notifications, newly_assigned, task, task.due_date)
    return response


def _assignee_ids(db: Session, task: TaskRecord) -> set[UUID]:
    ids = set(db.scalars(
        select(TaskAssigneeRecord.user_id).where(TaskAssigneeRecord.task_id == task.id)
    ).all())
    ids.add(task.assigned_to_id)
    return ids


def _task_visible(db: Session, task: TaskRecord, principal: Principal) -> bool:
    if not task.is_hidden or {'Lead', 'Admin'} & principal.roles or task.assigned_by_id == principal.id:
        return True
    return principal.id in _assignee_ids(db, task)


def _task_detail_response(db: Session, task: TaskRecord) -> Task:
    links = list(db.scalars(select(TaskLinkRecord).where(TaskLinkRecord.task_id == task.id)).all())
    updates = list(db.scalars(
        select(TaskUpdateRecord)
        .where(TaskUpdateRecord.task_id == task.id)
        .order_by(TaskUpdateRecord.created_at, TaskUpdateRecord.id)
    ).all())
    return _build_task_response(db, task, updates, links)


def list_workspace_tasks(db: Session, principal: Principal, view: str = 'all', status: str | None = None) -> list[Task]:
    statement = select(TaskRecord)
    if not ({'Lead', 'Admin'} & principal.roles):
        assigned_to_user = select(TaskAssigneeRecord.id).where(
            TaskAssigneeRecord.task_id == TaskRecord.id,
            TaskAssigneeRecord.user_id == principal.id,
        ).exists()
        statement = statement.where(
            (TaskRecord.is_hidden.is_(False))
            | (TaskRecord.assigned_by_id == principal.id)
            | assigned_to_user
        )
    rows = db.scalars(statement.order_by(TaskRecord.created_at.desc(), TaskRecord.id.desc())).all()
    today = datetime.now(timezone.utc).date()
    result: list[Task] = []
    for row in rows:
        if status and row.status.casefold() != status.casefold():
            continue
        if view == 'new' and row.status != TaskStatus.NEW.value:
            continue
        if view == 'open' and row.status not in {TaskStatus.NEW.value, TaskStatus.IN_PROGRESS.value, TaskStatus.BLOCKED.value}:
            continue
        if view == 'completed' and row.status != TaskStatus.DONE.value:
            continue
        if view == 'my_tasks' and principal.id not in _assignee_ids(db, row):
            continue
        if view in {'due_soon', 'overdue'}:
            if row.status == TaskStatus.DONE.value or row.due_date is None:
                continue
            days = (row.due_date - today).days
            if (view == 'due_soon' and not 0 <= days <= 2) or (view == 'overdue' and days >= 0):
                continue
        result.append(_task_detail_response(db, row))
    return result


def get_workspace_task(db: Session, task_id: UUID, principal: Principal) -> Task | None:
    task = db.get(TaskRecord, task_id)
    if task is None or not _task_visible(db, task, principal):
        return None
    return _task_detail_response(db, task)


def _can_change_task(db: Session, task: TaskRecord, principal: Principal) -> bool:
    return principal.id in _assignee_ids(db, task)


def update_workspace_task_status(db: Session, task_id: UUID, data, principal: Principal) -> Task:
    task = db.scalar(select(TaskRecord).where(TaskRecord.id == task_id).with_for_update())
    if task is None or not _task_visible(db, task, principal):
        raise HTTPException(404, 'Task not found or access restricted')
    if not _can_change_task(db, task, principal):
        raise HTTPException(403, 'You cannot change this task\'s status')

    old_status = task.status
    task.status = data.status.value
    task.updated_at = datetime.now(timezone.utc)
    if data.status == TaskStatus.BLOCKED:
        task.blocker_reason = data.blocker_reason
    elif data.status == TaskStatus.DONE:
        task.completion_note = data.completion_note
        task.completion_result = data.completion_result
        task.completed_at = datetime.now(timezone.utc)
        task.blocker_reason = None
    else:
        task.blocker_reason = None
    db.add(TaskUpdateRecord(
        task_id=task.id,
        user_id=principal.id,
        user_name=principal.name,
        update_type='STATUS_CHANGE',
        old_status=old_status,
        new_status=task.status,
        comment=f'Status changed from {old_status} to {task.status}' + (
            f': {data.completion_note}' if data.completion_note else ''
        ),
    ))
    db.commit()
    return _task_detail_response(db, task)


def add_workspace_task_comment(db: Session, task_id: UUID, comment: str, principal: Principal) -> TaskUpdate:
    task = db.scalar(select(TaskRecord).where(TaskRecord.id == task_id).with_for_update())
    if task is None or not _task_visible(db, task, principal):
        raise HTTPException(404, 'Task not found or access restricted')
    if not _can_change_task(db, task, principal):
        raise HTTPException(403, 'You cannot comment on this task')
    update = TaskUpdateRecord(
        task_id=task.id,
        user_id=principal.id,
        user_name=principal.name,
        update_type='COMMENT',
        comment=comment,
    )
    task.updated_at = datetime.now(timezone.utc)
    db.add(update)
    db.commit()
    db.refresh(update)
    return TaskUpdate(
        id=str(update.id), task_id=str(task.id), user_id=str(update.user_id),
        user_name=update.user_name, update_type=update.update_type,
        comment=update.comment, created_at=update.created_at,
    )
