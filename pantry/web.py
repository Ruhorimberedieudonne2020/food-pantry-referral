"""Shared template setup."""

from pathlib import Path

from fastapi import Request
from fastapi.templating import Jinja2Templates

from .models import User

templates = Jinja2Templates(directory=str(Path(__file__).with_name("templates")))


def render(request: Request, name: str, user: User | None = None, status_code: int = 200, **ctx):
    return templates.TemplateResponse(
        request, name, {"user": user, **ctx}, status_code=status_code
    )
