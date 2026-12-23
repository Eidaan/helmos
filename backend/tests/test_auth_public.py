"""Public sign-in: providers, the demo, sign-up, password reset by email, Google, and cron."""

from __future__ import annotations

import base64
import hashlib
import time
import uuid
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from helmos.api import auth
from helmos.api.app import create_app
from helmos.config import get_settings
from helmos.kernel.models import AgentRun, User
from helmos.kernel.security import issue_purpose_token, password_fingerprint

from .conftest import PASSWORD, clear_limits

ALL_FLAGS = (
    "HELMOS_DEMO_MODE",
    "HELMOS_ALLOW_SIGNUP",
    "HELMOS_GOOGLE_CLIENT_ID",
    "HELMOS_GOOGLE_CLIENT_SECRET",
    "HELMOS_RESEND_API_KEY",
    "HELMOS_PUBLIC_URL",
    "HELMOS_CRON_SECRET",
    "CRON_SECRET",
)
CLIENT_ID = "test-client.apps.googleusercontent.example"
PUBLIC = "https://helmos.example"


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., None]]:
    """Set sign-in settings for one test; everything goes back afterwards."""
    for k in ALL_FLAGS:
        monkeypatch.delenv(k, raising=False)
    clear_limits()
    get_settings.cache_clear()

    def _set(**values: str) -> None:
        for k, v in values.items():
            monkeypatch.setenv(k, v)
        get_settings.cache_clear()

    yield _set
    get_settings.cache_clear()


@pytest.fixture
def client(company) -> TestClient:  # type: ignore[no-untyped-def]
    company.session.commit()
    return TestClient(create_app(), base_url="https://testserver")


def _email(company, who: str) -> str:  # type: ignore[no-untyped-def]
    return company.session.get(User, company.users[who]).email


def _me(client: TestClient, token: str) -> dict[str, Any]:
    r = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200, r.text
    return r.json()


# ------------------------------------------------------------------ providers and demo


def test_providers_follow_settings(env, client):
    assert client.get("/api/auth/providers").json() == {
        "password": True,
        "google": False,
        "signup": False,
        "demo": False,
        "password_reset_email": False,
    }
    env(
        HELMOS_DEMO_MODE="true",
        HELMOS_ALLOW_SIGNUP="true",
        HELMOS_GOOGLE_CLIENT_ID=CLIENT_ID,
        HELMOS_GOOGLE_CLIENT_SECRET="shh",
        HELMOS_RESEND_API_KEY="re_test",
    )
    assert all(client.get("/api/auth/providers").json().values())


def test_demo_signs_in_as_the_demo_user_without_a_password(env, client, company, monkeypatch):
    assert client.post("/api/auth/demo").status_code == 404  # demo mode off
    env(HELMOS_DEMO_MODE="true")
    slug = client.post("/api/auth/login", json={"email": _email(company, "admin"), "password": PASSWORD}).json()[
        "company"
    ]["slug"]
    monkeypatch.setattr(auth, "DEMO_USER", _email(company, "finance_head"))
    monkeypatch.setattr(auth, "DEMO_SLUG", slug)
    r = client.post("/api/auth/demo")
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"token", "company", "companies"} and body["company"]["slug"] == slug
    me = _me(client, body["token"])
    assert me["roles"] == ["finance_head"] and "kernel.update_settings" not in me["permissions"]
    assert "password" not in r.text.lower()


def test_the_demo_user_is_not_the_administrator():
    from helmos.seed import DEMO_DOMAIN, USERS

    who = auth.DEMO_USER.removesuffix("@" + DEMO_DOMAIN)
    roles = {u: r for u, _, r in USERS}
    assert roles[who] == ["finance_head"]
    assert "admin" not in roles[who]


# ------------------------------------------------------------------ sign-up


def _signup(client: TestClient, **over: Any) -> httpx.Response:
    email = f"owner-{uuid.uuid4().hex[:8]}@newco.example"
    body = {
        "name": "Mansi",
        "email": email,
        "password": "a-long-enough-password",
        "company_name": "Nilgiri Packaging",
        "pack": "trading",
        "state_code": "33",
    } | over
    return client.post("/api/auth/signup", json=body)


