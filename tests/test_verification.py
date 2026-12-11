"""Mirrors the "To Verify Your Deployment" steps in the assignment, against
the real app with SQLite and a fake model."""

import builtins
import getpass
import re

from sqlalchemy import func, select

from pantry import cli
from pantry import db as dbmod
from pantry.models import ROLE_ADMIN, Sheet, User

from .conftest import ADMIN, VOLUNTEER, login

HOPE_STREET_TUESDAY = {"neighborhood": "Hope Street", "weekday": "1", "window_start": "17:00", "window_end": "23:59"}


def _user_count(username: str) -> int:
    with dbmod.SessionLocal() as s:
        return s.scalar(select(func.count()).select_from(User).where(User.username == username))


def _generate_and_save(client) -> int:
    r = client.post("/referrals", data=HOPE_STREET_TUESDAY)
    assert r.status_code == 303
    sheet_id = int(re.search(r"/sheets/(\d+)", r.headers["location"]).group(1))
    assert client.post(f"/sheets/{sheet_id}/save").status_code == 303
    return sheet_id


# --- 1. Manage accounts -------------------------------------------------------

def test_create_admin_command_refuses_second_admin(fresh_db, capsys):
    assert cli.cmd_create_admin() == 1
    assert "already exists" in capsys.readouterr().out


def test_create_admin_command_creates_hashed_admin(fresh_db, monkeypatch, capsys):
    with dbmod.SessionLocal() as s:
        s.query(User).delete()
        s.commit()
    monkeypatch.setattr(builtins, "input", lambda _p: "  root  ")
    answers = iter(["pw-12345", "pw-12345"])
    monkeypatch.setattr(getpass, "getpass", lambda _p: next(answers))
    assert cli.cmd_create_admin() == 0
    with dbmod.SessionLocal() as s:
        u = s.scalar(select(User).where(User.username == "root"))
    assert u.role == ROLE_ADMIN
    assert u.password_hash.startswith("$argon2") and "pw-12345" not in u.password_hash


def test_regular_user_cannot_create_or_delete_accounts(volunteer):
    r = volunteer.post("/admin/users", data={"username": "sneaky", "password": "x", "confirm": "x"})
    assert r.status_code == 403
    assert _user_count("sneaky") == 0
    assert volunteer.get("/admin/users").status_code == 403
    with dbmod.SessionLocal() as s:
        admin_id = s.scalar(select(User.id).where(User.username == ADMIN[0]))
    assert volunteer.post(f"/admin/users/{admin_id}/delete").status_code == 403
    assert _user_count(ADMIN[0]) == 1


def test_duplicate_username_is_rejected_with_a_clear_message(admin, volunteer):
    for taken in (VOLUNTEER[0], VOLUNTEER[0].upper(), f"  {VOLUNTEER[0]} "):
        r = admin.post("/admin/users", data={"full_name": "Someone Else", "username": taken, "password": "long-enough-1", "confirm": "long-enough-1"})
        assert r.status_code == 400 and f"The username &#39;{VOLUNTEER[0]}&#39; is already taken" in r.text
    with dbmod.SessionLocal() as s:
        assert s.scalar(select(func.count()).select_from(User).where(func.lower(User.username) == VOLUNTEER[0])) == 1


def test_database_refuses_usernames_differing_only_in_case(admin):
    import pytest
    from sqlalchemy.exc import IntegrityError
    with dbmod.SessionLocal() as s:
        s.add(User(username="ADMIN", password_hash="x", role="user"))      # bypassing the app on purpose
        with pytest.raises(IntegrityError):
            s.commit()


# --- 2. Sign in, logout, and session required ---------------------------------

def test_wrong_password_and_unknown_user_look_the_same(make_client):
    c = make_client()
    a = login(c, ADMIN[0], "wrong")
    b = login(c, "nobody", "wrong")
    assert a.status_code == b.status_code == 401
    assert "Invalid username or password." in a.text and "Invalid username or password." in b.text


def test_logout_then_submitting_input_requires_login(volunteer):
    _generate_and_save(volunteer)
    old_cookie = volunteer.cookies.get("session_token")
    assert volunteer.post("/logout").status_code == 303

    # The browser's cookie is gone ...
    assert volunteer.post("/referrals", data=HOPE_STREET_TUESDAY).status_code == 401
    assert volunteer.get("/referrals").headers["location"] == "/login"
    # ... and a copied token is revoked on the server too.
    volunteer.cookies.set("session_token", old_cookie)
    assert volunteer.post("/referrals", data=HOPE_STREET_TUESDAY).status_code == 401


def test_session_cookie_flags(make_client):
    c = make_client()
    cookie = login(c, *ADMIN).headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie


# --- 3. Generate a result -----------------------------------------------------

def test_only_matching_rows_reach_the_model(volunteer):
    seen = {}

    def spy(rows, neighborhood, day_name):
        seen["names"] = [r.name for r in rows]
        from .conftest import fake_generator
        return fake_generator(rows, neighborhood, day_name)

    from pantry.main import app
    from pantry.routes_referrals import get_generator
    app.dependency_overrides[get_generator] = lambda: spy

    r = volunteer.post("/referrals", data=HOPE_STREET_TUESDAY)
    assert r.status_code == 303
    assert seen["names"] == ["Hope Street Cupboard", "Grace Hall Pantry"]
    page = volunteer.get(r.headers["location"])
    assert "Draft" in page.text and "Grace Hall Pantry" in page.text


