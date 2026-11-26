from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.api.dependencies import Principal, get_principal
from app.db.session import get_db
from app.models import AuditLog, LeavePolicy, LeaveRequest, NotificationRecord, Profile
from app.schemas.leave import Decision, LeaveType, PolicyUpdate, RequestCreate, RequestOut, Status

router = APIRouter(prefix='/leave', tags=['leave'])


def scope_filter(scope: str, user: Principal):
    if scope == 'mine':
        return LeaveRequest.employee_id == user.id
    if scope == 'team' and 'Lead' in user.roles:
        return LeaveRequest.team_id.in_(user.lead_team_ids)
    if scope == 'organization' and 'Admin' in user.roles:
        return True
    raise HTTPException(403, 'Scope not permitted')


def visible(row: LeaveRequest, user: Principal):
    return row.employee_id == user.id or ('Admin' in user.roles) or ('Lead' in user.roles and row.team_id in user.lead_team_ids)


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
    if data.team_id not in user.team_ids:
        raise HTTPException(403, 'Team membership required')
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
    row = LeaveRequest(employee_id=user.id, team_id=data.team_id, leave_type=data.leave_type, start_at=start, end_at=end, duration_days=Decimal(minutes) / Decimal(480), duration_minutes=minutes, reason=data.reason.strip(), supporting_information=data.supporting_information, status='pending', notice_minutes_at_submission=policy.minimum_notice_minutes)
    if not row.reason:
        raise HTTPException(422, 'Reason is required')
    db.add(row)
    db.commit()
    db.refresh(row)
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
    if 'Lead' not in user.roles or row.team_id not in user.lead_team_ids or row.employee_id == user.id:
        raise HTTPException(403, 'Responsible team lead required')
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
    if data.decision == 'approved':
        recipient_ids = db.scalars(select(Profile.id).where(Profile.is_active.is_(True))).all()
        db.add_all([
            NotificationRecord(
                user_id=recipient_id,
                event_type='leave_request_approved',
                title='Leave request approved',
                message='A leave request has been approved.',
                link_url='/leave',
            )
            for recipient_id in recipient_ids
        ])
    db.commit()
    db.refresh(row)
    return row
