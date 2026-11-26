from dataclasses import dataclass
from uuid import UUID
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.db.session import get_db
from app.core.security import decode_access_token
from app.models import Profile, Role, TeamMembership, UserAccount, UserRole

bearer = HTTPBearer(auto_error=False)


@dataclass
class Principal:
    id: UUID
    roles: set[str]
    team_ids: set[UUID]
    lead_team_ids: set[UUID]
    name: str = ''
    email: str = ''


@dataclass
class AuthIdentity:
    id: UUID
    email: str
    email_confirmed: bool = True


def get_auth_identity(credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
                      db: Session = Depends(get_db)) -> AuthIdentity:
    if credentials is None:
        raise HTTPException(401, 'Authentication required', headers={'WWW-Authenticate': 'Bearer'})
    claims = decode_access_token(credentials.credentials)
    if not claims:
        raise HTTPException(401, 'Invalid or expired token', headers={'WWW-Authenticate': 'Bearer'})
    try:
        user_id = UUID(claims['sub'])
        email = claims['email']
        token_version = int(claims['ver'])
    except (ValueError, TypeError, KeyError):
        raise HTTPException(401, 'Unable to verify token', headers={'WWW-Authenticate': 'Bearer'}) from None
    account = db.get(UserAccount, user_id)
    if not account or not account.is_active or account.token_version != token_version:
        raise HTTPException(401, 'Invalid or expired token', headers={'WWW-Authenticate': 'Bearer'})
    if account.email.casefold() != str(email).casefold():
        raise HTTPException(401, 'Invalid or expired token', headers={'WWW-Authenticate': 'Bearer'})
    return AuthIdentity(user_id, account.email.casefold(), True)


def get_principal(identity: AuthIdentity = Depends(get_auth_identity), db: Session = Depends(get_db)) -> Principal:
    user_id = identity.id
    profile = db.get(Profile, user_id)
    if not profile or not profile.is_active:
        raise HTTPException(403, 'Active profile required')
    if profile.email.casefold() != identity.email:
        raise HTTPException(403, 'Profile identity mismatch')
    roles = {
        role.name.title()
        for role in db.scalars(select(Role).join(UserRole, UserRole.role_id == Role.id).where(UserRole.user_id == user_id)).all()
    }
    if not roles:
        raise HTTPException(403, 'Role assignment is required')
    memberships = db.scalars(select(TeamMembership).where(TeamMembership.user_id == user_id)).all()
    return Principal(
        user_id, roles, {m.team_id for m in memberships},
        {m.team_id for m in memberships if m.is_lead}, profile.name, profile.email,
    )


def require_admin(user: Principal = Depends(get_principal)) -> Principal:
    if 'Admin' not in user.roles:
        raise HTTPException(403, 'Admin role required')
    return user


def require_lead_or_admin(user: Principal = Depends(get_principal)) -> Principal:
    if not ({'Lead', 'Admin'} & user.roles):
        raise HTTPException(403, 'Lead or Admin role required')
    return user