def test_no_match_does_not_call_model(volunteer):
    from pantry.main import app
    from pantry.routes_referrals import get_generator

    def boom(*_a):
        raise AssertionError("model should not be called")

    app.dependency_overrides[get_generator] = lambda: boom
    r = volunteer.post("/referrals", data={**HOPE_STREET_TUESDAY, "weekday": "6"})
    assert r.status_code == 200 and "No request was sent to the model" in r.text


def test_model_down_shows_error_and_saves_nothing(volunteer):
    from pantry.main import app
    from pantry.routes_referrals import get_generator

    def down(*_a):
        raise ConnectionError("vLLM unreachable")

    app.dependency_overrides[get_generator] = lambda: down
    r = volunteer.post("/referrals", data=HOPE_STREET_TUESDAY)
    assert r.status_code == 502
    with dbmod.SessionLocal() as s:
        assert s.scalar(select(func.count()).select_from(Sheet)) == 0


# --- 4. Save and retrieve, ownership, restart ---------------------------------

def test_saved_sheet_survives_restart_and_new_login(volunteer, make_client):
    sheet_id = _generate_and_save(volunteer)
    volunteer.post("/logout")

    # "Restart": drop every pooled connection and use a brand-new client.
    dbmod.engine.dispose()
    c = make_client()
    assert login(c, *VOLUNTEER).status_code == 303
    assert f"/sheets/{sheet_id}" in c.get("/sheets").text
    assert f"/sheets/{sheet_id}" in c.get("/dashboard").text
    page = c.get(f"/sheets/{sheet_id}")
    assert page.status_code == 200 and "Hope Street Cupboard" in page.text and "Saved" in page.text


def test_other_user_cannot_open_sheet(volunteer, admin, make_client):
    sheet_id = _generate_and_save(volunteer)
    admin.post("/admin/users", data={"full_name": "Test Volunteer", "username": "vol2", "password": "vol2-pass", "confirm": "vol2-pass"})
    other = make_client()
    login(other, "vol2", "vol2-pass")
    assert other.get(f"/sheets/{sheet_id}").status_code == 404
    assert other.post(f"/sheets/{sheet_id}/discard").status_code == 404
    with dbmod.SessionLocal() as s:
        assert s.get(Sheet, sheet_id) is not None


def test_discard_deletes_draft(volunteer):
    r = volunteer.post("/referrals", data=HOPE_STREET_TUESDAY)
    sheet_id = int(r.headers["location"].rsplit("/", 1)[1])
    assert volunteer.post(f"/sheets/{sheet_id}/discard").status_code == 303
    assert volunteer.get(f"/sheets/{sheet_id}").status_code == 404


# --- Admin deletes the user ---------------------------------------------------

def test_deleting_user_ends_existing_session_and_login(admin, volunteer):
    sheet_id = _generate_and_save(volunteer)
    with dbmod.SessionLocal() as s:
        uid = s.scalar(select(User.id).where(User.username == VOLUNTEER[0]))
    assert admin.post(f"/admin/users/{uid}/delete").status_code == 303

    # Existing session can no longer retrieve the result
    assert volunteer.get(f"/sheets/{sheet_id}").headers["location"] == "/login"
    assert volunteer.post("/referrals", data=HOPE_STREET_TUESDAY).status_code == 401
    # Fresh login with the deleted credentials fails
    assert login(volunteer, *VOLUNTEER).status_code == 401
    with dbmod.SessionLocal() as s:
        assert s.get(Sheet, sheet_id) is None


# --- Sheet assembly and draft checks (no model needed) -------------------------

def test_app_writes_header_numbering_and_footer(fresh_db):
    from datetime import time
    from pantry.directory import find_matches
    from pantry.llm import assemble_sheet, build_row_messages, check_sheet

    with dbmod.SessionLocal() as s:
        two = find_matches(s, "Hope Street", 1, time(17, 0), time(23, 59))
        one = find_matches(s, "West End", 1, time(16, 0), time(23, 59))

    sheet = assemble_sheet(two, ["A para.", "B para."], "Hope Street", "Tuesday")
    assert sheet.startswith("2 pantries near Hope Street are open on Tuesday.")
    assert "1. A para." in sheet and "2. B para." in sheet
    assert sheet.endswith("These hours were last checked on November 18, 2026. If you can, call before you go.")

    single = assemble_sheet(one, ["West End Food Shelf: x."], "West End", "Tuesday")
    assert single.startswith("1 pantry near West End is open on Tuesday.") and "1." not in single

    # each request carries only one pantry's facts
    msgs = build_row_messages(two[1])
    assert "Grace Hall Pantry" in msgs[-1]["content"] and "Hope Street Cupboard" not in msgs[-1]["content"]

    # the real failure seen on AWS is flagged
    bad = "1. Pantry Near West End - 4:00 p.m. 9 Linden Avenue 555-0190\n\n2. West End Food Shelf - Last checked."
    assert any("numbered entries" in c["text"] and not c["ok"] for c in check_sheet(bad, one))
