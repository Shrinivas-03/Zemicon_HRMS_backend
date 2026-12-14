from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
import secrets
from typing import Literal
from urllib.parse import urlencode
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import AliasChoices, BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, aliased

from app.api.dependencies import Principal, get_principal
from app.core.config import get_settings
from app.core.security import hash_password, token_digest
from app.db.session import get_db
from app.models import AuditLog, Invitation, Profile, Role, Team, TeamMembership, UserAccount, UserRole
from app.services.attendance_exclusions import is_attendance_enabled
from app.services.email import send_invitation_email

router = APIRouter(tags=['access management'])
logger = logging.getLogger(__name__)


class InviteCreate(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra='forbid')
    full_name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    employee_code: str = Field(min_length=1, max_length=100)
    department: str | None = Field(default=None, max_length=200)
    # Accepted for older clients; new invitations are always created without a team.
    team_id: UUID | None = None
    intended_role: Literal['employee', 'lead'] = Field(
        default='employee', validation_alias=AliasChoices('intended_role', 'role'),
    )
    expires_in_days: int = Field(default=7, ge=1, le=30)

    @field_validator('full_name', 'employee_code', 'department', mode='before')
    @classmethod
    def strip_text_fields(cls, value):
        if value is None:
            return None
        return str(value).strip()

    @field_validator('email', mode='before')
    @classmethod
    def normalize_email(cls, value):
        return str(value).strip().casefold() if value is not None else value


class ProfilePatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    full_name: str | None = Field(default=None, min_length=2, max_length=200)
    employee_code: str | None = Field(default=None, min_length=1, max_length=100)
    department: str | None = Field(default=None, max_length=200)


class RolePatch(BaseModel):
    roles: set[Literal['admin', 'lead', 'employee']]


class SessionEvent(BaseModel):
    event: Literal['session_started', 'session_ended']


class InvitationToken(BaseModel):
    token: str = Field(min_length=32, max_length=200)


class InvitationAcceptance(InvitationToken):
    password: str = Field(min_length=12, max_length=128)


class InviteOut(BaseModel):
    id: UUID
    email: str
    full_name: str | None
    employee_code: str | None
    intended_role: str
    team_id: UUID | None
    team_name: str | None
    invited_by: UUID
    invited_by_name: str | None
    status: str
    expires_at: datetime
    accepted_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime | None


class InvitationPage(BaseModel):
    items: list[InviteOut]
    total: int
    limit: int
    offset: int


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _send_invitation(invite: Invitation, team: Team | None, raw_token: str) -> None:
    settings = get_settings()
    query = urlencode({'invitation': str(invite.id), 'token': raw_token})
    accept_url = f'{settings.frontend_origin.rstrip("/")}/accept-invite?{query}'
    expires_at = _as_utc(invite.expires_at)
    try:
        send_invitation_email(
            recipient=invite.email,
            full_name=invite.full_name or invite.email,
            role=invite.role,
            team_name=team.name if team else None,
            expires_at=expires_at.strftime('%d %b %Y %H:%M UTC'),
            accept_url=accept_url,
        )
    except Exception as exc:
        logger.exception('Invitation email delivery failed')
        detail = (
            f'The invitation could not be emailed: {exc}'
            if isinstance(exc, RuntimeError)
            else 'The invitation could not be emailed. Check the Zoho Mail SMTP host, port, credentials, and sender mailbox, then resend it.'
        )
        raise HTTPException(502, detail) from exc


def _audit(db: Session, actor_id: UUID, action: str, entity: str, entity_id: str | None,
           details: dict | None = None, request: Request | None = None) -> None:
    ip = request.client.host if request and request.client else None
    db.add(AuditLog(actor_id=actor_id, action=action, record_type=entity,
                    record_id=entity_id, details=details, ip_address=ip))


def _enforce_rate_limit(db: Session, actor_id: UUID, action: str, maximum: int, window: timedelta) -> None:
    now = datetime.now(timezone.utc)
    since = now - window
    count = db.scalar(select(func.count(AuditLog.id)).where(
        AuditLog.actor_id == actor_id, AuditLog.action == action, AuditLog.created_at >= since,
    )) or 0
    if count >= maximum:
        raise HTTPException(429, 'Too many requests; try again later', headers={'Retry-After': str(max(1, int(window.total_seconds())))})


