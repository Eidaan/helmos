"""Public sign-in options beyond email and password: the demo, sign-up, password reset by
email, and Google. Each returns the same body as ``POST /auth/login`` (or redirects with its
token), so the web app has one post-login path."""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
import secrets
import uuid
from functools import lru_cache
from typing import Any, Literal
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import mailer, provisioning
from ..config import get_settings
from ..db import global_session
from ..kernel.config import list_packs
from ..kernel.errors import Forbidden, HelmosError, InvalidInput, InvalidState, NotFound, Unauthorized
from ..kernel.models import Membership, Tenant, User
from ..kernel.security import (
    check_password_strength,
    hash_password,
    issue_purpose_token,
    password_fingerprint,
    read_purpose_token,
    unusable_password,
)
from ..modules.o2c.gst import STATE_CODES
from ..seed import DEMO_DOMAIN, DEMO_SLUG
from .deps import RateLimiter, client_ip, login_response

log = logging.getLogger("helmos.auth")
router = APIRouter(tags=["auth"])

# Who "Try the demo" signs in as: the finance head sees every area and approves most of the
# inbox, but is not the administrator who manages users and settings.
DEMO_USER = f"vikram@{DEMO_DOMAIN}"
RESET_MINUTES = 30
TICKET_MINUTES = 15
OAUTH_MINUTES = 10
OAUTH_COOKIE = "helmos_google"
OAUTH_COOKIE_PATH = "/api/auth/google"
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"  # noqa: S105  (a URL)
GOOGLE_CERTS = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("accounts.google.com", "https://accounts.google.com")

_demo_limit = RateLimiter(limit=30, window_s=60)
_signup_limit = RateLimiter(limit=5, window_s=3600)
_forgot_limit = RateLimiter(limit=5, window_s=900)
_forgot_email_limit = RateLimiter(limit=3, window_s=900)
_reset_limit = RateLimiter(limit=10, window_s=900)
_google_limit = RateLimiter(limit=30, window_s=60)


def _email(v: str) -> str:
    return v.strip().lower()


def _user_by_email(s: Session, email: str) -> User | None:
    return s.execute(select(User).where(User.email == _email(email))).scalar_one_or_none()


def is_demo_user(s: Session, user: User) -> bool:
    """Demo accounts are shared by every visitor, so their sign-in details never change."""
    if user.email.endswith("@" + DEMO_DOMAIN):
        return True
    return (
        s.execute(
            select(Tenant.id)
            .join(Membership, Membership.tenant_id == Tenant.id)
            .where(Membership.user_id == user.id, Tenant.slug == DEMO_SLUG)
        ).first()
        is not None
    )


# ------------------------------------------------------------------ what is on offer


@router.get("/auth/providers")
def providers() -> dict[str, bool]:
    s = get_settings()
    return {
        "password": True,
        "google": s.google_enabled,
        "signup": s.allow_signup,
        "demo": s.demo_mode,
        "password_reset_email": mailer.configured(),
    }


# ------------------------------------------------------------------ demo


@router.post("/auth/demo")
def demo(request: Request) -> dict[str, Any]:
    if not get_settings().demo_mode:
        raise NotFound("not found")
    _demo_limit.check(client_ip(request))
    with global_session() as s:
        user = _user_by_email(s, DEMO_USER)
        if user is None or not user.is_active:
            raise NotFound("the demo company is not set up yet")
        return login_response(s, user, DEMO_SLUG)


# ------------------------------------------------------------------ sign-up


def _slug_base(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48].strip("-")
    return base if len(base) >= 3 else f"{base or 'co'}-co"


def _free_slug(s: Session, name: str) -> str:
    base = _slug_base(name)
    slug = base
    for _ in range(8):
        if not s.execute(select(Tenant.id).where(Tenant.slug == slug)).first():
            return slug
        slug = f"{base}-{secrets.token_hex(2)}"
    raise InvalidState("could not pick a short name for the company; try another name")


class SignupIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=200)
    email: EmailStr
    password: str | None = Field(default=None, max_length=200)
    google_ticket: str | None = Field(default=None, max_length=4000)
    company_name: str = Field(min_length=2, max_length=200)
    pack: str = Field(min_length=2, max_length=63)
    state_code: str = Field(pattern=r"^[0-9]{2}$")

    @model_validator(mode="after")
    def _one_way_in(self) -> SignupIn:
        if (self.password is None) == (self.google_ticket is None):
            raise ValueError("give either a password or a Google sign-up ticket")
        if self.state_code not in STATE_CODES:
            raise ValueError(f"unknown GST state code {self.state_code}")
        return self


