"""Tests for the account and browsing features added after deployment:
change password, admin password reset, password rules, saved-sheet
delete and search, dashboard, directory, and styled error pages."""

import re

from sqlalchemy import func, select

from pantry import db as dbmod
from pantry.models import AuthSession, Sheet, User

from .conftest import ADMIN, VOLUNTEER, login

HOPE = {"neighborhood": "Hope Street", "weekday": "1", "window_start": "17:00", "window_end": "23:59"}


def _uid(name):
    with dbmod.SessionLocal() as s:
        return s.scalar(select(User.id).where(User.username == name))


def _save(client) -> int:
    r = client.post("/referrals", data=HOPE)
    sid = int(re.search(r"/sheets/(\d+)", r.headers["location"]).group(1))
    client.post(f"/sheets/{sid}/save")
    return sid


# --- change own password -------------------------------------------------------

def test_change_password_keeps_this_session_and_signs_out_others(volunteer, make_client):
    other_browser = make_client()
    login(other_browser, *VOLUNTEER)

    r = volunteer.post("/account/password", data={"current_password": VOLUNTEER[1], "new_password": "brand-new-pass", "confirm": "brand-new-pass"})
    assert r.status_code == 303 and r.headers["location"] == "/account?msg=password-changed#password"

    assert volunteer.get("/dashboard").status_code == 200            # this browser stays in
    assert other_browser.get("/dashboard").headers["location"] == "/login"  # other one is out
    fresh = make_client()
    assert login(fresh, *VOLUNTEER).status_code == 401               # old password fails
    assert login(fresh, VOLUNTEER[0], "brand-new-pass").status_code == 303


def test_change_password_rejects_wrong_current_short_mismatch_and_same(volunteer):
    cases = [
        ({"current_password": "wrong-pass", "new_password": "brand-new-pass", "confirm": "brand-new-pass"}, "not correct"),
        ({"current_password": VOLUNTEER[1], "new_password": "short", "confirm": "short"}, "at least 8"),
        ({"current_password": VOLUNTEER[1], "new_password": "brand-new-pass", "confirm": "different-pass"}, "do not match"),
        ({"current_password": VOLUNTEER[1], "new_password": VOLUNTEER[1], "confirm": VOLUNTEER[1]}, "different from your current"),
    ]
    for data, message in cases:
        r = volunteer.post("/account/password", data=data)
        assert r.status_code == 400 and message in r.text
    assert login(volunteer, *VOLUNTEER).status_code == 303  # password unchanged


def test_change_password_requires_sign_in(make_client):
    c = make_client()
    r = c.post("/account/password", data={"current_password": "x", "new_password": "brand-new-pass", "confirm": "brand-new-pass"})
    assert r.status_code == 401


def test_admin_can_change_own_password(admin, make_client):
    page = admin.get("/admin/users").text
    assert 'href="/account"' in page and "Change my password" in page

    r = admin.post("/account/password", data={"current_password": ADMIN[1], "new_password": "new-admin-pass", "confirm": "new-admin-pass"})
    assert r.status_code == 303 and r.headers["location"] == "/account?msg=password-changed#password"
    assert admin.get("/admin/users").status_code == 200              # still signed in, still admin
    fresh = make_client()
    assert login(fresh, *ADMIN).status_code == 401                   # old password fails
    assert login(fresh, ADMIN[0], "new-admin-pass").status_code == 303


# --- admin password reset ------------------------------------------------------

def test_admin_reset_signs_volunteer_out_and_sets_new_password(admin, volunteer, make_client):
    r = admin.post(f"/admin/users/{_uid(VOLUNTEER[0])}/password", data={"password": "reset-by-admin", "confirm": "reset-by-admin"})
    assert r.status_code == 303 and "password-reset" in r.headers["location"]
    assert volunteer.get("/dashboard").headers["location"] == "/login"
    c = make_client()
    assert login(c, *VOLUNTEER).status_code == 401
    assert login(c, VOLUNTEER[0], "reset-by-admin").status_code == 303