def _role_ids(db: Session, names: set[str]) -> dict[str, UUID]:
    rows = db.scalars(select(Role).where(func.lower(Role.name).in_(names))).all()
    result = {row.name.casefold(): row.id for row in rows}
    if set(result) != names:
        raise HTTPException(503, 'Role records are not initialized; apply database migrations')
    return result


def _profile_roles(db: Session, user_id: UUID) -> set[str]:
    return {r.name.casefold() for r in db.scalars(
        select(Role).join(UserRole, UserRole.role_id == Role.id).where(UserRole.user_id == user_id)
    ).all()}


def _active_admin_count(db: Session) -> int:
    return db.scalar(
        select(func.count(func.distinct(Profile.id)))
        .join(UserRole, UserRole.user_id == Profile.id)
        .join(Role, Role.id == UserRole.role_id)
        .join(UserAccount, UserAccount.id == Profile.id)
        .where(Profile.is_active.is_(True), UserAccount.is_active.is_(True), func.lower(Role.name) == 'admin')
    ) or 0


def _invitation_scope_filters(actor: Principal):
    if 'Admin' in actor.roles:
        return []
    if 'Lead' in actor.roles:
        return [
            Invitation.role == 'employee',
            Invitation.invited_by == actor.id,
        ]
    raise HTTPException(403, 'Admin or Lead role required')


def _require_invitation_create_access(data: InviteCreate, actor: Principal) -> None:
    if 'Admin' in actor.roles:
        return
    if (
        'Lead' in actor.roles
        and data.intended_role == 'employee'
    ):
        return
    raise HTTPException(403, 'Leads may invite Employees only')


def _require_invitation_record_access(invite: Invitation, actor: Principal) -> None:
    if 'Admin' in actor.roles:
        return
    if (
        'Lead' in actor.roles
        and invite.role == 'employee'
        and invite.invited_by == actor.id
    ):
        return
    # Do not reveal whether an invitation is outside the Lead's scope or belongs to another inviter.
    raise HTTPException(404, 'Invitation not found')


def _validate_invitation_token(invite: Invitation | None, raw_token: str, db: Session) -> Invitation:
    now = datetime.now(timezone.utc)
    if not invite or invite.status != 'Pending' or _as_utc(invite.expires_at) <= now:
        if invite and invite.status == 'Pending' and _as_utc(invite.expires_at) <= now:
            invite.status = 'Expired'
            db.commit()
        raise HTTPException(410, 'Invitation is no longer active')
    if not invite.token or not secrets.compare_digest(invite.token, token_digest(raw_token)):
        raise HTTPException(403, 'This invitation link is invalid. Open the newest invitation email.')
    return invite