def test_signup_creates_a_company_and_its_admin(env, client):
    assert _signup(client).status_code == 404  # sign-up off
    env(HELMOS_ALLOW_SIGNUP="true")
    r = _signup(client)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"token", "company", "companies"}
    assert body["company"]["name"] == "Nilgiri Packaging" and body["company"]["slug"].startswith("nilgiri-packaging")
    me = _me(client, body["token"])
    assert me["roles"] == ["admin"] and me["company"]["pack"] == "trading"
    cfg = client.get("/api/config", headers={"Authorization": f"Bearer {body['token']}"}).json()
    assert cfg["company"]["state_code"] == "33"
    # A second company with the same name gets its own slug.
    again = _signup(client)
    assert again.status_code == 200 and again.json()["company"]["slug"] != body["company"]["slug"]


def test_signup_refuses_a_taken_email_without_naming_the_company(env, client):
    env(HELMOS_ALLOW_SIGNUP="true")
    email = f"mansi-{uuid.uuid4().hex[:8]}@tinware.example"
    assert _signup(client, email=email, company_name="Mysore Tinware").status_code == 200
    r = _signup(client, email=email.upper(), company_name="Another Co")
    assert r.status_code == 409
    assert "Mysore" not in r.text and "already exists" in r.json()["message"]


def test_signup_checks_its_input_and_is_rate_limited(env, client):
    env(HELMOS_ALLOW_SIGNUP="true")
    assert _signup(client, password="short").status_code == 422
    assert _signup(client, pack="nope").status_code == 422
    assert _signup(client, state_code="99").status_code == 422
    assert _signup(client, google_ticket="x" * 20).status_code == 422  # both ways in at once
    clear_limits()
    codes = [_signup(client, password="short").status_code for _ in range(6)]
    assert codes[:5] == [422] * 5 and codes[5] == 429


# ------------------------------------------------------------------ password reset