def test_volunteer_cannot_reset_passwords(volunteer):
    r = volunteer.post(f"/admin/users/{_uid(ADMIN[0])}/password", data={"password": "taken-over-1", "confirm": "taken-over-1"})
    assert r.status_code == 403
    assert login(volunteer, *ADMIN).status_code == 303  # admin password unchanged


def test_admin_cannot_reset_or_delete_admin_from_web(admin):
    aid = _uid(ADMIN[0])
    assert admin.post(f"/admin/users/{aid}/password", data={"password": "new-admin-pw", "confirm": "new-admin-pw"}).status_code == 400
    assert admin.post(f"/admin/users/{aid}/delete").status_code == 400


def test_new_accounts_need_8_char_password_and_no_spaces(admin):
    r = admin.post("/admin/users", data={"full_name": "Test Volunteer", "username": "shorty", "password": "abc", "confirm": "abc"})
    assert r.status_code == 400 and "at least 8" in r.text
    r = admin.post("/admin/users", data={"full_name": "Test Volunteer", "username": "two words", "password": "long-enough-1", "confirm": "long-enough-1"})
    assert r.status_code == 400 and "spaces" in r.text


def test_accounts_page_shows_sheet_count_and_last_sign_in(admin, volunteer):
    _save(volunteer)
    page = admin.get("/admin/users").text
    assert VOLUNTEER[0] in page and "Never" not in page.split(VOLUNTEER[0], 1)[1].split("</tr>", 1)[0]


# --- saved sheets, dashboard, directory ---------------------------------------

def test_delete_saved_sheet_and_search(volunteer):
    sid = _save(volunteer)
    assert f"/sheets/{sid}" in volunteer.get("/sheets?q=cupboard").text
    assert f"/sheets/{sid}" not in volunteer.get("/sheets?q=nothing-matches").text
    r = volunteer.post(f"/sheets/{sid}/delete")
    assert r.status_code == 303 and "deleted-sheet" in r.headers["location"]
    with dbmod.SessionLocal() as s:
        assert s.get(Sheet, sid) is None


def test_dashboard_and_directory_render_for_signed_in_users(volunteer, make_client):
    page = volunteer.get("/dashboard")
    assert page.status_code == 200 and "Welcome back" in page.text
    d = volunteer.get("/directory?neighborhood=West+End&weekday=5")
    assert d.status_code == 200 and "West End Food Shelf" in d.text and "Hope Street Cupboard" not in d.text
    anon = make_client()
    assert anon.get("/directory").headers["location"] == "/login"
    assert anon.get("/dashboard").headers["location"] == "/login"


def test_flash_messages_use_codes_not_free_text(volunteer):
    page = volunteer.get("/dashboard?msg=<script>alert(1)</script>")
    assert "<script>alert(1)</script>" not in page.text


def test_error_pages_are_styled(volunteer, make_client):
    assert "403 Forbidden" in volunteer.get("/admin/users").text
    r = volunteer.get("/sheets/99999")
    assert r.status_code == 404 and "Not found" in r.text
    assert "Sign-in required" in make_client().post("/referrals", data=HOPE).text


def test_real_directory_loads_and_ten_digit_phones_are_checked(fresh_db):
    """The shipped directory (real DC pantries) loads, and the sheet check
    understands 10-digit phone numbers: a correct one passes, an invented one fails."""

    from pantry import db as dbmod
    import json

    from pantry.cli import SEED_FILE, seed_directory
    from pantry.llm import check_sheet
    from pantry.models import Pantry

    with dbmod.SessionLocal() as s:
        assert seed_directory(s) == len(json.loads(SEED_FILE.read_text()))
        hoods = {p.neighborhood for p in s.query(Pantry)}
        assert {"Northeast DC (CUA campus)", "Prince George's County, MD", "Arlington, VA", "Fairfax, VA"} <= hoods
        rows = [p for p in s.query(Pantry) if p.name == "Bread for the City Northwest" and p.weekday == 0]
        good = ("Bread for the City Northwest: Monday, 9:00 a.m. to 3:00 p.m., at 1525 7th St NW. "
                "Call 202-265-2400.")
        assert all(c["ok"] for c in check_sheet(good, rows))
        bad = check_sheet(good + " Or call 202-555-9999.", rows)
        assert any(not c["ok"] and "202-555-9999" in c["text"] for c in bad)
        afac = [p for p in s.query(Pantry) if p.name.startswith("Arlington Food") and p.weekday == 1]
        text = ("Arlington Food Assistance Center: Tuesday, 9:00 a.m. to 1:00 p.m., at 2708 S Nelson St, "
                "Arlington, VA 22206. Call 571-384-1448. Get a referral first by calling 703-228-1300.")
        assert all(c["ok"] for c in check_sheet(text, afac))   # the referral number comes from the row's own note


