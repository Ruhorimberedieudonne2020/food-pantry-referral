"""Directory filtering. This is plain SQL; the model never decides which
pantries match."""

from datetime import time

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Pantry


def neighborhoods(db: Session) -> list[str]:
    return list(db.scalars(select(Pantry.neighborhood).distinct().order_by(Pantry.neighborhood)))


def find_matches(db: Session, neighborhood: str, weekday: int, start: time, end: time) -> list[Pantry]:
    """Pantries in the neighborhood, open on that weekday, whose hours
    overlap [start, end]. Earliest opening first."""
    stmt = (
        select(Pantry)
        .where(func.lower(Pantry.neighborhood) == neighborhood.strip().lower())
        .where(Pantry.weekday == weekday)
        .where(Pantry.opens_at < end)
        .where(Pantry.closes_at > start)
        .order_by(Pantry.opens_at, Pantry.name)
    )
    return list(db.scalars(stmt))


def get_by_ids(db: Session, ids: list[int]) -> list[Pantry]:
    if not ids:
        return []
    rows = db.scalars(select(Pantry).where(Pantry.id.in_(ids))).all()
    by_id = {r.id: r for r in rows}
    return [by_id[i] for i in ids if i in by_id]


def fmt_time(t: time) -> str:
    """17:30 -> '5:30 p.m.'"""
    hour = t.hour % 12 or 12
    suffix = "a.m." if t.hour < 12 else "p.m."
    return f"{hour}:{t.minute:02d} {suffix}"