@pytest.fixture
def outbox(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    sent: list[dict[str, Any]] = []

    def fake_post(url: str, **kw: Any) -> httpx.Response:
        sent.append({"url": url, **kw})
        return httpx.Response(200, json={"id": "email-1"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", fake_post)
    return sent


def _link_token(mail: dict[str, Any]) -> str:
    text = mail["json"]["text"]
    link = next(w for w in text.split() if w.startswith(PUBLIC + "/reset-password?"))
    return parse_qs(urlparse(link).query)["token"][0]


def test_forgot_and_reset_password(env, client, company, outbox):
    email = _email(company, "accountant")
    # Without Resend nothing is sent, and the answer is the same.
    assert client.post("/api/auth/password/forgot", json={"email": email}).json() == {"ok": True}
    assert outbox == []
    env(HELMOS_RESEND_API_KEY="re_test", HELMOS_PUBLIC_URL=PUBLIC)
    assert client.post("/api/auth/password/forgot", json={"email": "nobody@nowhere.example"}).json() == {"ok": True}
    assert outbox == []  # no account, no email, same answer
    assert client.post("/api/auth/password/forgot", json={"email": email.upper()}).json() == {"ok": True}
    assert len(outbox) == 1 and outbox[0]["url"] == "https://api.resend.com/emails"
    assert outbox[0]["headers"]["Authorization"] == "Bearer re_test" and outbox[0]["json"]["to"] == [email]
    token = _link_token(outbox[0])
    # A reset token is not an access token.
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert client.post("/api/auth/password/reset", json={"token": token, "password": "short"}).status_code == 422
    ok = client.post("/api/auth/password/reset", json={"token": token, "password": "a-brand-new-password"})
    assert ok.status_code == 200 and ok.json() == {"ok": True}
    assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 401
    assert client.post("/api/auth/login", json={"email": email, "password": "a-brand-new-password"}).status_code == 200
    # The link works once.
    again = client.post("/api/auth/password/reset", json={"token": token, "password": "yet-another-password"})
    assert again.status_code == 401
    assert (
        client.post("/api/auth/password/reset", json={"token": "x" * 40, "password": "whatever-it-is"}).status_code
        == 401
    )


def test_demo_accounts_cannot_reset_their_password(env, client, company, outbox, monkeypatch):
    env(HELMOS_RESEND_API_KEY="re_test", HELMOS_PUBLIC_URL=PUBLIC)
    slug = client.post("/api/auth/login", json={"email": _email(company, "admin"), "password": PASSWORD}).json()[
        "company"
    ]["slug"]
    monkeypatch.setattr(auth, "DEMO_SLUG", slug)
    email = _email(company, "finance_head")
    assert client.post("/api/auth/password/forgot", json={"email": email}).json() == {"ok": True}
    assert outbox == []
    user = company.session.get(User, company.users["finance_head"])
    forged = issue_purpose_token("reset", {"sub": str(user.id), "fp": password_fingerprint(user.password_hash)}, 30)
    r = client.post("/api/auth/password/reset", json={"token": forged, "password": "a-brand-new-password"})
    assert r.status_code == 403


def test_forgot_password_is_rate_limited(env, client):
    codes = [
        client.post("/api/auth/password/forgot", json={"email": f"x{i}@nowhere.example"}).status_code for i in range(6)
    ]
    assert codes[:5] == [200] * 5 and codes[5] == 429


# ------------------------------------------------------------------ Google


@pytest.fixture
def google(env, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Google configured, with its token endpoint and signing keys faked (no network)."""
    env(HELMOS_GOOGLE_CLIENT_ID=CLIENT_ID, HELMOS_GOOGLE_CLIENT_SECRET="shh", HELMOS_PUBLIC_URL=PUBLIC)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    g = SimpleNamespace(claims={}, posted=[], key=key)

    def id_token(nonce: str) -> str:
        now = int(time.time())
        body = {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "sub": "1234567890",
            "iat": now,
            "exp": now + 600,
            "nonce": nonce,
            "email": "mansi@gmail.example",
            "email_verified": True,
            "name": "Mansi",
        } | g.claims
        return jwt.encode(body, key, algorithm="RS256", headers={"kid": "k1"})

    def fake_post(url: str, **kw: Any) -> httpx.Response:
        g.posted.append({"url": url, **kw})
        return httpx.Response(200, json={"id_token": id_token(g.nonce)}, request=httpx.Request("POST", url))

    jwks = SimpleNamespace(get_signing_key_from_jwt=lambda token: SimpleNamespace(key=key.public_key()))
    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr(auth, "_jwks", lambda: jwks)
    return g


def _start(client: TestClient, g: SimpleNamespace, **params: str) -> dict[str, str]:
    r = client.get("/api/auth/google/start", params=params, follow_redirects=False)
    assert r.status_code == 302, r.text
    loc = urlparse(r.headers["location"])
    assert f"{loc.scheme}://{loc.netloc}{loc.path}" == auth.GOOGLE_AUTH
    q = {k: v[0] for k, v in parse_qs(loc.query).items()}
    g.nonce = q["nonce"]
    return q


def _callback(client: TestClient, **params: str) -> str:
    r = client.get("/api/auth/google/callback", params=params, follow_redirects=False)
    assert r.status_code == 302, r.text
    return r.headers["location"]


def test_google_start_uses_state_nonce_and_pkce(google, client):
    r = client.get("/api/auth/google/start", params={"next": "/inbox"}, follow_redirects=False)
    cookie = r.headers["set-cookie"].lower()
    assert "path=/api/auth/google" in cookie and "httponly" in cookie and "secure" in cookie
    assert "samesite=lax" in cookie
    q = _start(client, google, next="/inbox")
    assert q["client_id"] == CLIENT_ID and q["scope"] == "openid email profile"
    assert q["redirect_uri"] == PUBLIC + "/api/auth/google/callback"
    assert q["code_challenge_method"] == "S256" and q["state"] and q["nonce"]
    saved = auth.read_purpose_token(client.cookies.get(auth.OAUTH_COOKIE), "google_oauth")
    want = base64.urlsafe_b64encode(hashlib.sha256(saved["verifier"].encode()).digest()).rstrip(b"=").decode()
    assert q["code_challenge"] == want and saved["state"] == q["state"] and saved["next"] == "/inbox"
    for bad in ("//evil.example/x", "https://evil.example", "/\\evil.example", "inbox"):
        _start(client, google, next=bad)
        assert auth.read_purpose_token(client.cookies.get(auth.OAUTH_COOKIE), "google_oauth")["next"] == "/"


def test_google_signs_in_an_existing_user(google, client, company):
    google.claims = {"email": _email(company, "sales_exec").upper()}
    q = _start(client, google, next="/inbox")
    loc = _callback(client, code="auth-code", state=q["state"])
    # Straight to the page, with the session in a cookie and no token in the address.
    assert loc == PUBLIC + "/inbox"
    assert client.get("/api/auth/me").json()["roles"] == ["sales_exec"]
    posted = google.posted[-1]
    assert posted["url"] == auth.GOOGLE_TOKEN and posted["data"]["code"] == "auth-code"
    assert posted["data"]["code_verifier"] and posted["data"]["redirect_uri"] == PUBLIC + "/api/auth/google/callback"


def test_google_new_user_goes_to_signup_with_a_ticket(google, client, env):
    q = _start(client, google, intent="signup")
    assert _callback(client, code="c", state=q["state"]) == PUBLIC + "/login?error=no_account"  # sign-up off
    env(HELMOS_ALLOW_SIGNUP="true")
    email = f"eidaan-{uuid.uuid4().hex[:6]}@gmail.example"
    google.claims = {"email": email, "name": "Eidaan"}
    q = _start(client, google, intent="signup")
    loc = _callback(client, code="c", state=q["state"])
    assert loc.startswith(PUBLIC + "/signup#")
    frag = {k: v[0] for k, v in parse_qs(urlparse(loc).fragment).items()}
    assert frag["email"] == email and frag["name"] == "Eidaan"
    r = _signup(client, email=email, password=None, google_ticket=frag["google"], name="Eidaan")
    assert r.status_code == 200, r.text
    assert (
        client.post("/api/auth/login", json={"email": email, "password": "a-long-enough-password"}).status_code == 401
    )
    # The ticket is for that email only.
    other = _signup(client, password=None, google_ticket=frag["google"])
    assert other.status_code == 422
    # Next time Google signs them straight in.
    q = _start(client, google)
    assert _callback(client, code="c", state=q["state"]) == PUBLIC + "/"
    assert client.get("/api/auth/me").json()["user"]["name"] == "Eidaan"


@pytest.mark.parametrize(
    "claims",
    [
        {"nonce": "not-the-one"},
        {"email_verified": False},
        {"aud": "someone-else"},
        {"iss": "https://evil.example"},
        {"exp": int(time.time()) - 3600},
    ],
)
def test_google_rejects_bad_id_tokens(google, client, company, claims):
    google.claims = {"email": _email(company, "sales_exec"), **claims}
    q = _start(client, google)
    assert _callback(client, code="c", state=q["state"]) == PUBLIC + "/login?error=google"


def test_google_rejects_a_wrong_state_or_missing_cookie(google, client):
    _start(client, google)
    assert _callback(client, code="c", state="forged") == PUBLIC + "/login?error=google"
    assert _callback(client, error="access_denied") == PUBLIC + "/login?error=google"
    fresh = TestClient(create_app(), base_url="https://testserver")
    assert _callback(fresh, code="c", state="anything") == PUBLIC + "/login?error=google"


def test_google_endpoints_hide_when_not_configured(env, client):
    assert client.get("/api/auth/google/start", follow_redirects=False).status_code == 404
    assert client.get("/api/auth/google/callback", follow_redirects=False).status_code == 404


# ------------------------------------------------------------------ cron


def test_cron_runs_the_scheduled_agents(env, client, company, monkeypatch):
    from helmos import tasks

    assert client.get("/api/cron/agents").status_code == 404  # no secret set
    env(CRON_SECRET="cron-secret-for-tests")
    assert client.get("/api/cron/agents").status_code == 401
    assert client.get("/api/cron/agents", headers={"Authorization": "Bearer wrong"}).status_code == 401
    # Only this test's company, not every company the test database has collected.
    queue = tasks.queue_daily
    monkeypatch.setattr(tasks, "queue_daily", lambda: queue(tenant_ids=[company.tenant_id]))
    before = company.session.scalar(select(func.count()).select_from(AgentRun))
    h = {"Authorization": "Bearer cron-secret-for-tests"}
    r = client.get("/api/cron/agents", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["queued"] >= 5 and body["done"] >= body["queued"] and body["failed"] == 0 and body["waiting"] == 0
    company.session.rollback()
    ran = set(company.session.scalars(select(AgentRun.agent)))
    assert {"collections", "books_watch", "payables_watch"} <= ran
    assert not ran & {"order_intake", "bill_intake", "ask", "setup"}
    after = company.session.scalar(select(func.count()).select_from(AgentRun))
    assert after == before + body["queued"]
    # Called again the same day, for example after a time-out: nothing runs twice.
    assert client.get("/api/cron/agents", headers=h).json()["queued"] == 0
    company.session.rollback()
    assert company.session.scalar(select(func.count()).select_from(AgentRun)) == after