@router.get('/auth/me')
def current_user(user: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    profile = db.get(Profile, user.id)
    if profile is None:
        raise HTTPException(403, 'Profile onboarding is incomplete')
    permissions: set[str] = {'dashboard:read', 'profile:read', 'profile:update:self'}
    if 'Employee' in user.roles or 'Lead' in user.roles:
        permissions |= {'leave:create:self', 'leave:read:self'}
    if 'Lead' in user.roles:
        permissions |= {'leave:read:organization', 'leave:decide:organization',
                        'users:read:organization', 'reports:read:organization',
                        'invitation:create:employee'}
    if 'Admin' in user.roles:
        permissions |= {'users:read:organization', 'users:manage', 'roles:manage', 'audit:read', 'reports:read:organization', 'leave:manage:organization', 'invitation:create:employee', 'invitation:create:lead'}
    return {
        'id': str(profile.id), 'employee_id': profile.employee_code,
        'full_name': profile.name, 'email': profile.email,
        'roles': sorted(role.casefold() for role in user.roles),
        'team_memberships': [],
        'is_active': profile.is_active, 'permissions': sorted(permissions),
        'attendance_enabled': is_attendance_enabled(db, profile.id),
    }


@router.post('/auth/session-event', status_code=204)
def record_session_event(data: SessionEvent, request: Request,
                         actor: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    _enforce_rate_limit(db, actor.id, data.event, 30, timedelta(minutes=1))
    _audit(db, actor.id, data.event, 'auth_session', None, request=request)
    db.commit()


@router.post('/admin/invitations', response_model=InviteOut, status_code=201)
def create_invitation(data: InviteCreate, request: Request, actor: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    _require_invitation_create_access(data, actor)
    _enforce_rate_limit(db, actor.id, 'invitation_created', 5, timedelta(hours=1))
    now = datetime.now(timezone.utc)
    expiration_filters = [] if 'Admin' in actor.roles else [
        Invitation.role == 'employee',
        Invitation.invited_by == actor.id,
    ]
    db.query(Invitation).filter(
        Invitation.status == 'Pending', Invitation.expires_at <= now,
        *expiration_filters,
    ).update({'status': 'Expired'}, synchronize_session=False)
    db.flush()
    email = str(data.email).casefold()
    existing = db.scalar(select(Profile).where(func.lower(Profile.email) == email))
    pending = db.scalar(select(Invitation).where(func.lower(Invitation.email) == email, Invitation.status == 'Pending'))
    employee_code = data.employee_code.strip()
    code_key = employee_code.casefold()
    code_exists = db.scalar(select(Profile.id).where(func.lower(func.trim(Profile.employee_code)) == code_key))
    code_pending = db.scalar(select(Invitation.id).where(
        func.lower(func.trim(Invitation.employee_code)) == code_key,
        Invitation.status == 'Pending',
    ))
    if existing or pending:
        raise HTTPException(409, 'An account or pending invitation already exists for this email')
    if code_exists or code_pending:
        raise HTTPException(409, 'Employee ID is already in use')
    invite = Invitation(
        email=email, full_name=data.full_name, employee_code=employee_code,
        role=data.intended_role, department=data.department, intended_team_id=None,
        invited_by=actor.id, status='Pending', expires_at=now + timedelta(days=data.expires_in_days),
    )
    raw_token = secrets.token_urlsafe(48)
    invite.token = token_digest(raw_token)
    db.add(invite)
    try:
        db.flush()
        _audit(db, actor.id, 'invitation_created', 'invitation', str(invite.id), {'role': data.intended_role}, request)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, 'An active invitation already exists for this email') from None
    db.refresh(invite)
    try:
        _send_invitation(invite, None, raw_token)
    except HTTPException as exc:
        _audit(db, actor.id, 'invitation_email_failed', 'invitation', str(invite.id),
               {'http_status': exc.status_code}, request)
        db.commit()
        raise
    _audit(db, actor.id, 'invitation_email_sent', 'invitation', str(invite.id),
           {'provider': 'zoho_mail_smtp'}, request)
    db.commit()
    db.refresh(invite)
    inviter = db.get(Profile, invite.invited_by)
    return _invite_out(invite, None, inviter.name if inviter else None)


def _invite_out(invite: Invitation, team_name: str | None = None,
                invited_by_name: str | None = None) -> InviteOut:
    return InviteOut(
        id=invite.id, email=invite.email, full_name=invite.full_name,
        employee_code=invite.employee_code, intended_role=invite.role,
        team_id=invite.intended_team_id, team_name=team_name,
        invited_by=invite.invited_by, invited_by_name=invited_by_name, status=invite.status,
        expires_at=invite.expires_at, accepted_at=invite.accepted_at,
        revoked_at=invite.revoked_at, created_at=invite.created_at,
    )


@router.get('/admin/invitations', response_model=InvitationPage)
def list_invitations(search: str | None = Query(default=None, max_length=100),
                     role: Literal['employee', 'lead'] | None = None,
                     status: Literal['Pending', 'Accepted', 'Expired', 'Revoked'] | None = None,
                     limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
                     actor: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    invitation_scope = _invitation_scope_filters(actor)
    now = datetime.now(timezone.utc)
    db.query(Invitation).filter(
        Invitation.status == 'Pending', Invitation.expires_at <= now,
        *invitation_scope,
    ).update({'status': 'Expired'}, synchronize_session=False)
    db.commit()
    inviter = aliased(Profile)
    filters = list(invitation_scope)
    if role:
        filters.append(Invitation.role == role)
    if status:
        filters.append(Invitation.status == status)
    if search and search.strip():
        pattern = f'%{search.strip()}%'
        filters.append(or_(
            Invitation.full_name.ilike(pattern), Invitation.email.ilike(pattern),
            Invitation.employee_code.ilike(pattern), Team.name.ilike(pattern), inviter.name.ilike(pattern),
        ))
    query = (select(Invitation, Team.name, inviter.name)
             .outerjoin(Team, Team.id == Invitation.intended_team_id)
             .outerjoin(inviter, inviter.id == Invitation.invited_by)
             .where(*filters))
    count_query = (select(func.count(Invitation.id))
                   .outerjoin(Team, Team.id == Invitation.intended_team_id)
                   .outerjoin(inviter, inviter.id == Invitation.invited_by)
                   .where(*filters))
    total = db.scalar(count_query) or 0
    rows = db.execute(query.order_by(Invitation.created_at.desc()).offset(offset).limit(limit)).all()
    return InvitationPage(
        items=[_invite_out(invite, team_name, inviter_name) for invite, team_name, inviter_name in rows],
        total=total, limit=limit, offset=offset,
    )


@router.get('/admin/invitations/{invitation_id}', response_model=InviteOut)
def get_invitation(invitation_id: UUID, actor: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    invite = db.get(Invitation, invitation_id)
    if not invite:
        raise HTTPException(404, 'Invitation not found')
    _require_invitation_record_access(invite, actor)
    if invite.status == 'Pending' and _as_utc(invite.expires_at) <= datetime.now(timezone.utc):
        invite.status = 'Expired'
        db.commit()
        db.refresh(invite)
    team = db.get(Team, invite.intended_team_id) if invite.intended_team_id else None
    inviter = db.get(Profile, invite.invited_by)
    return _invite_out(invite, team.name if team else None, inviter.name if inviter else None)


@router.post('/admin/invitations/{invitation_id}/resend', response_model=InviteOut)
def resend_invitation(invitation_id: UUID, request: Request, actor: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    previous_invite = db.scalar(select(Invitation).where(Invitation.id == invitation_id).with_for_update())
    if not previous_invite:
        raise HTTPException(404, 'Invitation not found')
    _require_invitation_record_access(previous_invite, actor)
    now = datetime.now(timezone.utc)
    if previous_invite.status == 'Pending' and _as_utc(previous_invite.expires_at) <= now:
        previous_invite.status = 'Expired'
        db.flush()
    if previous_invite.status not in {'Pending', 'Expired'}:
        raise HTTPException(409, 'Only pending or expired invitations can be resent')
    _enforce_rate_limit(db, actor.id, 'invitation_resend_started', 3, timedelta(minutes=1))
    was_expired = previous_invite.status == 'Expired'
    raw_token = secrets.token_urlsafe(48)
    if was_expired:
        # Give expired invitations a new ID so old emailed links stay invalid.
        active_email = db.scalar(select(Invitation.id).where(
            func.lower(Invitation.email) == previous_invite.email.casefold(),
            Invitation.status == 'Pending', Invitation.id != previous_invite.id,
        ))
        active_code = db.scalar(select(Invitation.id).where(
            func.lower(func.trim(Invitation.employee_code)) == (previous_invite.employee_code or '').casefold(),
            Invitation.status == 'Pending', Invitation.id != previous_invite.id,
        ))
        if active_email or active_code:
            raise HTTPException(409, 'A pending invitation already exists for this email or employee ID')
        invite = Invitation(
            email=previous_invite.email, full_name=previous_invite.full_name,
            employee_code=previous_invite.employee_code, role=previous_invite.role,
            department=previous_invite.department, intended_team_id=None,
            invited_by=actor.id, token=token_digest(raw_token),
            status='Pending', expires_at=now + timedelta(days=7),
        )
        db.add(invite)
        try:
            db.flush()
            _audit(db, actor.id, 'invitation_resend_started', 'invitation', str(invite.id),
                   {'reissued_from': str(previous_invite.id)}, request)
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, 'A pending invitation already exists for this email or employee ID') from None
        db.refresh(invite)
    else:
        invite = previous_invite
        invite.token = token_digest(raw_token)
        invite.expires_at = now + timedelta(days=7)
        _audit(db, actor.id, 'invitation_resend_started', 'invitation', str(invite.id), request=request)
        db.commit()
    team = db.get(Team, invite.intended_team_id) if invite.intended_team_id else None
    try:
        _send_invitation(invite, team, raw_token)
    except HTTPException as exc:
        _audit(db, actor.id, 'invitation_email_failed', 'invitation', str(invite.id),
               {'http_status': exc.status_code}, request)
        db.commit()
        raise
    _audit(db, actor.id, 'invitation_email_sent', 'invitation', str(invite.id),
           {'provider': 'zoho_mail_smtp', 'resent': True}, request)
    _audit(db, actor.id, 'invitation_resent', 'invitation', str(invite.id),
           {'reissued_from': str(previous_invite.id)} if was_expired else None, request)
    db.commit()
    db.refresh(invite)
    inviter = db.get(Profile, invite.invited_by)
    return _invite_out(invite, team.name if team else None, inviter.name if inviter else None)


@router.post('/admin/invitations/{invitation_id}/revoke', response_model=InviteOut)
def revoke_invitation(invitation_id: UUID, request: Request, actor: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    invite = db.scalar(select(Invitation).where(Invitation.id == invitation_id).with_for_update())
    if not invite:
        raise HTTPException(404, 'Invitation not found')
    _require_invitation_record_access(invite, actor)
    if invite.status != 'Pending':
        raise HTTPException(409, 'Only pending invitations can be revoked')
    _enforce_rate_limit(db, actor.id, 'invitation_revoked', 10, timedelta(minutes=1))
    invite.status = 'Revoked'
    invite.revoked_at = datetime.now(timezone.utc)
    _audit(db, actor.id, 'invitation_revoked', 'invitation', str(invite.id), request=request)
    db.commit()
    db.refresh(invite)
    team = db.get(Team, invite.intended_team_id) if invite.intended_team_id else None
    inviter = db.get(Profile, invite.invited_by)
    return _invite_out(invite, team.name if team else None, inviter.name if inviter else None)


@router.post('/invitations/{invitation_id}/validate')
def validate_invitation(invitation_id: UUID, data: InvitationToken,
                        db: Session = Depends(get_db)):
    invite = db.get(Invitation, invitation_id)
    _validate_invitation_token(invite, data.token, db)
    return {'status': 'ready'}


@router.post('/invitations/{invitation_id}/accept')
def accept_invitation(invitation_id: UUID, data: InvitationAcceptance, request: Request,
                      db: Session = Depends(get_db)):
    invite = db.scalar(select(Invitation).where(Invitation.id == invitation_id).with_for_update())
    invite = _validate_invitation_token(invite, data.token, db)
    now = datetime.now(timezone.utc)
    email = invite.email.strip().casefold()
    existing_email = db.scalar(select(Profile).where(func.lower(Profile.email) == email))
    if existing_email:
        raise HTTPException(409, 'An existing employee profile already uses this email; contact an administrator')
    existing_account = db.scalar(select(UserAccount.id).where(func.lower(UserAccount.email) == email))
    if existing_account:
        raise HTTPException(409, 'An account already exists for this email; sign in or reset its password')
    user_id = uuid4()
    code_key = (invite.employee_code or '').casefold()
    existing_code = db.scalar(select(Profile.id).where(
        func.lower(func.trim(Profile.employee_code)) == code_key,
        Profile.id != user_id,
    )) if code_key else None
    if existing_code:
        raise HTTPException(409, 'Employee ID is already assigned to another profile')
    profile = Profile(id=user_id, name=invite.full_name or email, email=email,
                      employee_code=invite.employee_code, role=invite.role,
                      department=invite.department, is_active=True)
    account = UserAccount(
        id=user_id, email=email, password_hash=hash_password(data.password),
        is_active=True, password_changed_at=now,
    )
    db.add_all([profile, account])
    db.flush()
    assigned = _profile_roles(db, user_id)
    wanted = {'employee'} | ({invite.role} if invite.role in {'lead', 'admin'} else set())
    ids = _role_ids(db, wanted)
    for role_name in wanted - assigned:
        db.add(UserRole(user_id=user_id, role_id=ids[role_name]))
    invite.status = 'Accepted'
    invite.accepted_at = now
    invite.token = None
    _audit(db, user_id, 'invitation_accepted', 'invitation', str(invite.id), request=request)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, 'Employee profile conflicts with existing workspace data') from None
    return {'status': 'accepted', 'user_id': str(user_id)}


@router.get('/users')
def list_users(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
               actor: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    query = select(Profile).order_by(Profile.name)
    if 'Admin' in actor.roles:
        profiles = db.scalars(query.offset(offset).limit(limit)).all()
        include_admin_fields = True
    elif 'Lead' in actor.roles:
        profiles = db.scalars(query.where(*_lead_employee_scope()).offset(offset).limit(limit)).all()
        include_admin_fields = False
    else:
        profiles = db.scalars(query.where(Profile.id == actor.id).offset(offset).limit(limit)).all()
        include_admin_fields = False
    if not profiles:
        return []
    ids = [profile.id for profile in profiles]
    roles = {profile.id: [] for profile in profiles}
    for user_id, name in db.execute(select(UserRole.user_id, Role.name).join(Role, Role.id == UserRole.role_id).where(UserRole.user_id.in_(ids))):
        roles[user_id].append(name.casefold())
    teams = {profile.id: [] for profile in profiles}
    if include_admin_fields:
        for membership, team in db.execute(select(TeamMembership, Team).join(Team).where(TeamMembership.user_id.in_(ids))):
            teams[membership.user_id].append({'id': str(membership.team_id), 'name': team.name, 'is_lead': membership.is_lead})
    result = []
    for profile in profiles:
        row = {'id': str(profile.id), 'full_name': profile.name, 'email': profile.email,
               'department': profile.department, 'roles': sorted(roles[profile.id]), 'is_active': profile.is_active}
        if include_admin_fields:
            row.update({'employee_id': profile.employee_code, 'teams': teams[profile.id]})
        result.append(row)
    return result


@router.get('/teams')
def list_teams(actor: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    if 'Admin' not in actor.roles:
        raise HTTPException(403, 'Admin role required to access legacy team records')
    query = select(Team).order_by(Team.name)
    return [{'id': str(team.id), 'name': team.name} for team in db.scalars(query).all()]


def _lead_employee_scope():
    employee_users = select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(
        func.lower(Role.name) == 'employee'
    )
    management_users = select(UserRole.user_id).join(Role, Role.id == UserRole.role_id).where(
        func.lower(Role.name).in_(('admin', 'lead'))
    )
    return Profile.is_active.is_(True), Profile.id.in_(employee_users), Profile.id.not_in(management_users)


def _user_out(db: Session, profile: Profile, *, include_admin_fields: bool) -> dict:
    result = {'id': str(profile.id), 'full_name': profile.name,
            'email': profile.email, 'department': profile.department,
            'roles': sorted(_profile_roles(db, profile.id)), 'is_active': profile.is_active}
    if include_admin_fields:
        team_rows = db.execute(select(TeamMembership, Team).join(Team).where(TeamMembership.user_id == profile.id)).all()
        result.update({
            'employee_id': profile.employee_code,
            'teams': [{'id': str(m.team_id), 'name': t.name, 'is_lead': m.is_lead} for m, t in team_rows],
        })
    return result


@router.get('/users/{user_id}')
def get_user(user_id: UUID, actor: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    if 'Admin' in actor.roles:
        profile = db.get(Profile, user_id)
        if not profile:
            raise HTTPException(404, 'User not found')
        return _user_out(db, profile, include_admin_fields=True)
    if 'Lead' in actor.roles:
        profile = db.scalar(select(Profile).where(Profile.id == user_id, *_lead_employee_scope()))
        if not profile:
            raise HTTPException(404, 'User not found')
        return _user_out(db, profile, include_admin_fields=False)
    if user_id != actor.id:
        raise HTTPException(404, 'User not found')
    profile = db.get(Profile, user_id)
    if not profile:
        raise HTTPException(404, 'User not found')
    return _user_out(db, profile, include_admin_fields=False)


@router.patch('/users/{user_id}')
def update_user(user_id: UUID, data: ProfilePatch, request: Request,
                actor: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    profile = db.get(Profile, user_id)
    if not profile:
        raise HTTPException(404, 'User not found')
    if user_id != actor.id and 'Admin' not in actor.roles:
        raise HTTPException(403, 'Only an Admin may update another profile')
    changes = data.model_dump(exclude_unset=True)
    if user_id == actor.id and set(changes) - {'full_name'}:
        raise HTTPException(403, 'You may update your name only')
    previous = {}
    for field, value in changes.items():
        attr = {'full_name': 'name', 'employee_code': 'employee_code', 'department': 'department'}[field]
        previous[field] = getattr(profile, attr)
        setattr(profile, attr, value.strip() if isinstance(value, str) else value)
    _audit(db, actor.id, 'profile_updated', 'profile', str(user_id), {'changed_fields': sorted(changes), 'previous': previous}, request)
    db.commit()
    return _user_out(db, profile, include_admin_fields='Admin' in actor.roles)


@router.patch('/users/{user_id}/roles')
def update_user_roles(user_id: UUID, data: RolePatch, request: Request,
                      actor: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    if 'Admin' not in actor.roles:
        raise HTTPException(403, 'Admin role required')
    _enforce_rate_limit(db, actor.id, 'roles_updated', 10, timedelta(minutes=1))
    profile = db.scalar(select(Profile).where(Profile.id == user_id).with_for_update())
    if not profile:
        raise HTTPException(404, 'User not found')
    if not data.roles:
        raise HTTPException(422, 'A user must retain at least one role')
    role_ids = _role_ids(db, set(data.roles))
    existing_rows = db.scalars(select(UserRole).where(UserRole.user_id == user_id)).all()
    existing = {row.role_id: row for row in existing_rows}
    previous = _profile_roles(db, user_id)
    if 'admin' in previous and 'admin' not in data.roles and _active_admin_count(db) <= 1:
        raise HTTPException(409, 'The final active Admin role cannot be removed')
    wanted_ids = set(role_ids.values())
    for row in existing_rows:
        if row.role_id not in wanted_ids:
            db.delete(row)
    for role_name, role_id in role_ids.items():
        if role_id not in existing:
            db.add(UserRole(user_id=user_id, role_id=role_id))
    profile.role = sorted(data.roles)[0]
    _audit(db, actor.id, 'roles_updated', 'profile', str(user_id), {'before': sorted(previous), 'after': sorted(data.roles)}, request)
    db.commit()
    return _user_out(db, profile, include_admin_fields=True)


@router.post('/users/{user_id}/deactivate')
def deactivate_user(user_id: UUID, request: Request, actor: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    if 'Admin' not in actor.roles:
        raise HTTPException(403, 'Admin role required')
    if user_id == actor.id:
        raise HTTPException(422, 'Admins cannot deactivate their own account')
    _enforce_rate_limit(db, actor.id, 'account_deactivated', 10, timedelta(minutes=1))
    profile = db.scalar(select(Profile).where(Profile.id == user_id).with_for_update())
    if not profile:
        raise HTTPException(404, 'User not found')
    if 'admin' in _profile_roles(db, user_id) and _active_admin_count(db) <= 1:
        raise HTTPException(409, 'The final active Admin account cannot be deactivated')
    account = db.get(UserAccount, user_id)
    if not account:
        raise HTTPException(503, 'Local user account is missing; apply the local authentication migration')
    profile.is_active = False
    account.is_active = False
    account.token_version += 1
    _audit(db, actor.id, 'account_deactivated', 'profile', str(user_id), request=request)
    db.commit()
    return {'id': str(user_id), 'is_active': False}


@router.post('/users/{user_id}/reactivate')
def reactivate_user(user_id: UUID, request: Request, actor: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    if 'Admin' not in actor.roles:
        raise HTTPException(403, 'Admin role required')
    _enforce_rate_limit(db, actor.id, 'account_reactivated', 10, timedelta(minutes=1))
    profile = db.scalar(select(Profile).where(Profile.id == user_id).with_for_update())
    if not profile:
        raise HTTPException(404, 'User not found')
    account = db.get(UserAccount, user_id)
    if not account:
        raise HTTPException(503, 'Local user account is missing; apply the local authentication migration')
    account.is_active = True
    account.token_version += 1
    profile.is_active = True
    _audit(db, actor.id, 'account_reactivated', 'profile', str(user_id), request=request)
    db.commit()
    return {'id': str(user_id), 'is_active': True}


@router.get('/audit-logs')
def list_audit_logs(actor_id: UUID | None = None, action: str | None = Query(default=None, max_length=100),
                    since: datetime | None = None, until: datetime | None = None,
                    limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0),
                    actor: Principal = Depends(get_principal), db: Session = Depends(get_db)):
    if 'Admin' not in actor.roles:
        raise HTTPException(403, 'Admin role required')
    query = select(AuditLog)
    if actor_id:
        query = query.where(AuditLog.actor_id == actor_id)
    if action:
        query = query.where(AuditLog.action == action)
    if since:
        query = query.where(AuditLog.created_at >= since)
    if until:
        query = query.where(AuditLog.created_at <= until)
    return [
        {'id': str(row.id), 'actor_id': str(row.actor_id) if row.actor_id else None,
         'action': row.action, 'entity': row.record_type, 'entity_id': row.record_id,
         'details': row.details, 'created_at': row.created_at}
        for row in db.scalars(query.order_by(AuditLog.created_at.desc()).offset(offset).limit(limit)).all()
    ]
