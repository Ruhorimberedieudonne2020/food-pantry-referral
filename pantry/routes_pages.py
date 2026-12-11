"""Dashboard and the read-only pantry directory."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .auth import get_current_user
from .db import get_db
from .directory import neighborhoods
from .models import STATUS_SAVED, WEEKDAYS, Pantry, Sheet, User
from .web import render

router = APIRouter()


@router.get("/dashboard")
def dashboard(request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    mine = select(func.count()).select_from(Sheet).where(Sheet.owner_id == user.id, Sheet.status == STATUS_SAVED)
    recent = db.scalars(
        select(Sheet)
        .where(Sheet.owner_id == user.id, Sheet.status == STATUS_SAVED)
        .order_by(Sheet.saved_at.desc())
        .limit(5)
    ).all()
    stats = {
        "saved": db.scalar(mine),
        "pantries": db.scalar(select(func.count(func.distinct(Pantry.name))).select_from(Pantry)),
        "neighborhoods": len(neighborhoods(db)),
        "last_verified": db.scalar(select(func.max(Pantry.last_verified))),
    }
    if user.is_admin:
        stats["volunteers"] = db.scalar(select(func.count()).select_from(User).where(User.role == "user"))
    return render(request, "dashboard.html", user=user, active="dashboard", stats=stats, recent=recent)


@router.get("/directory")
def directory(
    request: Request,
    neighborhood: str = "",
    weekday: str = "",
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    stmt = select(Pantry).order_by(Pantry.neighborhood, Pantry.weekday, Pantry.opens_at, Pantry.name)
    if neighborhood:
        stmt = stmt.where(Pantry.neighborhood == neighborhood)
    if weekday.isdigit() and 0 <= int(weekday) <= 6:
        stmt = stmt.where(Pantry.weekday == int(weekday))
    rows = db.scalars(stmt).all()

    grouped: dict[str, list[Pantry]] = {}
    for r in rows:
        grouped.setdefault(r.neighborhood, []).append(r)
    return render(
        request, "directory.html", user=user, active="directory",
        grouped=grouped, total=len(rows), neighborhoods=neighborhoods(db), weekdays=WEEKDAYS,
        f={"neighborhood": neighborhood, "weekday": weekday},
    )
