"""Sign-in and logout. There is no registration page: accounts are created
by the one-time CLI command (first admin) or by an admin."""

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import (
    SESSION_COOKIE,
    clear_session_cookie,
    create_session,
    get_current_user,
    get_optional_user,
    revoke_session,
    set_session_cookie,
)
from .db import get_db
from .models import User
from .security import verify_password
from .web import render

router = APIRouter()

LOGIN_FAILED = "Invalid username or password."


@router.get("/")
def home(user: User | None = Depends(get_optional_user)):
    return RedirectResponse("/referrals" if user else "/login", status_code=303)


@router.get("/login")
def login_page(request: Request, user: User | None = Depends(get_optional_user)):
    if user:
        return RedirectResponse("/referrals", status_code=303)
    return render(request, "login.html")


@router.post("/login")
def login(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    db: Session = Depends(get_db),
):
    account = db.scalar(select(User).where(User.username == username.strip()))
    # Same message and the same hashing work whether the username or the
    # password was wrong, so the response does not reveal which.
    if not verify_password(password, account.password_hash if account else None):
        return render(request, "login.html", error=LOGIN_FAILED, username=username, status_code=401)

    token = create_session(db, account)
    response = RedirectResponse("/referrals", status_code=303)
    set_session_cookie(response, token)
    return response


@router.post("/logout")
def logout(request: Request, db: Session = Depends(get_db), _user: User = Depends(get_current_user)):
    revoke_session(db, request.cookies.get(SESSION_COOKIE))
    response = RedirectResponse("/login", status_code=303)
    clear_session_cookie(response)
    return response
