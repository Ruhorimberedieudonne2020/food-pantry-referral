"""Account management. Every route depends on require_admin, so a regular
user's request is rejected with 403 on the server before anything is read
or written, whatever the browser shows."""

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .auth import require_admin, revoke_user_sessions
from .cli import MIN_PASSWORD, validate_new_account, validate_password, validate_profile
from .db import get_db
from .models import ROLE_USER, STATUS_SAVED, AuthSession, Sheet, User
from .security import hash_password
from .web import render

router = APIRouter(prefix="/admin")

def _taken(username: str) -> str:
    return f"The username '{username}' is already taken. Choose a different one."


def _users_page(request: Request, db: Session, admin: User, status_code: int = 200, **ctx):
    users = db.scalars(select(User).order_by(User.role, User.username)).all()
    sheet_counts = dict(
        db.execute(
            select(Sheet.owner_id, func.count()).where(Sheet.status == STATUS_SAVED).group_by(Sheet.owner_id)
        ).all()
    )
    last_sign_in = dict(
        db.execute(select(AuthSession.user_id, func.max(AuthSession.created_at)).group_by(AuthSession.user_id)).all()
    )
    return render(
        request, "admin_users.html", user=admin, active="accounts", users=users,
        sheet_counts=sheet_counts, last_sign_in=last_sign_in, min_password=MIN_PASSWORD,
        status_code=status_code, **ctx,
    )


@router.get("/users")
def list_users(request: Request, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    return _users_page(request, db, admin)


@router.post("/users")
def create_user(
    request: Request,
    full_name: str = Form(""),
    username: str = Form(""),
    contact: str = Form(""),
    password: str = Form(""),
    confirm: str = Form(""),
    next: str = Form("/admin/users"),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    # Only two places open this form; anything else falls back to Accounts.
    back = "/dashboard" if next == "/dashboard" else "/admin/users"

    def form_error(message, **extra):
        if back == "/dashboard":
            from .routes_pages import dashboard_page
            return dashboard_page(request, db, admin, status_code=400, error=message, **extra)
        return _users_page(request, db, admin, error=message, status_code=400, **extra)

    full_name, contact_clean, error = validate_profile(full_name, contact)
    username, account_error = validate_new_account(username, password, confirm)
    error = error or account_error
    if error:
        return form_error(error, new={"full_name": full_name, "username": username, "contact": contact})

    # Usernames are unique (case-insensitive): check first for a clear
    # message; the database's unique indexes are the final guarantee.
    if db.scalar(select(User.id).where(func.lower(User.username) == username)):
        return form_error(_taken(username), new={"full_name": full_name, "username": username, "contact": contact})

    # The admin page only creates regular accounts; the single admin is
    # created by the one-time CLI command.
    db.add(User(
        username=username, full_name=full_name, contact=contact_clean,
        password_hash=hash_password(password), role=ROLE_USER,
    ))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        # Do not describe the existing record.
        return form_error(_taken(username), new={"full_name": full_name, "username": username, "contact": contact})

    return RedirectResponse(f"{back}?msg=user-created", status_code=303)


def _regular_user_or_error(request, db, admin, user_id):
    target = db.get(User, user_id)
    if target is None or target.role != ROLE_USER:
        # Admin accounts cannot be changed from the web page (including yourself).
        return None, _users_page(
            request, db, admin, error="Only volunteer accounts can be changed here.", status_code=400
        )
    return target, None


@router.post("/users/{user_id}/delete")
def delete_user(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    target, error_page = _regular_user_or_error(request, db, admin, user_id)
    if error_page:
        return error_page
    db.delete(target)  # cascades to the user's sessions and sheets
    db.commit()
    return RedirectResponse("/admin/users?msg=user-deleted", status_code=303)


@router.post("/users/{user_id}/password")
def reset_password(
    user_id: int,
    request: Request,
    password: str = Form(""),
    confirm: str = Form(""),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    target, error_page = _regular_user_or_error(request, db, admin, user_id)
    if error_page:
        return error_page
    error = validate_password(password, confirm)
    if error:
        return _users_page(request, db, admin, error=error, reset_open=target.id, status_code=400)

    target.password_hash = hash_password(password)
    revoke_user_sessions(db, target.id)  # signed out everywhere
    db.commit()
    return RedirectResponse("/admin/users?msg=password-reset", status_code=303)


@router.post("/users/{user_id}/profile")
def update_profile(
    user_id: int,
    request: Request,
    full_name: str = Form(""),
    contact: str = Form(""),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    target, error_page = _regular_user_or_error(request, db, admin, user_id)
    if error_page:
        return error_page
    full_name, contact_clean, error = validate_profile(full_name, contact)
    if error:
        return _users_page(
            request, db, admin, error=error, edit_open=target.id, status_code=400,
            edit_values={"full_name": full_name, "contact": contact},
        )
    target.full_name = full_name
    target.contact = contact_clean
    db.commit()
    return RedirectResponse("/admin/users?msg=user-updated", status_code=303)
