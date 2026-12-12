"""Dashboard and the read-only pantry directory."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .auth import get_current_user
from .db import get_db
from .directory import area_sort_key, group_pantries, neighborhoods
from .cli import MIN_PASSWORD
from .models import ROLE_USER, STATUS_SAVED, WEEKDAYS, AuthSession, Pantry, Sheet, User
from .web import render

router = APIRouter()


@router.get("/dashboard")
def dashboard(request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return dashboard_page(request, db, user)


def dashboard_page(request: Request, db: Session, user: User, status_code: int = 200, **ctx):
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
    team = []
    if user.is_admin:
        # Admin overview: counts and sign-in times only. Sheet contents stay
        # private to their owners (ownership is checked on every sheet route).
        volunteers = db.scalars(select(User).where(User.role == ROLE_USER).order_by(User.full_name, User.username)).all()
        sheet_counts = dict(db.execute(
            select(Sheet.owner_id, func.count()).where(Sheet.status == STATUS_SAVED).group_by(Sheet.owner_id)
        ).all())
        last_sign_in = dict(db.execute(
            select(AuthSession.user_id, func.max(AuthSession.created_at)).group_by(AuthSession.user_id)
        ).all())
        online = {s.user_id for s in db.scalars(select(AuthSession).where(AuthSession.revoked_at.is_(None))).all() if s.is_active}
        team = [
            {"user": v, "sheets": sheet_counts.get(v.id, 0), "last": last_sign_in.get(v.id), "online": v.id in online}
            for v in volunteers
        ]
        stats["volunteers"] = len(volunteers)
        stats["online"] = sum(1 for t in team if t["online"])
        stats["team_sheets"] = sum(t["sheets"] for t in team)
    return render(
        request, "dashboard.html", user=user, active="dashboard", stats=stats, recent=recent, team=team,
        min_password=MIN_PASSWORD, status_code=status_code, **ctx,
    )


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

    # One listing per pantry: a pantry open on several days is one row with all its hours.
    grouped: dict[str, list] = {}
    for listing in group_pantries(rows):
        grouped.setdefault(listing.neighborhood, []).append(listing)
    grouped = dict(sorted(grouped.items(), key=lambda kv: area_sort_key(kv[0])))
    pantry_count = sum(len(v) for v in grouped.values())
    return render(
        request, "directory.html", user=user, active="directory",
        grouped=grouped, total=len(rows), pantry_count=pantry_count,
        neighborhoods=neighborhoods(db), weekdays=WEEKDAYS,
        f={"neighborhood": neighborhood, "weekday": weekday},
    )
