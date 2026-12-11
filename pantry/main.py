"""FastAPI application: the only component reachable from the internet.

Run locally:   uvicorn pantry.main:app --reload
On the host:   see deploy/systemd/pantry.service
"""

import logging

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path

from .auth import Forbidden, NotAuthenticated, get_current_user
from .models import User
from .routes_admin import router as admin_router
from .routes_auth import router as auth_router
from .web import render

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

app = FastAPI(title="Food Pantry Referral Guide", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=str(Path(__file__).with_name("static"))), name="static")


@app.exception_handler(NotAuthenticated)
def _not_authenticated(request: Request, _exc: NotAuthenticated):
    if request.method == "GET":
        return RedirectResponse("/login", status_code=303)
    return HTMLResponse(
        "<h1>401 Sign-in required</h1><p><a href='/login'>Sign in</a> to continue.</p>",
        status_code=401,
    )


@app.exception_handler(Forbidden)
def _forbidden(request: Request, _exc: Forbidden):
    return HTMLResponse(
        "<h1>403 Forbidden</h1><p>Only an administrator can manage accounts.</p>",
        status_code=403,
    )


@app.get("/healthz")
def healthz():
    return {"ok": True}


app.include_router(auth_router)
app.include_router(admin_router)


@app.get("/referrals")
def referrals_placeholder(request: Request, user: User = Depends(get_current_user)):
    return render(request, "placeholder.html", user=user)
