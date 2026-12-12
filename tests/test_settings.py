"""Settings page: reachable from the main navigation for every role, shows
the user's own signed-in devices, and can sign out the other devices."""

from sqlalchemy import select

from pantry import db as dbmod
from pantry.auth import device_label
from pantry.models import AuthSession, User

from .conftest import ADMIN, VOLUNTEER, login

MAC_CHROME = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
IPHONE_SAFARI = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"


def test_settings_link_is_in_the_nav_for_volunteer_and_admin(volunteer, admin):
    for client in (volunteer, admin):
        page = client.get("/dashboard").text
        assert '<a href="/account"' in page and "<span>Settings</span>" in page


def test_settings_sections_by_role(volunteer, admin):
    v = volunteer.get("/account").text
    for section in ('id="profile"', 'id="password"', 'id="devices"', 'id="account"'):
        assert section in v
    assert 'id="admin"' not in v                       # admin shortcuts only for the admin
    a = admin.get("/account").text
    assert 'id="admin"' in a and 'href="/admin/users"' in a


def test_device_label():
    assert device_label(MAC_CHROME) == "Chrome on macOS"
    assert device_label(IPHONE_SAFARI) == "Safari on iPhone"
    assert device_label(None) == "Browser"


def test_devices_list_marks_this_device_and_signs_out_others(admin, make_client):
    admin.post("/admin/users", data={"full_name": "Ana Diaz", "username": "ana", "password": "ana-pass-1", "confirm": "ana-pass-1"})
    phone, laptop = make_client(), make_client()
    phone.post("/login", data={"username": "ana", "password": "ana-pass-1"}, headers={"user-agent": IPHONE_SAFARI})
    laptop.post("/login", data={"username": "ana", "password": "ana-pass-1"}, headers={"user-agent": MAC_CHROME})

    page = laptop.get("/account").text
    assert "Safari on iPhone" in page and "Chrome on macOS" in page
    assert page.count("This device") == 1
    assert "Sign out all other devices (1)" in page

    r = laptop.post("/account/sessions/sign-out-others")
    assert r.status_code == 303 and r.headers["location"] == "/account?msg=others-signed-out#devices"
    assert laptop.get("/dashboard").status_code == 200                    # this device stays in
    assert phone.get("/dashboard").headers["location"] == "/login"        # the other is signed out
    assert "Safari on iPhone" not in laptop.get("/account").text


def test_devices_list_shows_only_my_sessions(volunteer, admin):
    page = volunteer.get("/account").text
    with dbmod.SessionLocal() as s:
        admin_id = s.scalar(select(User.id).where(User.username == ADMIN[0]))
        admin_sessions = s.scalars(select(AuthSession).where(AuthSession.user_id == admin_id)).all()
    assert admin_sessions and page.count('class="device-icon"') == 1      # only the volunteer's own


def test_sign_out_others_requires_sign_in(make_client):
    assert make_client().post("/account/sessions/sign-out-others").status_code == 401


def test_sign_out_others_with_no_other_devices_is_harmless(volunteer):
    assert "No other devices are signed in" in volunteer.get("/account").text
    assert volunteer.post("/account/sessions/sign-out-others").status_code == 303
    assert volunteer.get("/dashboard").status_code == 200


def test_password_change_from_settings_keeps_show_toggle(volunteer):
    page = volunteer.get("/account").text
    assert "data-password-form" in page and "data-toggle-password" in page
    r = volunteer.post("/account/password", data={"current_password": VOLUNTEER[1], "new_password": "fresh-pass-9", "confirm": "fresh-pass-9"})
    assert r.status_code == 303


def test_long_device_list_folds_after_five(volunteer, make_client):
    for _ in range(6):
        login(make_client(), *VOLUNTEER)
    page = volunteer.get("/account").text
    assert page.count('class="device-icon"') == 7                      # all listed...
    assert "Show 2 more sign-ins" in page                               # ...but 2 folded away
    assert page.index("This device") < page.index("Show 2 more")       # this device is shown first


def test_stylesheet_url_is_versioned_so_browsers_refetch_after_deploy(make_client):
    import re
    page = make_client().get("/login").text
    m = re.search(r'href="/static/style\.css\?v=([0-9a-f]{10})"', page)
    assert m
    assert make_client().get(f"/static/style.css?v={m.group(1)}").status_code == 200


def test_admin_dashboard_shows_tasks_and_team_counts_but_no_sheet_content(admin, volunteer):
    import re
    r = volunteer.post("/referrals", data={"neighborhood": "Hope Street", "weekday": "1", "window_start": "17:00", "window_end": "23:59"})
    sid = int(re.search(r"/sheets/(\d+)", r.headers["location"]).group(1))
    volunteer.post(f"/sheets/{sid}/save")

    page = admin.get("/dashboard").text
    assert "Admin tasks" in page and "Team at a glance" in page
    assert "Test Volunteer" in page and "@vol1 · 1 saved sheet" in page
    assert "Volunteers signed in now" in page
    assert "Hope Street Cupboard" not in page and f"/sheets/{sid}" not in page   # counts only, never content
    assert admin.get(f"/sheets/{sid}").status_code == 404                       # and still no access


def test_volunteer_dashboard_has_no_admin_panel(volunteer):
    page = volunteer.get("/dashboard").text
    assert "Admin tasks" not in page and "Team at a glance" not in page and "Add volunteer" not in page


def test_settings_opens_the_section_with_the_error_and_messages_are_toasts(volunteer):
    """Settings shows one section at a time: a password error opens Password, a
    profile error opens Profile. Messages after an action are on-screen toasts."""
    bad_pw = volunteer.post("/account/password", data={"current_password": "wrong", "new_password": "x" * 10, "confirm": "x" * 10})
    assert bad_pw.status_code == 400 and 'data-settings data-open="password"' in bad_pw.text
    bad_profile = volunteer.post("/account/profile", data={"full_name": "", "contact": ""})
    assert bad_profile.status_code == 400 and 'data-settings data-open="profile"' in bad_profile.text
    ok = volunteer.get("/account?msg=profile-saved").text
    assert 'class="alert alert-success toast"' in ok and "data-autohide" in ok
