"""Account management. Every route depends on require_admin, so a regular
user's request is rejected with 403 on the server before anything is read
or written, whatever the browser shows."""

from urllib.parse import parse_qsl, urlencode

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


PAGE_SIZE = 20
SHOW_OPTIONS = {"all": "Everyone", "volunteers": "Volunteers", "online": "Signed in now", "never": "Never signed in", "admins": "Administrators"}
SORT_OPTIONS = {"name": "Name (A–Z)", "recent": "Recently active", "newest": "Newest accounts", "sheets": "Most saved sheets"}


def list_state(params) -> dict:
    """Search, filter, sort, and page for the team list, cleaned to known values."""
    q = (params.get("q") or "").strip()[:80]
    show = params.get("show") if params.get("show") in SHOW_OPTIONS else "all"
    sort = params.get("sort") if params.get("sort") in SORT_OPTIONS else "name"
    page = params.get("page") or "1"
    page = int(page) if str(page).isdigit() and int(page) > 0 else 1
    return {"q": q, "show": show, "sort": sort, "page": page}


def state_query(state: dict, **override) -> str:
    """The list state as a query string, leaving out defaults."""
    s = {**state, **override}
    keep = {k: v for k, v in s.items() if v and not (k == "show" and v == "all") and not (k == "sort" and v == "name")
            and not (k == "page" and v == 1)}
    return urlencode(keep)


def back_to_list(back: str, msg: str) -> RedirectResponse:
    """After an action, return to the same search/filter/page, with the message."""
    query = state_query(list_state(dict(parse_qsl(back or ""))))
    return RedirectResponse(f"/admin/users?{query + '&' if query else ''}msg={msg}", status_code=303)


