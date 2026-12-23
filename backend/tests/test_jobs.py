"""The queue: work survives a crash, is tried again, takes effect once, and stays in its company."""

from __future__ import annotations

import threading
import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from helmos import mailer, ops, tasks
from helmos.api.app import create_app
from helmos.db import global_session, tenant_session
from helmos.kernel import jobs
from helmos.kernel.base import utcnow
from helmos.kernel.errors import InvalidState
from helmos.kernel.models import Job, SystemEvent
from helmos.modules.o2c.models import Customer

from .conftest import signed_in


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    """No jobs left over from other tests, no worker, and alerts caught instead of sent."""
    with jobs.worker_session() as s:
        s.execute(text("DELETE FROM jobs"))
    with global_session() as s:
        s.execute(text("DELETE FROM system_events"))
    sent: list[str] = []
    monkeypatch.setattr(ops, "send_alert", lambda title, detail: sent.append(title))
    return sent


@pytest.fixture
def kind(monkeypatch):
    """A job kind for one test: ``kind(fn)`` registers it as ``t.job``."""

    def _add(fn, *, max_attempts=3, lease_s=600):
        monkeypatch.setitem(jobs.KINDS, "t.job", jobs.Kind("t.job", fn, "Test job", max_attempts, lease_s))

    return _add


def add(company, payload=None, **kw) -> uuid.UUID:
    with tenant_session(company.tenant_id) as s:
        jid = jobs.enqueue(s, "t.job", payload, tenant_id=company.tenant_id, **kw)
    assert jid
    return jid


def job(jid: uuid.UUID) -> Job:
    with jobs.worker_session() as s:
        return s.get(Job, jid)


def make_due(jid: uuid.UUID) -> None:
    with jobs.worker_session() as s:
        s.execute(
            text("UPDATE jobs SET run_at = now() - interval '1 second', lease_until = NULL WHERE id = :i"), {"i": jid}
        )


def customer(run: jobs.Run, name: str) -> None:
    n = run.session.execute(select(func.count()).select_from(Customer)).scalar_one()
    run.session.add(Customer(tenant_id=run.tenant_id, code=f"J{n:03d}", name=name, state_code="27"))
    run.session.flush()


def customers(company) -> int:
    with tenant_session(company.tenant_id) as s:
        return s.execute(select(func.count()).select_from(Customer)).scalar_one()


def test_a_job_and_its_changes_are_saved_together(company, kind):
    kind(lambda run: customer(run, "Made by a job") or {"n": 1})
    company.session.commit()
    jid = add(company)
    assert jobs.drain() == {"done": 1, "failed": 0, "waiting": 0}
    j = job(jid)
    assert j.status == "done" and j.result == {"n": 1} and j.attempts == 1 and customers(company) == 1


def test_a_job_of_a_change_that_was_undone_never_exists(company, kind):
    kind(lambda run: None)
    company.session.commit()
    with pytest.raises(RuntimeError), tenant_session(company.tenant_id) as s:
        jobs.enqueue(s, "t.job", tenant_id=company.tenant_id)
        raise RuntimeError("the sale was not saved")
    assert jobs.waiting() == 0


def test_a_failure_is_undone_tried_again_and_then_reported(company, kind, quiet):
    def fails(run):
        customer(run, "Half done")
        raise ValueError("could not reach eidaan@example.com on 9876543210")

    kind(fails, max_attempts=3)
    company.session.commit()
    jid = add(company)
    pauses = []
    for n in (1, 2):
        assert jobs.drain(limit=1)["failed"] == 1
        j = job(jid)
        assert j.status == "queued" and j.attempts == n and not quiet
        pauses.append((j.run_at - utcnow()).total_seconds())
        assert jobs.claim() is None  # not before its pause is over
        make_due(jid)
    assert 20 < pauses[0] < 40 and 50 < pauses[1] < 75
    jobs.drain(limit=1)
    j = job(jid)
    assert j.status == "failed" and j.attempts == 3 and customers(company) == 0
    assert "example.com" not in j.last_error and "9876543210" not in j.last_error and "ValueError" in j.last_error
    assert quiet == ["A background job failed: Test job"]


