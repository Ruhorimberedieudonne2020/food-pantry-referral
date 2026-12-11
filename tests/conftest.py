import os
import tempfile
from pathlib import Path

# Point the app at a throwaway database before any pantry module loads:
# SQLite by default, or PostgreSQL (as on RDS) if TEST_DATABASE_URL is set, e.g.
#   TEST_DATABASE_URL=postgresql+psycopg://postgres:pw@localhost:55432/postgres
_TMP = Path(tempfile.mkdtemp()) / "test.db"
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", f"sqlite:///{_TMP}")
os.environ["VLLM_BASE_URL"] = "http://127.0.0.1:9/v1"  # never reached in tests

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from pantry import db as dbmod  # noqa: E402
from pathlib import Path  # noqa: E402

from pantry.cli import seed_directory  # noqa: E402
from pantry.llm import Generation  # noqa: E402
from pantry.main import app  # noqa: E402
from pantry.models import ROLE_ADMIN, User  # noqa: E402
from pantry.routes_referrals import get_generator  # noqa: E402
from pantry.security import hash_password  # noqa: E402

ADMIN = ("admin", "admin-pass")
VOLUNTEER = ("vol1", "vol-pass")
SAMPLE_DIRECTORY = Path(__file__).with_name("sample_directory.json")


def fake_generator(rows, neighborhood, day_name):
    """Stands in for vLLM: writes a correct sheet from the rows it is given."""
    lines = [f"{len(rows)} pantries near {neighborhood} are open on {day_name}."]
    for i, r in enumerate(rows, 1):
        lines.append(f"{i}. {r.name}. {r.address}. Phone {r.phone}. Opens {r.opens_at.hour % 12}:{r.opens_at.minute:02d} p.m.")
    return Generation("\n".join(lines), "fake-model", 42, 100, 50)


@pytest.fixture()
def fresh_db():
    dbmod.Base.metadata.drop_all(dbmod.engine)
    dbmod.init_db()
    with dbmod.SessionLocal() as s:
        seed_directory(s, SAMPLE_DIRECTORY)  # fixed made-up rows, so tests don't depend on real listings
        s.add(User(username=ADMIN[0], password_hash=hash_password(ADMIN[1]), role=ROLE_ADMIN))
        s.commit()
    yield


@pytest.fixture()
def make_client(fresh_db):
    app.dependency_overrides[get_generator] = lambda: fake_generator
    clients = []

    def _make() -> TestClient:
        c = TestClient(app, follow_redirects=False)
        clients.append(c)
        return c

    yield _make
    app.dependency_overrides.clear()


def login(client: TestClient, username: str, password: str):
    return client.post("/login", data={"username": username, "password": password})


@pytest.fixture()
def admin(make_client):
    c = make_client()
    assert login(c, *ADMIN).status_code == 303
    return c


@pytest.fixture()
def volunteer(admin, make_client):
    r = admin.post("/admin/users", data={"full_name": "Test Volunteer", "username": VOLUNTEER[0], "password": VOLUNTEER[1], "confirm": VOLUNTEER[1]})
    assert r.status_code == 303
    c = make_client()  # a separate browser session
    assert login(c, *VOLUNTEER).status_code == 303
    return c