@router.post("/auth/signup")
def signup(body: SignupIn, request: Request) -> dict[str, Any]:
    if not get_settings().allow_signup:
        raise NotFound("not found")
    _signup_limit.check(client_ip(request))
    email = _email(str(body.email))
    if body.google_ticket is not None:
        ticket = read_purpose_token(body.google_ticket, "google_signup")
        if _email(str(ticket.get("email", ""))) != email:
            raise InvalidInput("the email does not match the Google account you signed in with")
        password = secrets.token_urlsafe(32)  # replaced by an unusable value below
    else:
        assert body.password is not None
        check_password_strength(body.password)
        password = body.password
    if body.pack not in {p.name for p in list_packs()}:
        raise InvalidInput(f"unknown industry pack {body.pack}")
    try:
        with global_session() as s:
            if _user_by_email(s, email) is not None:
                raise InvalidState("an account with this email already exists; sign in instead")
            made = provisioning.create_company(
                s,
                name=body.company_name,
                slug=_free_slug(s, body.company_name),
                pack=body.pack,
                admin_email=email,
                admin_name=body.name,
                admin_password=password,
                overrides={"company": {"state_code": body.state_code}},
            )
            user = s.get(User, made.admin_user_id)
            assert user is not None
            if body.google_ticket is not None:
                user.password_hash = unusable_password()
            slug = s.execute(select(Tenant.slug).where(Tenant.id == made.tenant_id)).scalar_one()
            out = login_response(s, user, slug)
    except IntegrityError as exc:  # two sign-ups with one email at the same moment
        raise InvalidState("an account with this email already exists; sign in instead") from exc
    log.info("signup: new company %s", slug)
    return out


# ------------------------------------------------------------------ password reset


class ForgotIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=320)


@router.post("/auth/password/forgot")
def forgot_password(body: ForgotIn, request: Request) -> dict[str, bool]:
    """Always answers the same, whether or not the account exists."""
    _forgot_limit.check(client_ip(request))
    email = _email(body.email)
    _forgot_email_limit.check(email)
    if not mailer.configured():
        return {"ok": True}
    with global_session() as s:
        user = _user_by_email(s, email)
        if user is None or not user.is_active or is_demo_user(s, user):
            return {"ok": True}
        token = issue_purpose_token(
            "reset", {"sub": str(user.id), "fp": password_fingerprint(user.password_hash)}, RESET_MINUTES
        )
        to, name = user.email, user.full_name
    link = f"{get_settings().public_url}/reset-password?{urlencode({'token': token})}"
    mailer.send(
        to,
        "Reset your Helmos password",
        f"Hello {name},\n\nTo choose a new Helmos password, open this link within {RESET_MINUTES} minutes:\n\n"
        f"{link}\n\nThe link works once. If you did not ask for this, ignore this email; your password stays as it is.\n",
    )
    return {"ok": True}


class ResetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=10, max_length=4000)
    password: str = Field(min_length=1, max_length=200)


@router.post("/auth/password/reset")
def reset_password(body: ResetIn, request: Request) -> dict[str, bool]:
    _reset_limit.check(client_ip(request))
    claims = read_purpose_token(body.token, "reset")
    check_password_strength(body.password)
    try:
        uid = uuid.UUID(str(claims.get("sub")))
    except ValueError as exc:
        raise Unauthorized("this link is invalid or has expired") from exc
    with global_session() as s:
        user = s.execute(select(User).where(User.id == uid).with_for_update()).scalar_one_or_none()
        if (
            user is None
            or not user.is_active
            or not hmac.compare_digest(str(claims.get("fp", "")), password_fingerprint(user.password_hash))
        ):
            raise Unauthorized("this link is invalid or has expired")
        if is_demo_user(s, user):
            raise Forbidden("demo accounts keep their sign-in details")
        user.password_hash = hash_password(body.password)
    return {"ok": True}


# ------------------------------------------------------------------ Google


def safe_next(value: str | None) -> str:
    """A path on this site to go to after signing in; anything else becomes ``/``."""
    v = value or "/"
    if (
        not v.startswith("/")
        or v.startswith("//")
        or "\\" in v
        or len(v) > 500
        or any(ord(c) < 32 or ord(c) == 127 for c in v)
    ):
        return "/"
    return v


def _redirect_uri() -> str:
    return f"{get_settings().public_url}/api/auth/google/callback"