def test_giving_up_stops_at_once(company, kind, quiet):
    def no(run):
        raise jobs.GiveUp("too late to matter")

    kind(no)
    company.session.commit()
    jid = add(company)
    jobs.drain()
    assert job(jid).status == "failed" and job(jid).attempts == 1 and len(quiet) == 1


def test_a_crashed_worker_loses_nothing(company, kind, quiet):
    kind(lambda run: customer(run, "After the crash"), max_attempts=2, lease_s=60)
    company.session.commit()
    jid = add(company)
    assert jobs.claim() is not None  # and the server loses power here
    assert jobs.claim() is None  # still leased, so nobody else takes it
    with jobs.worker_session() as s:
        s.execute(text("UPDATE jobs SET lease_until = now() - interval '1 second'"))
    assert jobs.drain()["done"] == 1
    assert job(jid).attempts == 2 and customers(company) == 1
    # A job that takes the server down every time is given up, not repeated for ever.
    bad = add(company)
    for _ in range(2):
        assert jobs.claim() is not None
        with jobs.worker_session() as s:
            s.execute(text("UPDATE jobs SET lease_until = now() - interval '1 second' WHERE id = :i"), {"i": bad})
    assert jobs.claim() is None
    assert job(bad).status == "failed" and "stopped while" in job(bad).last_error and len(quiet) == 1


def test_a_slow_worker_that_lost_its_job_changes_nothing(company, kind):
    kind(lambda run: customer(run, "Only once"))
    company.session.commit()
    add(company)
    slow = jobs.claim()
    with jobs.worker_session() as s:
        s.execute(text("UPDATE jobs SET lease_until = now() - interval '1 second'"))
    fast = jobs.claim()
    assert slow.id == fast.id and slow.lease_id != fast.lease_id
    assert jobs.perform(fast) and not jobs.perform(slow)
    assert customers(company) == 1


