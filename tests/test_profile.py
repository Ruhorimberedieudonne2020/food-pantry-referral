"""Volunteer details: full name (required for new volunteers) and an
optional contact, set by the admin at creation, editable by the admin and
by the account owner, plus the column migration for existing databases."""

import tempfile
from pathlib import Path

from sqlalchemy import create_engine, inspect, select, text

from pantry import db as dbmod
from pantry.cli import validate_profile
from pantry.models import User

from .conftest import VOLUNTEER


def _user(name):
    with dbmod.SessionLocal() as s:
        return s.scalar(select(User).where(User.username == name))


def _new(**fields):
    data = {"full_name": "Maria Lopez", "username": "maria", "contact": "",
            "password": "maria-pass-1", "confirm": "maria-pass-1"}
    data.update(fields)
    return data


def test_create_volunteer_with_name_and_contact(admin, make_client):
    r = admin.post("/admin/users", data=_new(contact=" 555-0199 "))
    assert r.status_code == 303
    u = _user("maria")
    assert (u.full_name, u.contact, u.role) == ("Maria Lopez", "555-0199", "user")

    page = admin.get("/admin/users").text
    assert "Maria Lopez" in page and "@maria" in page and "555-0199" in page

    c = make_client()
    c.post("/login", data={"username": "maria", "password": "maria-pass-1"})
    assert "Welcome back, Maria" in c.get("/dashboard").text


def test_contact_is_optional(admin):
    assert admin.post("/admin/users", data=_new()).status_code == 303
    assert _user("maria").contact is None


def test_create_rejects_missing_name_and_bad_contact_and_keeps_input(admin):
    r = admin.post("/admin/users", data=_new(full_name="   "))
    assert r.status_code == 400 and "Full name cannot be empty" in r.text
    r = admin.post("/admin/users", data=_new(contact="call me"))
    assert r.status_code == 400 and "phone number or an email" in r.text
    assert 'value="Maria Lopez"' in r.text and 'value="maria"' in r.text  # form keeps what was typed
    assert _user("maria") is None


def test_validate_profile_rules():
    assert validate_profile("  Ana   Diaz ", "ana@example.org") == ("Ana Diaz", "ana@example.org", None)
    assert validate_profile("Ana", "+1 (202) 555-0142")[2] is None
    assert validate_profile("Ana", "")[1:] == (None, None)
    for bad in ["12345", "ana@", "ana@example", "not a phone", "1" * 16]:
        assert validate_profile("Ana", bad)[2], bad
    assert validate_profile("x" * 121, "")[2]


def test_admin_edits_volunteer_details(admin, volunteer):
    uid = _user(VOLUNTEER[0]).id
    r = admin.post(f"/admin/users/{uid}/profile", data={"full_name": "Sam Lee", "contact": "sam@example.org"})
    assert r.status_code == 303 and r.headers["location"] == "/admin/users?msg=user-updated"
    u = _user(VOLUNTEER[0])
    assert (u.full_name, u.contact) == ("Sam Lee", "sam@example.org")
    assert "Sam Lee" in volunteer.get("/dashboard").text

    r = admin.post(f"/admin/users/{uid}/profile", data={"full_name": "", "contact": ""})
    assert r.status_code == 400 and _user(VOLUNTEER[0]).full_name == "Sam Lee"


def test_volunteer_cannot_use_admin_profile_route(volunteer):
    uid = _user(VOLUNTEER[0]).id
    r = volunteer.post(f"/admin/users/{uid}/profile", data={"full_name": "Hacker", "contact": ""})
    assert r.status_code == 403
    assert _user(VOLUNTEER[0]).full_name == "Test Volunteer"


def test_admin_profile_route_refuses_admin_accounts(admin):
    aid = _user("admin").id
    r = admin.post(f"/admin/users/{aid}/profile", data={"full_name": "Boss", "contact": ""})
    assert r.status_code == 400 and _user("admin").full_name is None


def test_user_edits_own_details(volunteer, admin):
    r = volunteer.post("/account/profile", data={"full_name": "Robin Park", "contact": "202-555-0101"})
    assert r.status_code == 303 and r.headers["location"] == "/account?msg=profile-saved#profile"
    assert "Robin Park" in volunteer.get("/account").text
    r = volunteer.post("/account/profile", data={"full_name": "Robin Park", "contact": "nope"})
    assert r.status_code == 400 and _user(VOLUNTEER[0]).contact == "202-555-0101"

    # the admin (created without a name by the CLI) can add one the same way
    assert "Add your full name" in admin.get("/account").text
    assert admin.post("/account/profile", data={"full_name": "Desk Admin", "contact": ""}).status_code == 303
    assert "Welcome back, Desk" in admin.get("/dashboard").text


def test_profile_routes_require_sign_in(make_client):
    c = make_client()
    assert c.post("/account/profile", data={"full_name": "X", "contact": ""}).status_code == 401


def test_init_db_adds_new_columns_to_an_existing_users_table():
    """A database created before this change (users without full_name and
    contact) gets the columns added, and its rows are kept."""
    path = Path(tempfile.mkdtemp()) / "old.db"
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, username VARCHAR(64) UNIQUE NOT NULL, "
                          "password_hash VARCHAR(255) NOT NULL, role VARCHAR(16) NOT NULL, created_at DATETIME)"))
        conn.execute(text("INSERT INTO users (username, password_hash, role) VALUES ('old', 'h', 'user')"))

    dbmod.init_db(engine)
    cols = {c["name"] for c in inspect(engine).get_columns("users")}
    assert {"full_name", "contact"} <= cols
    with engine.connect() as conn:
        assert conn.execute(text("SELECT username, full_name FROM users")).all() == [("old", None)]

    dbmod.init_db(engine)  # running it again changes nothing
    assert dbmod._add_missing_columns(engine) == []


