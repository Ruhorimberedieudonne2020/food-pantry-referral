"""Server-side sessions and the FastAPI dependencies that protect routes.

The browser holds only a random token in an HttpOnly cookie. Every
protected request hashes that token, finds the session row, checks it is
not expired or revoked, and loads the user from the database. Because the
user is loaded on every request, deleting the account (which cascades to
its sessions) ends access immediately."""

from datetime import datetime, timedelta, timezone

from fastapi import Depends, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import AuthSession, User, utcnow
from .security import hash_session_token, new_session_token

SESSION_COOKIE = "session_token"


class NotAuthenticated(Exception):
    """No valid session: GET requests are redirected to /login, others get 401."""


class Forbidden(Exception):
    """Signed in, but not allowed (for example a regular user on an admin route)."""


def _aware(dt: datetime) -> datetime:
    # SQLite returns naive datetimes; we always store UTC.
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def device_label(user_agent: str | None) -> str:
    """Rough "Browser on OS" label from a User-Agent header, for display only."""
    ua = user_agent or ""
    browser = next((name for key, name in [
        ("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"), ("CriOS", "Chrome"),
        ("Chrome/", "Chrome"), ("Safari/", "Safari"), ("curl/", "curl"), ("python", "Script"),
    ] if key in ua), "Browser")
    system = next((name for key, name in [
        ("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Mac OS X", "macOS"),
        ("Windows", "Windows"), ("CrOS", "ChromeOS"), ("Linux", "Linux"),
    ] if key in ua), None)
    return f"{browser} on {system}" if system else browser


def create_session(db: Session, user: User, user_agent: str | None = None) -> str:
    token = new_session_token()
    db.add(
        AuthSession(
            user_id=user.id,
            token_hash=hash_session_token(token),
            expires_at=utcnow() + timedelta(hours=settings.session_hours),
            device=device_label(user_agent)[:80],
            last_seen_at=utcnow(),
        )
    )
    db.commit()
    return token


TOUCH_EVERY = timedelta(seconds=60)  # how often activity is written to the database


def load_session(db: Session, token: str | None, touch: bool = True) -> AuthSession | None:
    """Find a usable session for this token. A session is refused when it is
    revoked, past its fixed expiry (SESSION_HOURS after sign-in), or idle
    for longer than SESSION_IDLE_MINUTES. An idle session is also revoked,
    so it can never come back. With touch=True this request counts as
    activity."""
    if not token:
        return None
    row = db.scalar(select(AuthSession).where(AuthSession.token_hash == hash_session_token(token)))
    if row is None or row.revoked_at is not None:
        return None
    now = utcnow()
    if _aware(row.expires_at) <= now:
        return None
    if row.idle_deadline(settings.session_idle_minutes) <= now:
        row.revoked_at = now
        db.commit()
        return None
    if touch and (row.last_seen_at is None or now - _aware(row.last_seen_at) >= TOUCH_EVERY):
        row.last_seen_at = now
        db.commit()
    return row


def revoke_session(db: Session, token: str | None) -> None:
    row = load_session(db, token, touch=False)
    if row is not None:
        row.revoked_at = utcnow()
        db.commit()


def revoke_user_sessions(db: Session, user_id: int, keep_session_id: int | None = None) -> int:
    """Sign a user out everywhere (optionally keeping the current session).
    Used after a password change or an admin password reset."""
    rows = db.scalars(
        select(AuthSession).where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
    ).all()
    now = utcnow()
    count = 0
    for row in rows:
        if row.id != keep_session_id:
            row.revoked_at = now
            count += 1
    return count


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_hours * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


def get_current_session(request: Request, db: Session = Depends(get_db)) -> AuthSession | None:
    return load_session(db, request.cookies.get(SESSION_COOKIE))


def get_optional_user(row: AuthSession | None = Depends(get_current_session)) -> User | None:
    return row.user if row else None


def get_current_user(user: User | None = Depends(get_optional_user)) -> User:
    """Dependency for every protected route. Never trusts a user id sent by
    the browser; the user always comes from the verified session."""
    if user is None:
        raise NotAuthenticated()
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    """Dependency for account creation and deletion. Enforced on the server,
    so hiding the admin link is not the only protection."""
    if not user.is_admin:
        raise Forbidden()
    return user