def test_generation_retries_a_pantry_whose_paragraph_dropped_the_phone(fresh_db, monkeypatch):
    """The small model sometimes leaves out a phone number. The app asks once
    more for that pantry only and keeps the complete paragraph."""
    from types import SimpleNamespace

    from pantry import db as dbmod
    from pantry import llm
    from pantry.models import Pantry

    def reply(text):
        return SimpleNamespace(model="m", usage=SimpleNamespace(prompt_tokens=10, completion_tokens=5),
                               choices=[SimpleNamespace(message=SimpleNamespace(content=text))])

    with dbmod.SessionLocal() as s:
        r = s.query(Pantry).first()
        good = f"{r.name}: {r.day_name}, {llm.fmt_time(r.opens_at)}, at {r.address}. Call {r.phone}."
        answers = iter([reply(f"{r.name}: {r.day_name}, {llm.fmt_time(r.opens_at)}, at {r.address}."), reply(good)])
        calls = []
        monkeypatch.setattr(llm, "_call_model", lambda row: calls.append(row) or next(answers))
        gen = llm.generate_sheet([r], r.neighborhood, r.day_name)
        assert len(calls) == 2 and r.phone in gen.content
        assert all(c["ok"] for c in llm.check_sheet(gen.content, [r]))
        assert gen.prompt_tokens == 20                     # both calls are counted

        calls.clear(); answers = iter([reply(good)])
        llm.generate_sheet([r], r.neighborhood, r.day_name)
        assert len(calls) == 1                             # complete on the first try: no retry


def test_directory_shows_one_row_per_pantry_with_all_its_days(fresh_db, volunteer):
    """A pantry open on several days is one row listing every day and hour,
    not one row per day."""
    from pantry import db as dbmod
    from pantry.cli import seed_directory
    from pantry.directory import _day_runs

    assert _day_runs([0, 1, 2, 3, 4]) == "Mon–Fri"
    assert _day_runs([1, 3]) == "Tue, Thu"
    assert _day_runs([5, 6]) == "Sat, Sun"

    with dbmod.SessionLocal() as s:
        seed_directory(s)        # the real directory: AFAC headquarters opens 6 days a week
    page = volunteer.get("/directory?neighborhood=Arlington, VA").text
    assert page.count("<strong>Arlington Food Assistance Center</strong>") == 1
    assert "Mon–Fri" in page and "9:00 a.m. – 1:00 p.m." in page
    assert "Sat" in page and "8:30 a.m. – 12:30 p.m." in page
    # Filtering by day still works: Saturday keeps only the Saturday hours.
    sat = volunteer.get("/directory?neighborhood=Arlington, VA&weekday=5").text
    assert "Mon–Fri" not in sat and "8:30 a.m. – 12:30 p.m." in sat


def test_areas_are_ordered_dc_then_maryland_then_virginia(fresh_db, volunteer):
    from pantry import db as dbmod
    from pantry.cli import seed_directory
    from pantry.directory import neighborhoods

    with dbmod.SessionLocal() as s:
        seed_directory(s)
        areas = neighborhoods(s)
    states = [a.split()[-1] if a.split()[-1] in ("DC", "MD", "VA") else ("DC" if " DC" in a else "?") for a in areas]
    assert states == sorted(states, key=["DC", "MD", "VA"].index)
    assert areas[0] == "Northeast DC (CUA campus)"
    form = volunteer.get("/referrals").text
    assert form.index('label="Washington, DC"') < form.index('label="Maryland"') < form.index('label="Virginia"')