def test_validation_error_reopens_the_right_dialog(admin, volunteer):
    uid = _user(VOLUNTEER[0]).id
    r = admin.post(f"/admin/users/{uid}/profile", data={"full_name": "Sam", "contact": "call me"})
    assert r.status_code == 400
    assert f'id="edit-{uid}" aria-labelledby="edit-{uid}-title" data-open-on-load' in r.text
    assert f'id="reset-{uid}" aria-labelledby="reset-{uid}-title" >' in r.text  # the other dialog stays closed
    assert r.text.count("phone number or an email") == 1                   # shown once, inside the dialog

    r = admin.post(f"/admin/users/{uid}/password", data={"password": "short", "confirm": "short"})
    assert r.status_code == 400
    assert f'id="reset-{uid}" aria-labelledby="reset-{uid}-title" data-open-on-load' in r.text


def test_accounts_page_has_one_add_button_and_a_new_volunteer_dialog(admin):
    """The create form lives in a dialog opened by one "Add volunteer" button;
    a validation error reopens the dialog with what was typed."""
    page = admin.get("/admin/users").text
    assert page.count('data-dialog-open="new-volunteer"') == 1
    assert '<dialog class="modal" id="new-volunteer"' in page
    assert 'id="new-volunteer" aria-labelledby="new-volunteer-title" data-open-on-load' not in page

    r = admin.post("/admin/users", data={"full_name": "Ana Ruiz", "username": "ana", "contact": "",
                                         "password": "short", "confirm": "short"})
    assert r.status_code == 400
    assert 'aria-labelledby="new-volunteer-title" data-open-on-load' in r.text   # reopens
    assert 'value="Ana Ruiz"' in r.text and 'value="ana"' in r.text               # keeps input


def test_add_volunteer_from_dashboard_stays_on_dashboard(admin):
    """The dashboard opens the New volunteer dialog in place; creating, or a
    mistake, keeps the admin on the dashboard. Unknown "next" values fall back."""
    page = admin.get("/dashboard").text
    assert '<dialog class="modal" id="new-volunteer"' in page and 'name="next" value="/dashboard"' in page
    assert 'href="/admin/users#new-volunteer"' not in page

    form = {"full_name": "Ana Ruiz", "username": "ana", "contact": "", "password": "ana-pass-1", "confirm": "ana-pass-1"}
    ok = admin.post("/admin/users", data={**form, "next": "/dashboard"})
    assert ok.status_code == 303 and ok.headers["location"] == "/dashboard?msg=user-created"

    taken = admin.post("/admin/users", data={**form, "next": "/dashboard"})
    assert taken.status_code == 400 and "Welcome back" in taken.text            # still the dashboard
    assert 'aria-labelledby="new-volunteer-title" data-open-on-load' in taken.text and "already taken" in taken.text

    elsewhere = admin.post("/admin/users", data={**form, "username": "ben", "next": "https://evil.example"})
    assert elsewhere.headers["location"] == "/admin/users?msg=user-created"


def test_team_list_scales_with_search_filters_and_pages(admin):
    """With many volunteers the Accounts page shows 20 per page, searches by
    name/username/contact, filters, and returns to the same view after an action."""
    from pantry import db as dbmod
    from pantry.models import User
    from pantry.security import hash_password

    h = hash_password("vol-pass-123")
    with dbmod.SessionLocal() as s:
        for i in range(1, 46):
            s.add(User(username=f"v{i:02d}", full_name=f"Volunteer {i:02d}", password_hash=h, role="user",
                       contact="202-555-0199" if i == 37 else None))
        s.commit()

    page1 = admin.get("/admin/users").text
    assert "Showing 1–20 of 46" in page1 and page1.count('data-dialog-open="edit-') == 19   # 20 rows: you plus 19 volunteers
    page3 = admin.get("/admin/users?page=3").text
    assert "Showing 41–46 of 46" in page3
    assert "Showing 1–1 of 1" in admin.get("/admin/users?q=555-0199").text          # search by contact
    assert "Volunteer 37" in admin.get("/admin/users?q=volunteer 37").text
    never = admin.get("/admin/users?show=never").text
    assert "Showing 1–20 of 45" in never and "(you)" not in never                   # admin is not a volunteer
    assert "No matches" in admin.get("/admin/users?q=nobody-here").text

    # An action on page 3 returns to page 3 of the same search.
    with dbmod.SessionLocal() as s:
        target = s.query(User).filter_by(username="v45").one()
    r = admin.post(f"/admin/users/{target.id}/password", data={"password": "new-pass-123", "confirm": "new-pass-123", "back": "page=3&q=volunteer"})
    assert r.headers["location"] == "/admin/users?q=volunteer&page=3&msg=password-reset"
    # A mistake for someone on another page still reopens their dialog.
    bad = admin.post(f"/admin/users/{target.id}/profile", data={"full_name": "", "contact": "", "back": ""})
    assert bad.status_code == 400 and f'id="edit-{target.id}"' in bad.text and "data-open-on-load" in bad.text
