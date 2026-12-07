from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.dependencies import AuthIdentity, get_auth_identity
from app.core.security import (
    access_token_ttl_seconds,
    create_access_token,
    dummy_password_hash,
    hash_password,
    token_digest,
    verify_password,
)
from app.db.session import get_db
from app.models import AuditLog, PasswordResetToken, Profile, UserAccount
from app.services.email import send_password_reset_email

router = APIRouter(prefix='/auth', tags=['authentication'])
logger = logging.getLogger(__name__)
RESET_TOKEN_TTL_MINUTES = 30


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class PasswordResetRequest(BaseModel):
    email: EmailStr


class PasswordResetComplete(BaseModel):
    token: str = Field(min_length=32, max_length=200)
    password: str = Field(min_length=12, max_length=128)


@router.post('/login')
def login(data: LoginRequest, request: Request, db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    client_ip = request.client.host if request.client else None
    email = str(data.email).strip().casefold()
    email_hash = token_digest(email)
    attempt_count = db.scalar(select(func.count(AuditLog.id)).where(
        AuditLog.action == 'auth_login_attempt',
        AuditLog.details['email_sha256'].as_string() == email_hash,
        AuditLog.created_at >= now - timedelta(minutes=15),
    )) or 0
    if attempt_count >= 12:
        raise HTTPException(429, 'Too many sign-in attempts for this email. Wait 15 minutes and try again.',
                            headers={'Retry-After': '900'})

    account = db.scalar(select(UserAccount).where(func.lower(UserAccount.email) == email))
    profile = db.get(Profile, account.id) if account else None
    db.add(AuditLog(
        actor_id=account.id if account else None,
        action='auth_login_attempt', record_type='auth_session', record_id=None,
        details={'email_sha256': email_hash}, ip_address=client_ip,
    ))
    password_hash = account.password_hash if account and account.password_hash else dummy_password_hash()
    valid_password = verify_password(password_hash, data.password)
    if not valid_password or not account or not account.is_active or not profile or not profile.is_active:
        db.commit()
        raise HTTPException(401, 'Email or password is incorrect', headers={'WWW-Authenticate': 'Bearer'})

    _record_event(db, account.id, 'session_started', request)
    db.commit()
    return {
        'access_token': create_access_token(str(account.id), account.email, account.token_version),
        'token_type': 'bearer',
        'expires_in': access_token_ttl_seconds(),
    }


@router.post('/logout', status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, identity: AuthIdentity = Depends(get_auth_identity),
           db: Session = Depends(get_db)):
    account = db.get(UserAccount, identity.id)
    if account:
        account.token_version += 1
        _record_event(db, identity.id, 'session_ended', request)
        db.commit()


@router.post('/password-reset', status_code=status.HTTP_202_ACCEPTED)
def request_password_reset(data: PasswordResetRequest, request: Request, db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    client_ip = request.client.host if request.client else None
    email = str(data.email).strip().casefold()
    email_hash = token_digest(email)
    recent_requests = db.scalar(select(func.count(AuditLog.id)).where(
        AuditLog.action == 'password_reset_requested',
        AuditLog.details['email_sha256'].as_string() == email_hash,
        AuditLog.created_at >= now - timedelta(hours=1),
    )) or 0
    if recent_requests >= 5:
        return {'status': 'accepted'}

    db.add(AuditLog(
        action='password_reset_requested', record_type='auth_session', record_id=None,
        details={'email_sha256': email_hash}, ip_address=client_ip,
    ))
    account = db.scalar(select(UserAccount).where(func.lower(UserAccount.email) == email))
    profile = db.get(Profile, account.id) if account else None
    if account and account.is_active and profile and profile.is_active:
        raw_token = secrets.token_urlsafe(48)
        db.query(PasswordResetToken).filter(
            PasswordResetToken.user_id == account.id,
            PasswordResetToken.used_at.is_(None),
        ).update({'used_at': now}, synchronize_session=False)
        db.add(PasswordResetToken(
            user_id=account.id, token_hash=token_digest(raw_token),
            expires_at=now + timedelta(minutes=RESET_TOKEN_TTL_MINUTES),
        ))
        db.commit()
        from app.core.config import get_settings
        reset_url = f'{get_settings().frontend_origin.rstrip("/")}/reset-password?token={raw_token}'
        try:
            send_password_reset_email(
                recipient=account.email, full_name=profile.name, reset_url=reset_url,
                expires_minutes=RESET_TOKEN_TTL_MINUTES,
            )
        except Exception:
            # Keep the response indistinguishable for known and unknown emails.
            logger.exception('Password reset email delivery failed')
    else:
        db.commit()
    return {'status': 'accepted'}


@router.post('/password-reset/complete')
def complete_password_reset(data: PasswordResetComplete, request: Request,
                            db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    token_hash = token_digest(data.token)
    reset = db.scalar(select(PasswordResetToken).where(
        PasswordResetToken.token_hash == token_hash,
    ).with_for_update())
    if not reset or reset.used_at is not None or reset.expires_at <= now:
        raise HTTPException(400, 'This password reset link is invalid or expired. Request a new link.')
    account = db.scalar(select(UserAccount).where(UserAccount.id == reset.user_id).with_for_update())
    profile = db.get(Profile, reset.user_id)
    if not account or not account.is_active or not profile or not profile.is_active:
        raise HTTPException(400, 'This password reset link is invalid or expired. Request a new link.')

    account.password_hash = hash_password(data.password)
    account.password_changed_at = now
    account.token_version += 1
    db.query(PasswordResetToken).filter(
        PasswordResetToken.user_id == account.id,
        PasswordResetToken.used_at.is_(None),
    ).update({'used_at': now}, synchronize_session=False)
    db.add(AuditLog(
        actor_id=account.id, action='password_reset_completed', record_type='user',
        record_id=str(account.id), details=None,
        ip_address=request.client.host if request.client else None,
    ))
    db.commit()
    return {'status': 'password_updated'}


def _record_event(db: Session, user_id: UUID, event: str, request: Request) -> None:
    db.add(AuditLog(
        actor_id=user_id, action=event, record_type='auth_session', record_id=None,
        details=None, ip_address=request.client.host if request.client else None,
    ))
