"""Validate browser subscriptions before storing them or contacting a provider."""

import base64
import re
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.asymmetric import ec
from pydantic import BaseModel, ConfigDict, Field, field_validator


def push_endpoint(value: str) -> str:
    # These providers own the destination hosts. Never follow a redirect from them.
    if not re.fullmatch(r"https://[a-z0-9.-]+/[A-Za-z0-9_./%?=&~:+-]+", value):
        raise ValueError("Invalid push endpoint")
    host = urlsplit(value).hostname or ""
    if host not in {"fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com"}:
        if not re.fullmatch(r"[a-z0-9]+\.notify\.windows\.com", host):
            raise ValueError("Unsupported push provider")
    return value


def decode_key(value: str) -> bytes:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", value):
        raise ValueError("Invalid subscription key")
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


class PushKeys(BaseModel):
    model_config = ConfigDict(extra="forbid")
    p256dh: str = Field(min_length=87, max_length=87)
    auth: str = Field(min_length=22, max_length=22)

    @field_validator("p256dh")
    @classmethod
    def validate_point(cls, value: str) -> str:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), decode_key(value))
        return value

    @field_validator("auth")
    @classmethod
    def validate_auth(cls, value: str) -> str:
        if len(decode_key(value)) != 16:
            raise ValueError("Invalid authentication secret")
        return value


class PushSubscriptionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    endpoint: str = Field(max_length=2048)
    keys: PushKeys

    _validate_endpoint = field_validator("endpoint")(push_endpoint)