def _users_page(request: Request, db: Session, admin: User, status_code: int = 200, back: str | None = None, **ctx):
    state = list_state(dict(parse_qsl(back)) if back is not None else request.query_params)
    users = db.scalars(select(User)).all()
    sheet_counts = dict(
        db.execute(
            select(Sheet.owner_id, func.count()).where(Sheet.status == STATUS_SAVED).group_by(Sheet.owner_id)
        ).all()
    )
    last_sign_in = dict(
        db.execute(select(AuthSession.user_id, func.max(AuthSession.created_at)).group_by(AuthSession.user_id)).all()
    )
    online = {s.user_id for s in db.scalars(select(AuthSession).where(AuthSession.revoked_at.is_(None))).all() if s.is_active}
    volunteers = [u for u in users if u.role == ROLE_USER]
    counts = {
        "all": len(users), "volunteers": len(volunteers),
        "online": sum(1 for u in volunteers if u.id in online),
        "never": sum(1 for u in volunteers if u.id not in last_sign_in),
        "admins": len(users) - len(volunteers),
    }

    # Search and filter in Python: a desk team is at most a few hundred accounts.
    rows = users
    if state["q"]:
        needle = state["q"].lower()
        rows = [u for u in rows if needle in " ".join([u.full_name or "", u.username, u.contact or ""]).lower()]
    show = state["show"]
    if show == "volunteers":
        rows = [u for u in rows if u.role == ROLE_USER]
    elif show == "admins":
        rows = [u for u in rows if u.role != ROLE_USER]
    elif show == "online":
        rows = [u for u in rows if u.role == ROLE_USER and u.id in online]
    elif show == "never":
        rows = [u for u in rows if u.role == ROLE_USER and u.id not in last_sign_in]

    def name_key(u):
        return (u.display_name or u.username).lower()
    from datetime import datetime
    never = datetime.min
    if state["sort"] == "recent":
        rows = sorted(rows, key=lambda u: (_naive(last_sign_in.get(u.id)) or never, name_key(u)), reverse=True)
    elif state["sort"] == "newest":
        rows = sorted(rows, key=lambda u: (_naive(u.created_at) or never), reverse=True)
    elif state["sort"] == "sheets":
        rows = sorted(rows, key=lambda u: (-sheet_counts.get(u.id, 0), name_key(u)))
    else:
        rows = sorted(rows, key=lambda u: (u.role != "admin", name_key(u)))   # you first, then A–Z

    total = len(rows)
    pages = max(1, -(-total // PAGE_SIZE))
    page = min(state["page"], pages)
    state["page"] = page
    page_rows = rows[(page - 1) * PAGE_SIZE: page * PAGE_SIZE]

    # A dialog reopened after an error must exist even if that person is on another page.
    open_id = ctx.get("edit_open") or ctx.get("reset_open")
    dialog_users = [u for u in page_rows if u.role == ROLE_USER]
    if open_id and all(u.id != open_id for u in dialog_users):
        dialog_users += [u for u in users if u.id == open_id]

    return render(
        request, "admin_users.html", user=admin, active="accounts", users=page_rows, dialog_users=dialog_users,
        sheet_counts=sheet_counts, last_sign_in=last_sign_in, online=online, counts=counts,
        state=state, back=state_query(state), query=state_query, total=total, pages=pages,
        first=(page - 1) * PAGE_SIZE + 1 if total else 0, last=min(page * PAGE_SIZE, total),
        show_options=SHOW_OPTIONS, sort_options=SORT_OPTIONS, page_size=PAGE_SIZE,
        min_password=MIN_PASSWORD, status_code=status_code, **ctx,
    )


def _naive(dt):
    return dt.replace(tzinfo=None) if dt is not None and dt.tzinfo else dt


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
    back: str = Form(""),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    # Only two places open this form; anything else falls back to Accounts.
    back_page = "/dashboard" if next == "/dashboard" else "/admin/users"

    def form_error(message, **extra):
        if back_page == "/dashboard":
            from .routes_pages import dashboard_page
            return dashboard_page(request, db, admin, status_code=400, error=message, **extra)
        return _users_page(request, db, admin, error=message, status_code=400, back=back, **extra)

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

    if back_page == "/dashboard":
        return RedirectResponse("/dashboard?msg=user-created", status_code=303)
    return back_to_list(back, "user-created")


def _regular_user_or_error(request, db, admin, user_id, back=""):
    target = db.get(User, user_id)
    if target is None or target.role != ROLE_USER:
        # Admin accounts cannot be changed from the web page (including yourself).
        return None, _users_page(
            request, db, admin, error="Only volunteer accounts can be changed here.", status_code=400, back=back
        )
    return target, None


@router.post("/users/{user_id}/delete")
def delete_user(
    user_id: int,
    request: Request,
    back: str = Form(""),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    target, error_page = _regular_user_or_error(request, db, admin, user_id, back)
    if error_page:
        return error_page
    db.delete(target)  # cascades to the user's sessions and sheets
    db.commit()
    return back_to_list(back, "user-deleted")


@router.post("/users/{user_id}/password")
def reset_password(
    user_id: int,
    request: Request,
    password: str = Form(""),
    confirm: str = Form(""),
    back: str = Form(""),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    target, error_page = _regular_user_or_error(request, db, admin, user_id, back)
    if error_page:
        return error_page
    error = validate_password(password, confirm)
    if error:
        return _users_page(request, db, admin, error=error, reset_open=target.id, status_code=400, back=back)

    target.password_hash = hash_password(password)
    revoke_user_sessions(db, target.id)  # signed out everywhere
    db.commit()
    return back_to_list(back, "password-reset")


@router.post("/users/{user_id}/profile")
def update_profile(
    user_id: int,
    request: Request,
    full_name: str = Form(""),
    contact: str = Form(""),
    back: str = Form(""),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    target, error_page = _regular_user_or_error(request, db, admin, user_id, back)
    if error_page:
        return error_page
    full_name, contact_clean, error = validate_profile(full_name, contact)
    if error:
        return _users_page(
            request, db, admin, error=error, edit_open=target.id, status_code=400, back=back,
            edit_values={"full_name": full_name, "contact": contact},
        )
    target.full_name = full_name
    target.contact = contact_clean
    db.commit()
    return back_to_list(back, "user-updated")
