"""Shared template setup and flash messages.

Redirects carry a short message code (?msg=saved) instead of free text, so
a link cannot make the page display arbitrary words."""

from pathlib import Path

from fastapi import Request
from fastapi.templating import Jinja2Templates

from .config import settings
from .directory import fmt_time
from .models import User

templates = Jinja2Templates(directory=str(Path(__file__).with_name("templates")))
templates.env.globals["fmt_time"] = fmt_time
templates.env.globals["session_hours"] = settings.session_hours
from .directory import by_state  # noqa: E402
templates.env.filters["by_state"] = by_state
templates.env.globals["session_idle_minutes"] = settings.session_idle_minutes


def _asset_version() -> str:
    """Short hash of the stylesheet. It goes into the stylesheet URL
    (style.css?v=...), so browsers fetch the new file after every deploy
    instead of reusing a cached old one."""
    import hashlib

    css = Path(__file__).with_name("static") / "style.css"
    return hashlib.sha256(css.read_bytes()).hexdigest()[:10]


templates.env.globals["asset_version"] = _asset_version()

MESSAGES = {
    "saved": ("success", "Sheet saved. You can find it under Saved sheets."),
    "discarded": ("info", "Draft discarded. Nothing was saved."),
    "deleted-sheet": ("info", "Saved sheet deleted."),
    "password-changed": ("success", "Password changed. Your other signed-in sessions were signed out."),
    "user-created": ("success", "Volunteer account created. Share the username and password with them in person."),
    "user-deleted": ("info", "Account deleted, along with its saved sheets and sessions."),
    "password-reset": ("success", "Password reset. The volunteer was signed out everywhere."),
    "signed-out": ("info", "You have been signed out."),
    "timed-out": ("info", f"You were signed out after {settings.session_idle_minutes} minutes without activity. Sign in again to continue."),
    "profile-saved": ("success", "Your details were saved."),
    "others-signed-out": ("success", "Signed out of all other devices. This one stays signed in."),
    "user-updated": ("success", "Volunteer details updated."),
}


def flash_from(request: Request) -> tuple[str, str] | None:
    return MESSAGES.get(request.query_params.get("msg", ""))


def render(
    request: Request,
    name: str,
    user: User | None = None,
    status_code: int = 200,
    active: str = "",
    **ctx,
):
    ctx.setdefault("flash", flash_from(request))
    return templates.TemplateResponse(
        request, name, {"user": user, "active": active, **ctx}, status_code=status_code
    )