def test_many_workers_share_the_work_without_overlap(company, kind):
    kind(lambda run: customer(run, f"C {run.payload['n']}"))
    company.session.commit()
    ids = [add(company, {"n": n}) for n in range(12)]
    got: list[uuid.UUID] = []
    gate = threading.Barrier(4)

    def work():
        gate.wait()
        while (c := jobs.claim()) is not None:
            got.append(c.id)

    ts = [threading.Thread(target=work) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(got, key=str) == sorted(ids, key=str)


def test_the_same_request_is_one_job(company, kind):
    kind(lambda run: None)
    company.session.commit()
    with tenant_session(company.tenant_id) as s:
        a = jobs.enqueue(s, "t.job", tenant_id=company.tenant_id, dedupe_key=f"k:{company.tenant_id}")
        b = jobs.enqueue(s, "t.job", tenant_id=company.tenant_id, dedupe_key=f"k:{company.tenant_id}")
    assert a and b is None


def test_a_company_sees_only_its_own_jobs(make_company, kind):
    a, b = make_company(), make_company()
    kind(lambda run: None)
    a.session.commit()
    b.session.commit()
    add(a)
    with jobs.worker_session() as s:
        jobs.enqueue(s, "t.job")  # the server's own
    with tenant_session(b.tenant_id) as s:
        assert s.execute(text("SELECT count(*) FROM jobs")).scalar_one() == 0
        assert s.execute(text("UPDATE jobs SET status = 'cancelled'")).rowcount == 0
    with global_session() as s:
        assert s.execute(text("SELECT count(*) FROM jobs")).scalar_one() == 0
    with pytest.raises(Exception, match="row-level security"), tenant_session(b.tenant_id) as s:
        jobs.enqueue(s, "t.job", tenant_id=a.tenant_id)
    # The worker's right ends with its transaction: a pooled connection does not keep it.
    with global_session() as s:
        assert s.execute(text("SELECT coalesce(current_setting('app.worker', true), '')")).scalar_one() != "on"


def test_the_screen_and_its_buttons(company, kind, quiet):
    kind(lambda run: (_ for _ in ()).throw(RuntimeError("nope")), max_attempts=1)
    company.session.commit()
    jid = add(company)
    jobs.drain()
    c = TestClient(create_app())
    body = c.get("/api/jobs?status=failed", headers=signed_in(company, "admin")).json()
    assert body["counts"] == {"failed": 1} and body["jobs"][0]["label"] == "Test job"
    assert c.get("/api/jobs", headers=signed_in(company, "sales_exec")).status_code == 403
    assert company.do("admin", "jobs.retry", {"job_id": str(jid)})["status"] == "queued"
    with pytest.raises(InvalidState):
        company.do("admin", "jobs.retry", {"job_id": str(jid)})
    assert company.do("admin", "jobs.cancel", {"job_id": str(jid)})["status"] == "cancelled"


def test_payroll_errors_stay_with_people_who_see_pay(company):
    company.session.commit()
    with tenant_session(company.tenant_id) as s:
        s.add(
            Job(
                tenant_id=company.tenant_id,
                kind="agents.run",
                payload={"agent": "payroll_prep"},
                status="failed",
                attempts=4,
                max_attempts=4,
                run_at=utcnow(),
                last_error="Mansi earns 43210",
                requested_by="system:system",
            )
        )
    c = TestClient(create_app())
    assert "43210" in c.get("/api/jobs", headers=signed_in(company, "admin")).text
    assert "43210" not in c.get("/api/jobs", headers=signed_in(company, "viewer")).text


# ------------------------------------------------------------------ Helmos's own jobs


def test_the_reset_link_is_never_stored_and_sent_once(company, monkeypatch):
    out: list[dict] = []
    answers = [False, True]
    monkeypatch.setattr(
        mailer, "send", lambda to, subj, body, key=None: out.append({"body": body, "key": key}) or answers.pop(0)
    )
    company.session.commit()
    jid = tasks.queue_reset_email(company.users["viewer"])
    jobs.drain(limit=1)
    j = job(jid)
    assert j.status == "queued" and "token" not in str(j.payload) + str(j.last_error)
    make_due(jid)
    jobs.drain()
    assert job(jid).status == "done" and len(out) == 2
    assert out[0]["key"] == out[1]["key"] == str(jid)  # the provider drops a repeat of the same key
    with jobs.worker_session() as s:
        old = jobs.enqueue(
            s,
            "auth.reset_email",
            {"user_id": str(company.users["viewer"]), "asked_at": (utcnow() - timedelta(hours=2)).isoformat()},
        )
    jobs.drain()
    assert job(old).status == "failed" and len(out) == 2


def test_the_daily_round_once_a_day(company, monkeypatch):
    company.session.commit()
    first = tasks.queue_daily(tenant_ids=[company.tenant_id])
    assert first >= 5 and tasks.queue_daily(tenant_ids=[company.tenant_id]) == 0
    w = tasks.Worker()
    monkeypatch.setattr(tasks, "queue_daily", lambda day: 0)
    n = 0
    while w.tick():
        n += 1
    assert n == first and jobs.waiting() == 0 and ops.worker_seen_s() is not None
    with global_session() as s:
        s.execute(text("UPDATE system_events SET last_at = now() - interval '10 minutes'"))
    assert ops.worker_seen_s() is None


def test_the_same_trouble_alerts_once(quiet):
    for _ in range(3):
        ops.record("backup", "The backup failed", key="x")
    ops.record("backup", "The backup is fine", level="info")
    assert quiet == ["The backup failed"]
    with global_session() as s:
        assert s.execute(select(SystemEvent.count).where(SystemEvent.title == "The backup failed")).scalar_one() == 3
