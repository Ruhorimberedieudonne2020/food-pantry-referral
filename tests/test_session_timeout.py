"""Inactivity timeout: a session unused for SESSION_IDLE_MINUTES (30) stops
working on the server and is revoked; activity keeps it alive; the fixed
SESSION_HOURS expiry still applies; checking the time left is not activity."""

from datetime import timedelta

from sqlalchemy import select

from pantry import db as dbmod
from pantry.models import AuthSession, User, utcnow

from .conftest import VOLUNTEER


def _volunteer_session():
    with dbmod.SessionLocal() as s:
        uid = s.scalar(select(User.id).where(User.username == VOLUNTEER[0]))
        return s.scalars(select(AuthSession).where(AuthSession.user_id == uid)).all()[-1].id


def _set(session_id, **fields):
    with dbmod.SessionLocal() as s:
        row = s.get(AuthSession, session_id)
        for k, v in fields.items():
            setattr(row, k, v)
        s.commit()


def _get(session_id):
    with dbmod.SessionLocal() as s:
        return s.get(AuthSession, session_id)


def test_idle_session_is_refused_and_revoked(volunteer):
    sid = _volunteer_session()
    _set(sid, last_seen_at=utcnow() - timedelta(minutes=31))
    r = volunteer.get("/dashboard")
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert volunteer.post("/chat", json={"message": "hi"}).status_code == 401
    assert _get(sid).revoked_at is not None                          # cannot come back
    _set(sid, last_seen_at=utcnow())                                  # even if the clock were reset
    assert volunteer.get("/dashboard").status_code == 303


def test_activity_keeps_the_session_alive(volunteer):
    sid = _volunteer_session()
    _set(sid, last_seen_at=utcnow() - timedelta(minutes=29))
    assert volunteer.get("/dashboard").status_code == 200
    seen = _get(sid).last_seen_at
    seen = seen if seen.tzinfo else seen.replace(tzinfo=utcnow().tzinfo)
    assert utcnow() - seen < timedelta(seconds=5)                     # refreshed by the request


def test_fixed_expiry_still_applies_to_active_sessions(volunteer):
    sid = _volunteer_session()
    _set(sid, expires_at=utcnow() - timedelta(seconds=1), last_seen_at=utcnow())
    assert volunteer.get("/dashboard").status_code == 303


def test_status_does_not_count_as_activity(volunteer):
    sid = _volunteer_session()
    _set(sid, last_seen_at=utcnow() - timedelta(minutes=10))
    d = volunteer.get("/session/status").json()
    assert d["signed_in"] and d["idle_minutes"] == 30 and 19 * 60 <= d["seconds_left"] <= 20 * 60
    seen = _get(sid).last_seen_at
    seen = seen if seen.tzinfo else seen.replace(tzinfo=utcnow().tzinfo)
    assert utcnow() - seen >= timedelta(minutes=9)                    # not refreshed


def test_stay_signed_in_ping_counts_as_activity(volunteer):
    sid = _volunteer_session()
    _set(sid, last_seen_at=utcnow() - timedelta(minutes=28))
    d = volunteer.post("/session/ping").json()
    assert d["seconds_left"] > 29 * 60


def test_status_and_ping_after_timeout(volunteer, make_client):
    sid = _volunteer_session()
    _set(sid, last_seen_at=utcnow() - timedelta(minutes=45))
    assert volunteer.get("/session/status").status_code == 401
    assert volunteer.post("/session/ping").status_code == 401
    assert make_client().get("/session/status").status_code == 401   # no cookie at all


def test_sessions_from_before_the_change_use_sign_in_time(volunteer):
    sid = _volunteer_session()
    _set(sid, last_seen_at=None, created_at=utcnow() - timedelta(minutes=40))
    assert volunteer.get("/dashboard").status_code == 303


def test_login_page_explains_the_timeout(make_client):
    assert "after 30 minutes without activity" in make_client().get("/login?msg=timed-out").text


def test_warning_is_on_signed_in_pages_only(volunteer, make_client):
    assert 'id="idle-warning"' in volunteer.get("/dashboard").text
    assert 'id="idle-warning"' not in make_client().get("/login").text


def test_idle_sessions_leave_the_devices_list(volunteer, make_client):
    from .conftest import login
    other = make_client()
    login(other, *VOLUNTEER)
    with dbmod.SessionLocal() as s:
        uid = s.scalar(select(User.id).where(User.username == VOLUNTEER[0]))
        first = s.scalars(select(AuthSession).where(AuthSession.user_id == uid)).all()[0].id
    _set(first, last_seen_at=utcnow() - timedelta(minutes=50))
    assert other.get("/account").text.count('class="device-icon"') == 1


def test_assistant_explains_being_signed_out(volunteer):
    msg = volunteer.post("/chat", json={"message": "Why was I signed out?"}).json()["messages"][-1]
    assert msg["source"] == "guide" and "30 minutes" in msg["content"] and "Stay signed in" in msg["content"]


def test_session_end_revokes_so_login_page_cannot_revive_it(volunteer):
    sid = _volunteer_session()
    r = volunteer.post("/session/end")
    assert r.status_code == 200 and _get(sid).revoked_at is not None
    assert volunteer.get("/login?msg=timed-out").status_code == 200   # shows the login page, no redirect
    assert volunteer.get("/dashboard").status_code == 303
