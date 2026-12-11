"""Referral flow: form -> SQL filter -> vLLM draft -> volunteer checks ->
Save or Discard. Every route requires a valid session, and every sheet is
looked up by (id, owner_id) so one user can never open another's sheet."""

import logging
from datetime import time

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from .auth import get_current_user
from .db import get_db
from .directory import find_matches, fmt_time, get_by_ids, neighborhoods
from .llm import SheetGenerator, check_sheet, generate_sheet
from .models import STATUS_DRAFT, STATUS_SAVED, WEEKDAYS, Sheet, User, utcnow
from .web import render

router = APIRouter()
log = logging.getLogger("pantry.referrals")


def get_generator() -> SheetGenerator:
    """Dependency so tests can swap in a fake model."""
    return generate_sheet


def _form_page(request: Request, db: Session, user: User, status_code: int = 200, **ctx):
    saved = db.scalars(
        select(Sheet)
        .where(Sheet.owner_id == user.id, Sheet.status == STATUS_SAVED)
        .order_by(Sheet.saved_at.desc())
    ).all()
    return render(
        request,
        "referrals.html",
        user=user,
        neighborhoods=neighborhoods(db),
        weekdays=WEEKDAYS,
        saved=saved,
        fmt_time=fmt_time,
        status_code=status_code,
        **ctx,
    )


def _own_sheet(db: Session, sheet_id: int, user: User) -> Sheet:
    sheet = db.scalar(select(Sheet).where(Sheet.id == sheet_id, Sheet.owner_id == user.id))
    if sheet is None:
        # Same answer whether the sheet does not exist or belongs to someone
        # else, so ids of other users' sheets are not revealed.
        raise HTTPException(status_code=404, detail="Sheet not found")
    return sheet


@router.get("/referrals")
def referrals_page(request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _form_page(request, db, user, notice=request.query_params.get("notice"))


@router.post("/referrals")
def create_referral(
    request: Request,
    neighborhood: str = Form(""),
    weekday: int = Form(...),
    window_start: str = Form("00:00"),
    window_end: str = Form("23:59"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
    generator: SheetGenerator = Depends(get_generator),
):
    form = {"neighborhood": neighborhood, "weekday": weekday, "window_start": window_start, "window_end": window_end}
    try:
        start = time.fromisoformat(window_start or "00:00")
        end = time.fromisoformat(window_end or "23:59")
    except ValueError:
        return _form_page(request, db, user, error="Enter times as HH:MM.", form=form, status_code=400)
    if not neighborhood.strip() or not 0 <= weekday <= 6:
        return _form_page(request, db, user, error="Choose a neighborhood and a day.", form=form, status_code=400)
    if start >= end:
        return _form_page(request, db, user, error="The pickup window must end after it starts.", form=form, status_code=400)

    rows = find_matches(db, neighborhood, weekday, start, end)
    if not rows:
        return _form_page(
            request, db, user, form=form,
            error=f"No pantry in {neighborhood} is open on {WEEKDAYS[weekday]} between "
                  f"{fmt_time(start)} and {fmt_time(end)}. No request was sent to the model.",
        )

    try:
        gen = generator(rows, neighborhood.strip(), WEEKDAYS[weekday])
    except Exception:  # network error, timeout, vLLM down
        log.exception("vLLM request failed")
        return _form_page(
            request, db, user, form=form, status_code=502,
            error="The model server did not answer. Try again in a minute.",
        )

    sheet = Sheet(
        owner_id=user.id,
        status=STATUS_DRAFT,
        neighborhood=neighborhood.strip(),
        weekday=weekday,
        window_start=start,
        window_end=end,
        pantry_ids=",".join(str(r.id) for r in rows),
        content=gen.content,
        model=gen.model,
        latency_ms=gen.latency_ms,
        prompt_tokens=gen.prompt_tokens,
        completion_tokens=gen.completion_tokens,
    )
    db.add(sheet)
    db.commit()
    return RedirectResponse(f"/sheets/{sheet.id}", status_code=303)


@router.get("/sheets/{sheet_id}")
def view_sheet(sheet_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    sheet = _own_sheet(db, sheet_id, user)
    rows = get_by_ids(db, sheet.pantry_id_list)
    return render(
        request,
        "sheet.html",
        user=user,
        sheet=sheet,
        rows=rows,
        checks=check_sheet(sheet.content, rows),
        fmt_time=fmt_time,
        notice=request.query_params.get("notice"),
    )


@router.post("/sheets/{sheet_id}/save")
def save_sheet(sheet_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    sheet = _own_sheet(db, sheet_id, user)
    if sheet.status != STATUS_SAVED:
        sheet.status = STATUS_SAVED
        sheet.saved_at = utcnow()
        db.commit()
    return RedirectResponse(f"/sheets/{sheet.id}?notice=Saved", status_code=303)


@router.post("/sheets/{sheet_id}/discard")
def discard_sheet(sheet_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    sheet = _own_sheet(db, sheet_id, user)
    db.delete(sheet)
    db.commit()
    return RedirectResponse("/referrals?notice=Sheet+discarded", status_code=303)
