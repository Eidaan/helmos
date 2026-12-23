"""Request ids, logs that name nobody, safe headers, the readiness check and the server's own events."""

from __future__ import annotations

import json
import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from helmos import integrity, logs, ops
from helmos.api import routes
from helmos.api.app import create_app
from helmos.db import global_session

from .conftest import signed_in


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(), raise_server_exceptions=False)


def lines(caplog) -> list[dict]:
    f = logs.JsonFormatter()
    return [json.loads(f.format(r)) for r in caplog.records if r.name.startswith("helmos")]


def test_every_answer_carries_a_request_id_and_safe_headers(client):
    r = client.get("/api/health")
    assert len(r.headers["x-request-id"]) == 16
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store" and "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert (
        client.get("/api/health", headers={"X-Request-ID": "from-the-proxy-1"}).headers["x-request-id"]
        == "from-the-proxy-1"
    )
    bad = client.get("/api/health", headers={"X-Request-ID": 'x" injected'}).headers["x-request-id"]
    assert "injected" not in bad


def test_the_request_line_has_the_route_and_not_the_address(company, client, caplog):
    h = signed_in(company, "admin")
    with caplog.at_level(logging.INFO, "helmos.api"):
        client.get("/api/customers?q=Mansi%20Tea%20House", headers=h)
        client.get("/api/inbox/7d1f8a52-0000-4000-8000-000000000000", headers=h)
    said = json.dumps(lines(caplog))
    assert "Mansi" not in said and "7d1f8a52" not in said
    assert [x["path"] for x in lines(caplog)] == ["/api/customers", "/api/inbox/{item_id}"]


def test_a_crash_is_reported_without_what_was_typed(company, client, caplog, monkeypatch):
    def boom(*a, **k):
        raise ValueError("duplicate for eidaan@example.com, account 50100234567891")

    monkeypatch.setattr(routes.Q, "list_customers", boom)
    alerts = []
    monkeypatch.setattr(ops, "send_alert", lambda t, d: alerts.append((t, d)))
    with global_session() as s:
        s.execute(text("DELETE FROM system_events"))
    with caplog.at_level(logging.INFO, "helmos.api"):
        r = client.get("/api/customers", headers=signed_in(company, "admin"))
    rid = r.headers["x-request-id"]
    assert r.status_code == 500 and rid in r.json()["message"] and r.json()["details"]["request_id"] == rid
    said = json.dumps(lines(caplog)) + json.dumps(alerts) + r.text
    assert "eidaan@example.com" not in said and "50100234567891" not in said
    crash = next(x for x in lines(caplog) if x["level"] == "error")
    assert crash["error"] == "ValueError" and any("routes.py" in t for t in crash["trace"])
    assert len(alerts) == 1 and alerts[0][0].startswith("ValueError in") and alerts[0][1]["last_request"] == rid
    client.get("/api/customers", headers=signed_in(company, "admin"))
    assert len(alerts) == 1  # the same crash again is counted, not sent again
    assert next(e for e in ops.events() if e.kind == "error").count == 2


def test_log_messages_are_masked():
    assert "eidaan" not in logs.scrub("login failed for eidaan@example.com")
    r = logging.LogRecord("helmos.x", logging.INFO, "", 0, "call %s", ("9876543210",), None)
    assert "9876543210" not in logs.JsonFormatter().format(r)


def test_ready_says_whether_the_migrations_are_in(client, monkeypatch):
    ok = client.get("/api/ready")
    assert ok.status_code == 200 and ok.json()["schema"] is True
    monkeypatch.setattr(ops, "schema_state", lambda: {"ok": False})
    assert client.get("/api/ready").status_code == 503

    def down():
        raise ConnectionError

    monkeypatch.setattr(ops, "schema_state", down)
    r = client.get("/api/ready")
    assert r.status_code == 503 and r.json()["database"] is False


def test_a_newer_database_is_fine_for_a_moment_and_an_unknown_one_is_not():
    assert ops.is_newer("9999") and not ops.is_newer("0001") and not ops.is_newer(None) and not ops.is_newer("0000x")


def test_the_versioned_address_is_the_same_api(company, client):
    h = signed_in(company, "admin")
    assert client.get("/api/v1/customers", headers=h).json() == client.get("/api/customers", headers=h).json()
    assert client.get("/api/v2/customers", headers=h).status_code == 404


def test_the_books_check_finds_what_is_wrong(company, stock):
    company.session.commit()
    good = integrity.company(company.tenant_id)
    assert good["problems"] == [] and good["rows"] > 10
    assert integrity.company(company.tenant_id)["fingerprint"] == good["fingerprint"]
    company.session.execute(text("SET LOCAL helmos.allow_purge = 'on'"))
    company.session.execute(text("DELETE FROM audit_events WHERE seq = 2"))
    company.session.commit()
    bad = integrity.company(company.tenant_id)
    assert any("audit chain" in p for p in bad["problems"]) and bad["fingerprint"] != good["fingerprint"]
