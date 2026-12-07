"""Validate browser subscriptions before storing them or contacting a provider."""

import base64
from pathlib import Path
import re
from urllib.parse import urlsplit

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat, load_pem_private_key
from pydantic import BaseModel, ConfigDict, Field, field_validator
from py_vapid import Vapid, VapidException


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


def load_vapid_signer(public_key: str, private_key: str, subject: str) -> Vapid:
    """Check the worker's credentials without logging keys or the contact address."""
    if not public_key or not private_key or not subject:
        raise ValueError("Set NOTIFICATION_VAPID_PUBLIC_KEY, NOTIFICATION_VAPID_PRIVATE_KEY and NOTIFICATION_VAPID_SUBJECT")
    try:
        point = decode_key(public_key.rstrip("="))
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), point)
    except ValueError:
        raise ValueError("NOTIFICATION_VAPID_PUBLIC_KEY is not a valid P-256 public key") from None
    try:
        key_file = Path(private_key)
        if key_file.is_file():
            contents = key_file.read_bytes()
            signer = (Vapid(load_pem_private_key(contents, password=None)) if contents.startswith(b"-----BEGIN")
                      else Vapid.from_string(contents.decode()))
        else:
            signer = Vapid.from_string(private_key)
        if not isinstance(signer.public_key, ec.EllipticCurvePublicKey) or not isinstance(signer.public_key.curve, ec.SECP256R1):
            raise ValueError("Expected a P-256 private key")
        signing_point = signer.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    except (OSError, TypeError, UnsupportedAlgorithm, ValueError, VapidException):
        raise ValueError("NOTIFICATION_VAPID_PRIVATE_KEY is not a readable P-256 PEM file or valid encoded key") from None
    if signing_point != point:
        raise ValueError("The configured VAPID public and private keys do not match")
    try:
        # pywebpush uses this same signer; a dry signature checks subject syntax.
        signer.sign({"sub": subject, "aud": "https://fcm.googleapis.com"})
    except VapidException:
        raise ValueError("NOTIFICATION_VAPID_SUBJECT must be a valid contact URI, such as mailto:ops@example.com") from None
    return signer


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
