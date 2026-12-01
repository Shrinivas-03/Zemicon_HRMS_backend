from datetime import datetime, timezone
from decimal import Decimal
import logging
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, true
from sqlalchemy.orm import Session
from app.api.dependencies import Principal, get_principal
from app.core.config import get_settings
from app.db.session import get_db
from app.models import AuditLog, LeavePolicy, LeaveRequest, NotificationRecord, Profile, Role, UserRole
from app.schemas.leave import Decision, LeaveType, PolicyUpdate, RequestCreate, RequestOut, Status
from app.services.email import send_leave_application_lead_email

router = APIRouter(prefix='/leave', tags=['leave'])
logger = logging.getLogger(__name__)

_LEAVE_TYPE_LABELS = {
    'casual': 'Casual Leave',
    'sick': 'Sick Leave',
    'emergency': 'Emergency Leave',
    'half_day': 'Half-Day Leave',
}


def _notify_leads_of_leave_request(row: LeaveRequest, requester: Principal, db: Session) -> None:
    """Send an email notification to active Leads only when an employee applies for leave (not WFH)."""
    if row.leave_type == 'wfh':
        return

    leads = db.scalars(
        select(Profile)
        .join(UserRole, UserRole.user_id == Profile.id)
        .join(Role, Role.id == UserRole.role_id)
        .where(
            Profile.is_active.is_(True),
            Profile.id != requester.id,
            func.lower(Role.name) == 'lead',
        )
        .distinct()
        .order_by(Profile.id)
    ).all()
    if not leads:
        return

    try:
        tz = ZoneInfo(get_settings().app_timezone)
    except Exception:
        tz = timezone.utc
    start_at = row.start_at if row.start_at.tzinfo else row.start_at.replace(tzinfo=timezone.utc)
    end_at = row.end_at if row.end_at.tzinfo else row.end_at.replace(tzinfo=timezone.utc)
    start_date = start_at.astimezone(tz).date().isoformat()
    end_date = end_at.astimezone(tz).date().isoformat()
    employee = db.get(Profile, requester.id)
    employee_name = employee.name if employee else (requester.name or 'Employee')
    employee_email = employee.email if employee else requester.email
    leave_type_label = _LEAVE_TYPE_LABELS.get(row.leave_type, row.leave_type.replace('_', ' ').title())

    for lead in leads:
        try:
            send_leave_application_lead_email(
                recipient=lead.email,
                lead_name=lead.name,
                employee_name=employee_name,
                employee_email=employee_email,
                leave_type_label=leave_type_label,
                start_date=start_date,
                end_date=end_date,
                reason=row.reason,
            )
        except Exception:
            logger.exception('Leave request email delivery to Lead %s failed', lead.email)


def scope_filter(scope: str, user: Principal):
    if scope == 'mine':
        return LeaveRequest.employee_id == user.id
    if scope in {'team', 'organization'} and ({'Lead', 'Admin'} & user.roles):
        return true()
    raise HTTPException(403, 'Scope not permitted')


def visible(row: LeaveRequest, user: Principal):
    return row.employee_id == user.id or bool({'Admin', 'Lead'} & user.roles)


def _leave_decision_notifications(row: LeaveRequest, db: Session) -> list[NotificationRecord]:
    decision = row.status
    decision_label = 'approved' if decision == 'approved' else 'rejected'
    try:
        tz = ZoneInfo(get_settings().app_timezone)
    except Exception:
        tz = timezone.utc
    start_at = row.start_at if row.start_at.tzinfo else row.start_at.replace(tzinfo=timezone.utc)
    end_at = row.end_at if row.end_at.tzinfo else row.end_at.replace(tzinfo=timezone.utc)
    start_date = start_at.astimezone(tz).date().isoformat()
    end_date = end_at.astimezone(tz).date().isoformat()
    employee = db.get(Profile, row.employee_id)
    request_type = 'work-from-home' if row.leave_type == 'wfh' else 'leave'

    notifications = [NotificationRecord(
        user_id=row.employee_id,
        event_type=f'leave_request_{decision}',
        title=f'{request_type.title()} request {decision_label}',
        message=f'Your {request_type} request from {start_date} to {end_date} was {decision_label}.',
        link_url='/leave',
    )]

    if decision == 'approved':
        coworker_ids = db.scalars(
            select(Profile.id)
            .join(UserRole, UserRole.user_id == Profile.id)
            .join(Role, Role.id == UserRole.role_id)
            .where(
                Profile.is_active.is_(True),
                Profile.id != row.employee_id,
                func.lower(Role.name) == 'employee',
            )
            .distinct()
            .order_by(Profile.id)
        ).all()
        employee_name = employee.name if employee else 'A teammate'
        is_wfh = row.leave_type == 'wfh'
        if is_wfh:
            coworker_message = f'{employee_name} will work remotely from {start_date} to {end_date}.'
        else:
            coworker_message = f'{employee_name} will be away from work from {start_date} to {end_date}.'
        notifications.extend(
            NotificationRecord(
                user_id=coworker_id,
                event_type='wfh_approved' if is_wfh else 'leave_approved',
                title='Workspace work-from-home update' if is_wfh else 'Workspace leave update',
                message=coworker_message,
                link_url='/leave',
            )
            for coworker_id in coworker_ids
        )

    return notifications


