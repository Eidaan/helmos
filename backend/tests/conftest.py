from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from decimal import Decimal

import pytest

TEST_DB = os.environ.get("HELMOS_TEST_DATABASE_URL", "postgresql+psycopg://helmos:helmos@localhost:5432/helmos_test")
os.environ["HELMOS_DATABASE_URL"] = TEST_DB
os.environ.setdefault("HELMOS_SECRET_KEY", "test-secret-key-0123456789abcdef-xyz")
os.environ.pop("HELMOS_LLM_BASE_URL", None)

from alembic import command as alembic_command  # noqa: E402
from alembic.config import Config  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from helmos import provisioning  # noqa: E402
from helmos.db import get_engine, session_factory  # noqa: E402
from helmos.kernel import commands as bus  # noqa: E402
from helmos.kernel.context import Ctx, agent_actor  # noqa: E402
from helmos.kernel.identity import load_user_actor  # noqa: E402
from helmos.kernel.settings import load_config  # noqa: E402
from helmos.modules import conn, gl, gst, hr, inv, mfg, o2c, org, p2p, proj, setup  # noqa: E402, F401

HERE = os.path.dirname(__file__)
PASSWORD = "correct-horse-battery"


@pytest.fixture(scope="session", autouse=True)
def migrated() -> None:
    cfg = Config(os.path.join(HERE, "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(HERE, "..", "migrations"))
    cfg.set_main_option("sqlalchemy.url", TEST_DB)
    alembic_command.upgrade(cfg, "head")


@dataclass
class Company:
    tenant_id: uuid.UUID
    users: dict[str, uuid.UUID]
    session: Session

    def ctx(self, who: str = "admin") -> Ctx:
        cfg = load_config(self.session, self.tenant_id)
        if who.startswith("agent:"):
            actor = agent_actor(who.split(":", 1)[1], cfg)
        else:
            actor = load_user_actor(self.session, self.users[who], self.tenant_id, cfg)
        return Ctx(self.session, self.tenant_id, actor, cfg)

    def run(self, who: str, name: str, payload: dict, **kw) -> bus.Outcome:  # type: ignore[no-untyped-def]
        return bus.execute(self.ctx(who), name, payload, **kw)

    def do(self, who: str, name: str, payload: dict) -> dict:  # type: ignore[type-arg]
        out = self.run(who, name, payload)
        assert out.status == "done", out
        return out.result


def clear_limits() -> None:
    """Forget sign-in attempts, so one test's do not count against the next."""
    from sqlalchemy import text

    from helmos.db import global_session

    with global_session() as s:
        s.execute(text("DELETE FROM rate_limits"))


def signed_in(c: Company, who: str) -> dict[str, str]:
    """Headers for ``who``, through a session of their own."""
    from helmos.db import global_session
    from helmos.kernel import sessions

    c.session.commit()
    with global_session() as s:
        token = sessions.start(s, c.users[who], c.tenant_id, device="tests")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def make_company() -> Iterator[Callable[..., Company]]:
    sessions: list[Session] = []

    def _make(pack: str = "trading", state_code: str = "27") -> Company:
        s = session_factory(get_engine())()
        sessions.append(s)
        slug = f"t-{uuid.uuid4().hex[:12]}"
        p = provisioning.create_company(
            s,
            name="Test Traders",
            slug=slug,
            pack=pack,
            admin_email=f"admin@{slug}.test",
            admin_name="Admin",
            admin_password=PASSWORD,
            overrides={"company": {"state_code": state_code}},
        )
        users = {"admin": p.admin_user_id}
        for role in ("finance_head", "sales_exec", "accountant", "sales_manager", "viewer"):
            u = provisioning.ensure_user(s, f"{role}@{slug}.test", role.replace("_", " ").title(), PASSWORD)
            provisioning.add_member(s, p.tenant_id, u, [role])
            users[role] = u.id
        users["finance_head_2"] = provisioning.ensure_user(s, f"fh2@{slug}.test", "Second Finance", PASSWORD).id
        provisioning.add_member(s, p.tenant_id, s.get(provisioning.User, users["finance_head_2"]), ["finance_head"])
        s.commit()
        provisioning.scope(s, p.tenant_id)
        return Company(p.tenant_id, users, s)

    yield _make
    for s in sessions:
        s.rollback()
        s.close()


@pytest.fixture
def company(make_company: Callable[..., Company]) -> Company:
    return make_company()


# A valid GSTIN for Maharashtra (27) and one for Karnataka (29), synthetic.
def gstin(state: str, pan: str = "AABCT1234D") -> str:
    from helmos.modules.o2c.gst import gstin_check_char

    first = f"{state}{pan}1Z"
    return first + gstin_check_char(first)


@pytest.fixture
def stock(company: Company) -> dict[str, str]:
    """A customer in-state, one out of state, and three items."""
    c1 = company.do(
        "admin",
        "o2c.create_customer",
        {
            "name": "Konkan Retail LLP",
            "gstin": gstin("27"),
            "email": "accounts@konkan.example",
            "credit_limit": "500000",
            "payment_terms_days": 30,
            "aliases": ["Konkan"],
        },
    )
    c2 = company.do(
        "admin",
        "o2c.create_customer",
        {
            "name": "Deccan Stores",
            "gstin": gstin("29", "AADCD4321K"),
            "email": "ap@deccan.example",
            "payment_terms_days": 15,
        },
    )
    i1 = company.do(
        "admin",
        "o2c.create_item",
        {"sku": "TEA-500", "name": "Assam tea 500 g", "hsn": "0902", "rate": "240", "gst_rate": "5"},
    )
    i2 = company.do(
        "admin",
        "o2c.create_item",
        {"sku": "MUG-01", "name": "Steel mug", "hsn": "7323", "rate": "199.50", "gst_rate": "18"},
    )
    i3 = company.do(
        "admin",
        "o2c.create_item",
        {"sku": "KETTLE-2L", "name": "Electric kettle 2 L", "hsn": "8516", "rate": "1450", "gst_rate": "18"},
    )
    # Goods in the main warehouse, received a year back so any later document can ship them.
    from datetime import date, timedelta

    se = company.do(
        "admin",
        "inv.create_stock_entry",
        {
            "kind": "receipt",
            "date": (date.today() - timedelta(days=365)).isoformat(),
            "supplier": "Assam Leaf Co",
            "lines": [
                {"sku": "TEA-500", "qty": "1000", "rate": "150"},
                {"sku": "MUG-01", "qty": "1000", "rate": "110"},
                {"sku": "KETTLE-2L", "qty": "200", "rate": "900"},
            ],
        },
    )
    company.do("admin", "inv.submit_stock_entry", {"entry_id": se["id"]})
    return {"c1": c1["id"], "c2": c2["id"], "tea": i1["id"], "mug": i2["id"], "kettle": i3["id"]}


D = Decimal
