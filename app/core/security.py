from __future__ import annotations

from datetime import datetime, timedelta, timezone
from hashlib import sha256
import secrets
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import HTTPException

from app.core.config import get_settings

_password_hasher = PasswordHasher(time_cost=2, memory_cost=19_456, parallelism=1)
_DUMMY_PASSWORD_HASH = _password_hasher.hash(secrets.token_urlsafe(32))
_JWT_ISSUER = 'zemicon-workspace-api'
_JWT_AUDIENCE = 'zemicon-workspace'

def access_token_ttl_seconds() -> int:
    return get_settings().auth_session_minutes * 60


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def dummy_password_hash() -> str:
    return _DUMMY_PASSWORD_HASH


def token_digest(token: str) -> str:
    return sha256(token.encode('utf-8')).hexdigest()


def _secret_key() -> str:
    secret = get_settings().auth_secret_key
    if len(secret) < 32:
        raise HTTPException(503, 'Local authentication is not configured; set AUTH_SECRET_KEY to a random secret of at least 32 characters')
    return secret


def create_access_token(user_id: str, email: str, token_version: int) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            'sub': user_id,
            'email': email,
            'ver': token_version,
            'iat': now,
            'exp': now + timedelta(seconds=access_token_ttl_seconds()),
            'iss': _JWT_ISSUER,
            'aud': _JWT_AUDIENCE,
        },
        _secret_key(),
        algorithm='HS256',
    )


def decode_access_token(token: str) -> dict[str, Any] | None:
    try:
        return jwt.decode(
            token,
            _secret_key(),
            algorithms=['HS256'],
            audience=_JWT_AUDIENCE,
            issuer=_JWT_ISSUER,
            options={'require': ['sub', 'email', 'ver', 'iat', 'exp', 'iss', 'aud']},
        )
    except jwt.InvalidTokenError:
        return None
