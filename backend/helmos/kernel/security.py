"""Password hashing and access tokens."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import timedelta
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from ..config import get_settings
from .base import utcnow
from .errors import InvalidInput, Unauthorized

_ph = PasswordHasher()
ALGO = "HS256"
MIN_PASSWORD = 10
MAX_PASSWORD = 200


def check_password_strength(password: str) -> None:
    """The one rule for new passwords, wherever they are set."""
    if len(password) < MIN_PASSWORD:
        raise InvalidInput(f"passwords need at least {MIN_PASSWORD} characters")
    if len(password) > MAX_PASSWORD:
        raise InvalidInput(f"passwords can be at most {MAX_PASSWORD} characters")


def unusable_password() -> str:
    """A stored value no password ever matches (it is not an argon2 hash), for accounts that
    sign in another way, such as with Google."""
    return "!unusable:" + secrets.token_hex(16)


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return _ph.verify(hashed, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def issue_token(user_id: uuid.UUID, tenant_id: uuid.UUID) -> str:
    s = get_settings()
    now = utcnow()
    claims = {
        "sub": str(user_id),
        "tid": str(tenant_id),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=s.token_ttl_minutes)).timestamp()),
        "iss": "helmos",
    }
    return jwt.encode(claims, s.secret_key, algorithm=ALGO)


def read_token(token: str) -> tuple[uuid.UUID, uuid.UUID]:
    # Access tokens carry no audience, so a purpose token (which does) is refused here.
    try:
        claims = jwt.decode(token, get_settings().secret_key, algorithms=[ALGO], issuer="helmos")
        return uuid.UUID(claims["sub"]), uuid.UUID(claims["tid"])
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise Unauthorized("invalid or expired token") from exc


def issue_purpose_token(purpose: str, claims: dict[str, Any], minutes: int) -> str:
    """A short-lived signed token for one purpose (a password reset, a Google sign-up ticket).
    Its audience names the purpose, so it is never accepted as an access token or for another purpose."""
    now = utcnow()
    body = {
        **claims,
        "aud": f"helmos:{purpose}",
        "iss": "helmos",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=minutes)).timestamp()),
    }
    return jwt.encode(body, get_settings().secret_key, algorithm=ALGO)


def read_purpose_token(token: str, purpose: str) -> dict[str, Any]:
    try:
        return jwt.decode(
            token, get_settings().secret_key, algorithms=[ALGO], issuer="helmos", audience=f"helmos:{purpose}"
        )
    except jwt.PyJWTError as exc:
        raise Unauthorized("this link is invalid or has expired") from exc


def password_fingerprint(password_hash: str) -> str:
    """Changes whenever the password does, so a reset link works once."""
    return hashlib.sha256(password_hash.encode()).hexdigest()[:24]