@router.get('/policies')
def policies(user: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    rows = db.scalars(select(LeavePolicy)).all()
    return [{'leave_type': p.leave_type, 'minimum_notice_minutes': p.minimum_notice_minutes} for p in rows]


@router.patch('/policies/{leave_type}')
def change_policy(leave_type: LeaveType, data: PolicyUpdate, user: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    if 'Admin' not in user.roles:
        raise HTTPException(403, 'Admin role required')
    policy = db.scalar(select(LeavePolicy).where(LeavePolicy.leave_type == leave_type).with_for_update())
    if policy is None:
        raise HTTPException(404, 'Policy not found')
    previous = policy.minimum_notice_minutes
    policy.minimum_notice_minutes = data.minimum_notice_minutes
    db.add(AuditLog(actor_id=user.id, action='policy_updated', record_type='leave_policy', record_id=str(policy.id), details={'previous_notice_minutes': previous, 'new_notice_minutes': data.minimum_notice_minutes}))
    db.commit()
    return {'leave_type': policy.leave_type, 'minimum_notice_minutes': policy.minimum_notice_minutes}


@router.post('/requests', response_model=RequestOut, status_code=201)
def create_request(data: RequestCreate, user: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    start, end = data.start_at.astimezone(timezone.utc), data.end_at.astimezone(timezone.utc)
    elapsed_minutes = (end - start).total_seconds() / 60
    if elapsed_minutes < 1 or elapsed_minutes != int(elapsed_minutes):
        raise HTTPException(422, 'Duration must be a positive whole number of minutes')
    calendar_days = (data.end_at.date() - data.start_at.date()).days + 1
    if data.leave_type == 'half_day':
        if calendar_days != 1:
            raise HTTPException(422, 'Half-day requests must start and end on the same date')
        minutes = 240
    elif data.leave_type == 'wfh' and calendar_days == 1:
        minutes = int(elapsed_minutes)
    else:
        minutes = calendar_days * 480
    policy = db.scalar(select(LeavePolicy).where(LeavePolicy.leave_type == data.leave_type))
    if not policy:
        raise HTTPException(422, 'No active leave policy')
    now = datetime.now(timezone.utc)
    if policy.minimum_notice_minutes and (start - now).total_seconds() < policy.minimum_notice_minutes * 60:
        raise HTTPException(422, 'Minimum advance notice not met')
    row = LeaveRequest(employee_id=user.id, team_id=None, leave_type=data.leave_type, start_at=start, end_at=end, duration_days=Decimal(minutes) / Decimal(480), duration_minutes=minutes, reason=data.reason.strip(), supporting_information=data.supporting_information, status='pending', notice_minutes_at_submission=policy.minimum_notice_minutes)
    if not row.reason:
        raise HTTPException(422, 'Reason is required')
    db.add(row)
    db.commit()
    db.refresh(row)
    _notify_leads_of_leave_request(row, user, db)
    return row


@router.get('/requests', response_model=list[RequestOut])
def list_requests(scope: Literal['mine', 'team', 'organization'] = 'mine', status: Status | None = None, leave_type: LeaveType | None = None, employee_id: UUID | None = None, start_at: datetime | None = None, end_at: datetime | None = None, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0), user: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    query = select(LeaveRequest).where(scope_filter(scope, user))
    if status: query = query.where(LeaveRequest.status == status)
    if leave_type: query = query.where(LeaveRequest.leave_type == leave_type)
    if employee_id: query = query.where(LeaveRequest.employee_id == employee_id)
    if start_at: query = query.where(LeaveRequest.end_at >= start_at)
    if end_at: query = query.where(LeaveRequest.start_at <= end_at)
    return db.scalars(query.order_by(LeaveRequest.created_at.desc(), LeaveRequest.id).offset(offset).limit(limit)).all()


@router.get('/summary')
def summary(scope: Literal['mine', 'team', 'organization'] = 'mine', user: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    condition = scope_filter(scope, user)
    rows = db.execute(select(LeaveRequest.status, func.count()).where(condition).group_by(LeaveRequest.status)).all()
    counts = dict(rows)
    now = datetime.now(timezone.utc)
    current = db.scalar(select(func.count(func.distinct(LeaveRequest.employee_id))).where(condition, LeaveRequest.status == 'approved', LeaveRequest.start_at <= now, LeaveRequest.end_at > now))
    return {'total_requests': sum(counts.values()), 'pending_requests': counts.get('pending', 0), 'approved_requests': counts.get('approved', 0), 'rejected_requests': counts.get('rejected', 0), 'employees_currently_on_leave_or_wfh': current, 'remaining_leave_balance': None}


@router.get('/requests/{request_id}', response_model=RequestOut)
def get_request(request_id: UUID, user: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    row = db.get(LeaveRequest, request_id)
    if not row or not visible(row, user):
        raise HTTPException(404, 'Request not found')
    return row


@router.patch('/requests/{request_id}/decision', response_model=RequestOut)
def decide(request_id: UUID, data: Decision, user: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    row = db.scalar(select(LeaveRequest).where(LeaveRequest.id == request_id).with_for_update())
    if not row:
        raise HTTPException(404, 'Request not found')
    if 'Lead' not in user.roles or row.employee_id == user.id:
        raise HTTPException(403, 'Lead access to another employee request required')
    if row.status != 'pending':
        raise HTTPException(409, 'Request has already been decided')
    reason = data.reason.strip()
    if not reason:
        raise HTTPException(422, 'Decision reason is required')
    row.status = data.decision
    row.approved_by = user.id
    row.decision_reason = reason
    row.decided_at = datetime.now(timezone.utc)
    db.add(AuditLog(actor_id=user.id, action='leave_decided', record_type='leave_request', record_id=str(row.id), details={'decision': data.decision, 'reason': reason}))
    db.add_all(_leave_decision_notifications(row, db))
    db.commit()
    db.refresh(row)
    return row
