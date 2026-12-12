"""Directory filtering. This is plain SQL; the model never decides which
pantries match."""

from dataclasses import dataclass, field
from datetime import date, time

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Pantry


STATES = [("DC", "Washington, DC"), ("MD", "Maryland"), ("VA", "Virginia")]


def area_state(area: str) -> str:
    """'Northwest DC' -> 'DC'; 'Arlington, VA' -> 'VA'; anything else -> ''."""
    tail = area.replace("(", " ").replace(")", " ").replace(",", " ").split()
    for code, _ in STATES:
        if code in tail:
            return code
    return ""


def area_sort_key(area: str) -> tuple:
    """DC first, then Maryland, then Virginia; A–Z within each state."""
    codes = [c for c, _ in STATES]
    state = area_state(area)
    return (codes.index(state) if state in codes else len(codes), area.lower())


def neighborhoods(db: Session) -> list[str]:
    return sorted(db.scalars(select(Pantry.neighborhood).distinct()), key=area_sort_key)


def by_state(areas: list[str]) -> list[tuple[str, list[str]]]:
    """Areas grouped under state headings, for <optgroup> lists."""
    groups: dict[str, list[str]] = {}
    for a in sorted(areas, key=area_sort_key):
        label = dict(STATES).get(area_state(a), "Other")
        groups.setdefault(label, []).append(a)
    return list(groups.items())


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


DAY_ABBR = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _day_runs(days: list[int]) -> str:
    """[0,1,2,3,4] -> 'Mon–Fri'; [1,3] -> 'Tue, Thu'; [5,6] -> 'Sat, Sun'."""
    days = sorted(set(days))
    runs: list[list[int]] = []
    for d in days:
        if runs and d == runs[-1][-1] + 1:
            runs[-1].append(d)
        else:
            runs.append([d])
    parts = []
    for run in runs:
        if len(run) >= 3:
            parts.append(f"{DAY_ABBR[run[0]]}–{DAY_ABBR[run[-1]]}")
        else:
            parts.extend(DAY_ABBR[d] for d in run)
    return ", ".join(parts)


@dataclass
class PantryListing:
    """One pantry (same name and address) with all its opening days merged."""
    name: str
    neighborhood: str
    address: str
    phone: str
    schedule: list[tuple[str, str]] = field(default_factory=list)   # ("Mon–Fri", "9:00 a.m. – 1:00 p.m.")
    what_to_bring: list[str] = field(default_factory=list)
    pickup_notes: list[str] = field(default_factory=list)
    last_verified: date | None = None
    slots: int = 0


def group_pantries(rows: list[Pantry]) -> list[PantryListing]:
    """Merge directory rows (one per opening day) into one listing per pantry,
    keeping every day, hour, and note. Listings are sorted by name."""
    by_key: dict[tuple[str, str], list[Pantry]] = {}
    for r in rows:
        by_key.setdefault((r.name, r.address), []).append(r)
    listings = []
    for (name, address), group in by_key.items():
        first = group[0]
        hours: dict[tuple[time, time], list[int]] = {}
        for r in group:
            hours.setdefault((r.opens_at, r.closes_at), []).append(r.weekday)
        schedule = [
            (_day_runs(days), f"{fmt_time(o)} – {fmt_time(c)}")
            for (o, c), days in sorted(hours.items(), key=lambda kv: (min(kv[1]), kv[0][0]))
        ]
        listings.append(PantryListing(
            name=name, neighborhood=first.neighborhood, address=address,
            phone=" / ".join(dict.fromkeys(r.phone for r in group)),
            schedule=schedule,
            what_to_bring=list(dict.fromkeys(r.what_to_bring.rstrip(". ") for r in group)),
            pickup_notes=list(dict.fromkeys(r.pickup_note.rstrip(". ") for r in group)),
            last_verified=max(r.last_verified for r in group),
            slots=len(group),
        ))
    return sorted(listings, key=lambda p: p.name.lower())
