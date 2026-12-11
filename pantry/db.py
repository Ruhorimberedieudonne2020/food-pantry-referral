"""Database engine and session factory. Works with SQLite (local) and
PostgreSQL (Amazon RDS) through the same SQLAlchemy code."""

from collections.abc import Iterator

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


def make_engine(url: str) -> Engine:
    kwargs = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    engine = create_engine(url, **kwargs)

    if url.startswith("sqlite"):
        # SQLite ignores foreign keys unless asked, and we rely on
        # ON DELETE CASCADE when an admin deletes an account.
        @event.listens_for(engine, "connect")
        def _enable_fks(dbapi_conn, _record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

    return engine


engine = make_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db(bind: Engine | None = None) -> None:
    from . import models  # noqa: F401  (registers tables on Base.metadata)

    bind = bind or engine
    Base.metadata.create_all(bind=bind)
    _add_missing_columns(bind)
    _ensure_indexes(bind)


# Columns added after the first deployment. create_all() makes new tables
# but never changes existing ones, so these are added here. Additive and
# nullable only: existing rows are kept and get NULL.
_ADDED_COLUMNS = {
    "users": {"full_name": "VARCHAR(120)", "contact": "VARCHAR(120)"},
    "sessions": {"device": "VARCHAR(80)", "last_seen_at": "TIMESTAMP WITH TIME ZONE"},
}


def _add_missing_columns(bind: Engine) -> list[str]:
    added = []
    existing_tables = set(inspect(bind).get_table_names())
    with bind.begin() as conn:
        for table, columns in _ADDED_COLUMNS.items():
            if table not in existing_tables:
                continue
            have = {c["name"] for c in inspect(conn).get_columns(table)}
            for name, sql_type in columns.items():
                if name not in have:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {sql_type}"))
                    added.append(f"{table}.{name}")
    return added


# Usernames must be unique regardless of letter case. The app lowercases them,
# and this index makes the database itself refuse "Verify1" when "verify1"
# exists (works on PostgreSQL and SQLite).
_INDEXES = [
    "CREATE UNIQUE INDEX IF NOT EXISTS users_username_lower_key ON users (lower(username))",
]


def _ensure_indexes(bind: Engine) -> None:
    with bind.begin() as conn:
        for sql in _INDEXES:
            conn.execute(text(sql))
