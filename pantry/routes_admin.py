"""Account management. Every route depends on require_admin, so a regular
user's request is rejected with 403 on the server before anything is read
or written, whatever the browser shows."""

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .auth import require_admin
from .cli import validate_new_account
from .db import get_db
from .models import ROLE_USER, User
from .security import hash_password
from .web import render

router = APIRouter(prefix="/admin")

CREATE_FAILED = "The account could not be created. Try a different username."


def _users_page(request: Request, db: Session, admin: User, status_code: int = 200, **ctx):
    users = db.scalars(select(User).order_by(User.role, User.username)).all()
    return render(request, "admin_users.html", user=admin, users=users, status_code=status_code, **ctx)


@router.get("/users")
def list_users(request: Request, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    return _users_page(request, db, admin, notice=request.query_params.get("notice"))


@router.post("/users")
def create_user(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    confirm: str = Form(""),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    username, error = validate_new_account(username, password, confirm)
    if error:
        return _users_page(request, db, admin, error=error, status_code=400)

    # The admin page only creates regular accounts; the single admin is
    # created by the one-time CLI command.
    db.add(User(username=username, password_hash=hash_password(password), role=ROLE_USER))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        # Do not describe the existing record.
        return _users_page(request, db, admin, error=CREATE_FAILED, status_code=400)

    return RedirectResponse(f"/admin/users?notice=Created+account+{username}", status_code=303)


@router.post("/users/{user_id}/delete")
def delete_user(
    user_id: int,
    request: Request,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    target = db.get(User, user_id)
    if target is None or target.role != ROLE_USER:
        # Admins cannot be deleted from the web page (including yourself).
        return _users_page(request, db, admin, error="Only regular accounts can be deleted.", status_code=400)

    name = target.username
    db.delete(target)  # cascades to the user's sessions and sheets
    db.commit()
    return RedirectResponse(f"/admin/users?notice=Deleted+account+{name}", status_code=303)
