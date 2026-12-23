"""Sessions that can be ended, cookies for the web app, limits that survive a restart, and whose
address counts behind a proxy."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from helmos.api import limits
from helmos.api.app import create_app
from helmos.api.deps import CSRF_COOKIE
from helmos.config import Settings, get_settings
from helmos.kernel import sessions
from helmos.kernel.models import SignIn, User
from helmos.kernel.security import issue_purpose_token, password_fingerprint

from .conftest import PASSWORD, clear_limits, signed_in

WEB = {"X-Helmos-Client": "web", "User-Agent": "Mozilla/5.0 (Linux; Android 15) Chrome/140.0 Mobile Safari/537.36"}
COOKIE = "__Host-helmos_session"


@pytest.fixture
def https(monkeypatch):
    clear_limits()
    monkeypatch.setenv("HELMOS_PUBLIC_URL", "https://testserver")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def web(company, https) -> TestClient:
    """The web app in a browser, signed in as the sales person."""
    company.session.commit()
    c = TestClient(create_app(), base_url="https://testserver")
    r = c.post("/api/auth/login", headers=WEB, json={"email": email(company), "password": PASSWORD})
    assert r.status_code == 200, r.text
    c.login = r  # type: ignore[attr-defined]
    return c


def email(company, who: str = "sales_exec") -> str:
    return company.session.get(User, company.users[who]).email


def test_the_web_app_gets_cookies_and_never_a_token(web):
    assert "token" not in web.login.json()
    cookies = {v.split("=", 1)[0]: v for v in web.login.headers.get_list("set-cookie")}
    assert set(cookies) == {COOKIE, CSRF_COOKIE}
    for flag in ("HttpOnly", "Secure", "SameSite=lax", "Path=/"):
        assert flag in cookies[COOKIE], flag
    assert "HttpOnly" not in cookies[CSRF_COOKIE] and "Domain" not in cookies[COOKIE]
    assert web.get("/api/auth/me").json()["roles"] == ["sales_exec"]


def test_a_change_needs_the_csrf_header(web):
    new = {"name": "Konkan Retail LLP", "state_code": "27"}
    r = web.post("/api/commands/o2c.create_customer", json=new)
    assert r.status_code == 403 and "web app" in r.json()["message"]
    r = web.post("/api/commands/o2c.create_customer", json=new, headers={"X-CSRF-Token": "0" * 64})
    assert r.status_code == 403
    r = web.post("/api/commands/o2c.create_customer", json=new, headers={"X-CSRF-Token": web.cookies[CSRF_COOKIE]})
    assert r.status_code == 200, r.text


def test_a_csrf_token_from_another_session_is_refused(web, company):
    other = TestClient(web.app, base_url="https://testserver")
    other.post("/api/auth/login", headers=WEB, json={"email": email(company, "accountant"), "password": PASSWORD})
    r = web.post("/api/auth/logout", headers={"X-CSRF-Token": other.cookies[CSRF_COOKIE]})
    assert r.status_code == 403


def test_signing_out_ends_the_session_on_the_server(web):
    kept = dict(web.cookies)
    r = web.post("/api/auth/logout", headers={"X-CSRF-Token": web.cookies[CSRF_COOKIE]})
    assert r.status_code == 200 and COOKIE not in web.cookies
    thief = TestClient(web.app, base_url="https://testserver", cookies=kept)
    assert thief.get("/api/auth/me").status_code == 401


def test_a_new_password_signs_everyone_out(web, company):
    token = signed_in(company, "sales_exec")
    other = signed_in(company, "accountant")
    assert web.get("/api/auth/me", headers=token).status_code == 200
    u = company.session.get(User, company.users["sales_exec"])
    link = issue_purpose_token("reset", {"sub": str(u.id), "fp": password_fingerprint(u.password_hash)}, 30)
    r = web.post("/api/auth/password/reset", json={"token": link, "password": "a-brand-new-password"})
    assert r.status_code == 200, r.text
    assert web.get("/api/auth/me").status_code == 401  # the browser
    fresh = TestClient(web.app, base_url="https://testserver")
    assert fresh.get("/api/auth/me", headers=token).status_code == 401  # and a script
    assert fresh.get("/api/auth/me", headers=other).status_code == 200  # nobody else


def test_people_see_and_end_their_own_sessions(web, company):
    phone = signed_in(company, "sales_exec")
    theirs = signed_in(company, "accountant")
    csrf = {"X-CSRF-Token": web.cookies[CSRF_COOKIE]}
    rows = web.get("/api/auth/sessions").json()
    assert len(rows) == 2 and [r["device"] for r in rows if r["current"]] == ["Chrome on Android"]
    with_token = company.session.execute(
        select(SignIn.id).where(SignIn.user_id == company.users["accountant"])
    ).scalars()
    assert web.post(f"/api/auth/sessions/{next(iter(with_token))}/end", headers=csrf).status_code == 404
    assert web.post("/api/auth/sessions/end-others", headers=csrf).json() == {"ended": 1}
    fresh = TestClient(web.app, base_url="https://testserver")
    assert fresh.get("/api/auth/me", headers=phone).status_code == 401
    assert fresh.get("/api/auth/me", headers=theirs).status_code == 200
    assert web.get("/api/auth/me").status_code == 200


def test_an_admin_can_sign_someone_out_and_removal_does_too(company):
    c = TestClient(create_app())
    a, b = signed_in(company, "sales_exec"), signed_in(company, "accountant")
    who = {k: str(company.users[k]) for k in ("sales_exec", "accountant")}
    assert (
        company.do("admin", "access.sign_out_member", {"user_id": who["sales_exec"], "reason": "lost phone"})["ended"]
        == 1
    )
    company.do("admin", "access.remove_member", {"user_id": who["accountant"], "reason": "left the firm"})
    company.session.commit()
    assert c.get("/api/auth/me", headers=a).status_code == 401 and c.get("/api/auth/me", headers=b).status_code == 401


def test_an_expired_session_is_refused(company):
    h = signed_in(company, "viewer")
    company.session.execute(text("UPDATE sessions SET expires_at = now() - interval '1 second'"))
    company.session.commit()
    assert TestClient(create_app()).get("/api/auth/me", headers=h).status_code == 401


def test_demo_visitors_cannot_see_or_end_each_other(company, monkeypatch):
    from helmos.api import auth

    monkeypatch.setattr(auth, "is_demo_user", lambda *_: True)
    c = TestClient(create_app())
    a, b = signed_in(company, "viewer"), signed_in(company, "viewer")
    rows = c.get("/api/auth/sessions", headers=a).json()
    assert len(rows) == 1 and rows[0]["current"]
    mine = c.get("/api/auth/sessions", headers=b).json()[0]["id"]
    assert c.post("/api/auth/sessions/end-others", headers=a).status_code == 403
    assert c.post(f"/api/auth/sessions/{mine}/end", headers=a).status_code == 403


def test_device_labels_say_little():
    f = sessions.device_label
    assert f("Mozilla/5.0 (iPhone; CPU iPhone OS 19_0) Version/19.0 Mobile Safari/604.1") == "Safari on iPhone"
    assert f("Mozilla/5.0 (Windows NT 10.0) Chrome/140.0 Safari/537.36 Edg/140.0") == "Edge on Windows"
    assert f("python-httpx/0.28") == "python-httpx" and f(None) == "Unknown device"


# ------------------------------------------------------------------ limits and addresses


def test_a_limit_outlives_the_process_and_names_nobody():
    clear_limits()
    first = limits.RateLimiter("t", limit=2, window_s=60)
    first.check("eidaan@example.com")
    first.check("eidaan@example.com")
    again = limits.RateLimiter("t", limit=2, window_s=60)  # a restarted server
    with pytest.raises(limits.TooMany):
        again.check("eidaan@example.com")
    again.check("mansi@example.com")
    from helmos.db import global_session

    with global_session() as s:
        keys = " ".join(s.execute(text("SELECT key FROM rate_limits")).scalars())
        assert "example" not in keys
        s.execute(text("UPDATE rate_limits SET window_start = now() - interval '61 seconds'"))
    again.check("eidaan@example.com")  # a new window


def req(peer: str, *forwarded: str):
    return SimpleNamespace(
        client=SimpleNamespace(host=peer), headers=SimpleNamespace(getlist=lambda _: list(forwarded))
    )


def test_only_the_named_proxy_is_believed(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "trusted_proxies", "caddy,10.1.0.0/16")
    monkeypatch.setattr(limits, "_hosts", {})
    monkeypatch.setattr(
        limits.socket, "getaddrinfo", lambda h, _: [(0, 0, 0, "", ("172.18.0.5", 0))] if h == "caddy" else []
    )
    ip = limits.client_ip
    assert ip(req("172.18.0.5", "203.0.113.7")) == "203.0.113.7"
    # What the visitor wrote in the header themselves is to the left, and ignored.
    assert ip(req("172.18.0.5", "1.1.1.1, 203.0.113.7")) == "203.0.113.7"
    assert ip(req("172.18.0.5", "203.0.113.7, 10.1.2.3")) == "203.0.113.7"
    # Someone who reaches the API without the proxy cannot pretend to be another address.
    assert ip(req("198.51.100.9", "203.0.113.7")) == "198.51.100.9"
    assert ip(req("172.18.0.6", "203.0.113.7")) == "172.18.0.6"  # another container
    assert ip(req("172.18.0.5")) == "172.18.0.5"
    monkeypatch.setattr(s, "trusted_proxies", "")
    assert ip(req("172.18.0.5", "203.0.113.7")) == "172.18.0.5"


def test_trusting_everyone_is_refused(monkeypatch):
    for bad in ("*", "0.0.0.0/0", "caddy,::/0"):
        monkeypatch.setenv("HELMOS_TRUSTED_PROXIES", bad)
        with pytest.raises(ValueError, match="must name the proxy"):
            Settings()


# ------------------------------------------------------------------ what production refuses

GOOD = "7f3b9c1de5a84620b7c9d2e1f0a3b4c57f3b9c1de5a84620b7c9d2e1f0a3b4c5"


def test_production_refuses_the_example_secret():
    from helmos.config import REPO_ROOT

    example = next(
        ln.split("=", 1)[1]
        for ln in (REPO_ROOT / ".env.example").read_text().splitlines()
        if ln.startswith("HELMOS_SECRET_KEY=")
    )
    for key in (example, "a" * 40, "please-CHANGE_ME-0123456789abcdefghij"):
        for bootstrap in (False, True):
            with pytest.raises(RuntimeError, match="example value"):
                Settings(
                    env="prod", secret_key=key, auto_bootstrap=bootstrap, public_url="https://x.example"
                ).assert_safe_for_production()
    Settings(env="prod", secret_key=GOOD, public_url="https://x.example").assert_safe_for_production()
    Settings(env="dev", secret_key=example).assert_safe_for_production()


def test_only_the_demo_may_run_without_https():
    with pytest.raises(RuntimeError, match="needs HTTPS"):
        Settings(env="prod", secret_key=GOOD, public_url="http://203.0.113.7").assert_safe_for_production()
    demo = Settings(env="prod", secret_key=GOOD, public_url="http://203.0.113.7", demo_mode=True, allow_signup=True)
    demo.assert_safe_for_production()
    assert not demo.signup_open  # a company made here would send its password in the clear
    assert Settings(env="prod", secret_key=GOOD, public_url="https://x.example", allow_signup=True).signup_open
