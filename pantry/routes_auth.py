"""Sign-in, logout, and the signed-in user's own account page (change
password). There is no registration page: accounts are created by the
one-time CLI command (first admin) or by an admin."""

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .auth import (
    SESSION_COOKIE,
    clear_session_cookie,
    create_session,
    get_current_session,
    get_current_user,
    get_optional_user,
    load_session,
    revoke_session,
    revoke_user_sessions,
    set_session_cookie,
)
from .cli import MIN_PASSWORD, validate_password, validate_profile
from .config import settings
from .db import get_db
from .models import STATUS_SAVED, AuthSession, Sheet, User, utcnow
from .security import hash_password, verify_password
from .web import render

router = APIRouter()

LOGIN_FAILED = "Invalid username or password."


@router.get("/")
def home(user: User | None = Depends(get_optional_user)):
    return RedirectResponse("/dashboard" if user else "/login", status_code=303)


@router.get("/login")
def login_page(request: Request, user: User | None = Depends(get_optional_user)):
    if user:
        return RedirectResponse("/dashboard", status_code=303)
    return render(request, "login.html")


@router.post("/login")
def login(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    db: Session = Depends(get_db),
):
    account = db.scalar(select(User).where(User.username == username.strip().lower()))
    # Same message and the same hashing work whether the username or the
    # password was wrong, so the response does not reveal which.
    if not verify_password(password, account.password_hash if account else None):
        return render(request, "login.html", error=LOGIN_FAILED, username=username, status_code=401)

    token = create_session(db, account, request.headers.get("user-agent"))
    response = RedirectResponse("/dashboard", status_code=303)
    set_session_cookie(response, token)
    return response


@router.post("/logout")
def logout(request: Request, db: Session = Depends(get_db), _user: User = Depends(get_current_user)):
    revoke_session(db, request.cookies.get(SESSION_COOKIE))
    response = RedirectResponse("/login?msg=signed-out", status_code=303)
    clear_session_cookie(response)
    return response


def _settings_page(request: Request, db: Session, user: User, current: AuthSession | None,
                   status_code: int = 200, **ctx):
    """The Settings page: profile, password, signed-in devices, and account
    facts. Every value comes from the signed-in user's own rows."""
    sessions = db.scalars(
        select(AuthSession).where(AuthSession.user_id == user.id).order_by(AuthSession.created_at.desc())
    ).all()
    active_sessions = [s for s in sessions if s.is_active]
    saved_count = db.scalar(
        select(func.count()).select_from(Sheet).where(Sheet.owner_id == user.id, Sheet.status == STATUS_SAVED)
    )
    return render(
        request, "account.html", user=user, active="account", min_password=MIN_PASSWORD,
        active_sessions=active_sessions, current_session_id=current.id if current else None,
        saved_count=saved_count, status_code=status_code, **ctx,
    )


@router.get("/account")
def account_page(
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    session_row: AuthSession | None = Depends(get_current_session),
):
    return _settings_page(request, db, user, session_row)


@router.post("/account/password")
def change_password(
    request: Request,
    current_password: str = Form(""),
    new_password: str = Form(""),
    confirm: str = Form(""),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    session_row: AuthSession | None = Depends(get_current_session),
):
    def fail(message: str):
        return _settings_page(request, db, user, session_row, error=message, status_code=400)

    if not verify_password(current_password, user.password_hash):
        return fail("Your current password is not correct.")
    error = validate_password(new_password, confirm)
    if error:
        return fail(error)
    if verify_password(new_password, user.password_hash):
        return fail("Choose a password that is different from your current one.")

    user.password_hash = hash_password(new_password)
    # Anyone who had this account open elsewhere is signed out; this
    # browser stays signed in.
    revoke_user_sessions(db, user.id, keep_session_id=session_row.id if session_row else None)
    db.commit()
    return RedirectResponse("/account?msg=password-changed#password", status_code=303)


@router.post("/account/profile")
def update_own_profile(
    request: Request,
    full_name: str = Form(""),
    contact: str = Form(""),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    session_row: AuthSession | None = Depends(get_current_session),
):
    full_name, contact_clean, error = validate_profile(full_name, contact)
    if error:
        return _settings_page(
            request, db, user, session_row, status_code=400,
            profile_error=error, profile={"full_name": full_name, "contact": contact},
        )
    user.full_name = full_name
    user.contact = contact_clean
    db.commit()
    return RedirectResponse("/account?msg=profile-saved#profile", status_code=303)


@router.post("/account/sessions/sign-out-others")
def sign_out_other_devices(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    session_row: AuthSession | None = Depends(get_current_session),
):
    revoke_user_sessions(db, user.id, keep_session_id=session_row.id if session_row else None)
    db.commit()
    return RedirectResponse("/account?msg=others-signed-out#devices", status_code=303)


def _session_state(row: AuthSession) -> dict:
    left = (row.ends_at(settings.session_idle_minutes) - utcnow()).total_seconds()
    return {"seconds_left": max(0, int(left)), "idle_minutes": settings.session_idle_minutes}


@router.get("/session/status")
def session_status(request: Request, db: Session = Depends(get_db)):
    """How long this session has left. Checking does NOT count as activity,
    so an open but unused tab still times out."""
    row = load_session(db, request.cookies.get(SESSION_COOKIE), touch=False)
    if row is None:
        return JSONResponse({"signed_in": False}, status_code=401)
    return {"signed_in": True, **_session_state(row)}


@router.post("/session/ping")
def session_ping(row: AuthSession | None = Depends(get_current_session), _user: User = Depends(get_current_user)):
    """The "Stay signed in" button: a deliberate request, so it counts as activity."""
    return {"signed_in": True, **_session_state(row)}


@router.post("/session/end")
def session_end(request: Request, db: Session = Depends(get_db)):
    """Called by the page when the inactivity countdown runs out: ends the
    session on the server first, so visiting the login page cannot revive
    it. Harmless if the session is already gone."""
    revoke_session(db, request.cookies.get(SESSION_COOKIE))
    response = JSONResponse({"signed_in": False})
    clear_session_cookie(response)
    return response