def _require_google() -> None:
    if not get_settings().google_enabled:
        raise NotFound("not found")


@lru_cache
def _jwks() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(GOOGLE_CERTS, cache_keys=True, timeout=10)


def _exchange_code(code: str, verifier: str) -> str:
    s = get_settings()
    r = httpx.post(
        GOOGLE_TOKEN,
        data={
            "code": code,
            "client_id": s.google_client_id,
            "client_secret": s.google_client_secret,
            "redirect_uri": _redirect_uri(),
            "grant_type": "authorization_code",
            "code_verifier": verifier,
        },
        headers={"Accept": "application/json"},
        timeout=10.0,
    )
    r.raise_for_status()
    token = r.json().get("id_token")
    if not isinstance(token, str):
        raise ValueError("no id_token in Google's answer")
    return token


def _verify_id_token(id_token: str, nonce: str) -> dict[str, Any]:
    key = _jwks().get_signing_key_from_jwt(id_token)
    claims: dict[str, Any] = jwt.decode(
        id_token,
        key.key,
        algorithms=["RS256"],
        audience=get_settings().google_client_id,
        options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        leeway=60,
    )
    if claims.get("iss") not in GOOGLE_ISSUERS:
        raise ValueError("id_token from another issuer")
    if not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
        raise ValueError("id_token nonce does not match")
    if claims.get("email_verified") not in (True, "true"):
        raise ValueError("Google has not verified this email")
    if not claims.get("email"):
        raise ValueError("id_token has no email")
    return claims


@router.get("/auth/google/start")
def google_start(request: Request, next: str = "/", intent: Literal["signin", "signup"] = "signin") -> RedirectResponse:
    _require_google()
    _google_limit.check(client_ip(request))
    s = get_settings()
    state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    cookie = issue_purpose_token(
        "google_oauth",
        {"state": state, "nonce": nonce, "verifier": verifier, "next": safe_next(next), "intent": intent},
        OAUTH_MINUTES,
    )
    params = {
        "client_id": s.google_client_id,
        "redirect_uri": _redirect_uri(),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    resp = RedirectResponse(f"{GOOGLE_AUTH}?{urlencode(params)}", status_code=302)
    resp.set_cookie(
        OAUTH_COOKIE,
        cookie,
        max_age=OAUTH_MINUTES * 60,
        path=OAUTH_COOKIE_PATH,
        httponly=True,
        secure=(s.public_url or "").startswith("https://"),
        samesite="lax",
    )
    return resp


def _go(url: str) -> RedirectResponse:
    resp = RedirectResponse(url, status_code=302)
    resp.delete_cookie(OAUTH_COOKIE, path=OAUTH_COOKIE_PATH)
    return resp


@router.get("/auth/google/callback")
def google_callback(
    request: Request, code: str | None = None, state: str | None = None, error: str | None = None
) -> RedirectResponse:
    _require_google()
    s = get_settings()
    failed = f"{s.public_url}/login?error=google"
    try:
        _google_limit.check(client_ip(request))
        raw = request.cookies.get(OAUTH_COOKIE)
        if error or not code or not state or not raw:
            return _go(failed)
        saved = read_purpose_token(raw, "google_oauth")
        if not hmac.compare_digest(str(saved.get("state", "")), state):
            return _go(failed)
        claims = _verify_id_token(_exchange_code(code, str(saved["verifier"])), str(saved["nonce"]))
        email = _email(str(claims["email"]))
        name = str(claims.get("name") or email.split("@")[0])[:200]
        nxt = safe_next(saved.get("next"))
        with global_session() as db:
            user = _user_by_email(db, email)
            if user is not None and user.is_active:
                try:
                    body = login_response(db, user)
                except Forbidden:
                    return _go(f"{s.public_url}/login?error=no_account")
                return _go(f"{s.public_url}/auth/callback#{urlencode({'token': body['token'], 'next': nxt})}")
        if user is None and s.allow_signup:
            ticket = issue_purpose_token("google_signup", {"email": email, "name": name}, TICKET_MINUTES)
            return _go(f"{s.public_url}/signup#{urlencode({'google': ticket, 'email': email, 'name': name})}")
        return _go(f"{s.public_url}/login?error=no_account")
    except (HelmosError, httpx.HTTPError, jwt.PyJWTError, ValueError, KeyError) as exc:
        log.warning("Google sign-in failed: %s", type(exc).__name__)
        return _go(failed)
