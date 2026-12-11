"""FastAPI application: the only component reachable from the internet.

Run locally:   uvicorn pantry.main:app --reload
On the host:   see deploy/systemd/pantry.service
"""

import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from .auth import Forbidden, NotAuthenticated
from .routes_admin import router as admin_router
from .routes_auth import router as auth_router
from .routes_pages import router as pages_router
from .chat import router as chat_router
from .routes_referrals import router as referrals_router
from .web import render

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

app = FastAPI(title="Food Pantry Referral Guide", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=str(Path(__file__).with_name("static"))), name="static")


def _error_page(request: Request, status: int, title: str, message: str, action: tuple[str, str]):
    return render(
        request, "error.html", status_code=status,
        code=status, title=title, message=message, action=action,
    )


@app.exception_handler(NotAuthenticated)
def _not_authenticated(request: Request, _exc: NotAuthenticated):
    if request.method == "GET":
        return RedirectResponse("/login", status_code=303)
    return _error_page(
        request, 401, "Sign-in required",
        "Your session has ended or you are not signed in, so nothing was sent or saved.",
        ("/login", "Sign in"),
    )


@app.exception_handler(Forbidden)
def _forbidden(request: Request, _exc: Forbidden):
    return _error_page(
        request, 403, "Forbidden",
        "Only an administrator can manage accounts. This request was refused and nothing was changed.",
        ("/dashboard", "Back to dashboard"),
    )


@app.exception_handler(StarletteHTTPException)
def _http_error(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404:
        return _error_page(
            request, 404, "Not found",
            "This page or sheet does not exist, or it belongs to another account.",
            ("/dashboard", "Back to dashboard"),
        )
    return _error_page(request, exc.status_code, "Something went wrong", str(exc.detail), ("/dashboard", "Back to dashboard"))


@app.get("/healthz")
def healthz():
    return {"ok": True}


app.include_router(auth_router)
app.include_router(pages_router)
app.include_router(admin_router)
app.include_router(referrals_router)
app.include_router(chat_router)
