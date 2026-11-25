from dataclasses import dataclass
from uuid import UUID
import httpx
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.config import get_settings
from app.db.session import get_db
from app.models import Profile, Role, TeamMembership, UserRole

bearer = HTTPBearer(auto_error=False)


@dataclass
class Principal:
    id: UUID
    roles: set[str]
    team_ids: set[UUID]
    lead_team_ids: set[UUID]


def get_principal(credentials: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)) -> Principal:
    if credentials is None:
        raise HTTPException(401, 'Authentication required', headers={'WWW-Authenticate': 'Bearer'})
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_publishable_key:
        raise HTTPException(503, 'Authentication is not configured')
    try:
        response = httpx.get(f'{settings.supabase_url.rstrip("/")}/auth/v1/user', headers={'apikey': settings.supabase_publishable_key, 'Authorization': f'Bearer {credentials.credentials}'}, timeout=5)
        if response.status_code != 200:
            raise HTTPException(401, 'Invalid or expired token', headers={'WWW-Authenticate': 'Bearer'})
        user_id = UUID(response.json()['id'])
    except (httpx.HTTPError, ValueError, KeyError):
        raise HTTPException(401, 'Unable to verify token') from None
    profile = db.get(Profile, user_id)
    if not profile or not profile.is_active:
        raise HTTPException(403, 'Active profile required')
    roles = set(db.scalars(select(Role.name).join(UserRole, UserRole.role_id == Role.id).where(UserRole.user_id == user_id)))
    memberships = db.scalars(select(TeamMembership).where(TeamMembership.user_id == user_id)).all()
    return Principal(user_id, roles, {m.team_id for m in memberships}, {m.team_id for m in memberships if m.is_lead})
