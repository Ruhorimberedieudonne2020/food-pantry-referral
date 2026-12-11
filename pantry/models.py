"""Tables: users, sessions, pantries (the directory), and sheets (drafts and
saved referral sheets, each owned by one user)."""

from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    Time,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

ROLE_ADMIN = "admin"
ROLE_USER = "user"

STATUS_DRAFT = "draft"
STATUS_SAVED = "saved"

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default=ROLE_USER)
    # Profile. Nullable because accounts made before these columns existed
    # (and the CLI-created admin) may not have them; the page falls back to
    # the username. Contact is optional and shown only to the admin and the
    # account owner.
    full_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    contact: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    # Deleting a user removes their sessions and sheets, so an existing
    # session stops working immediately and their saved work is gone.
    sessions: Mapped[list["AuthSession"]] = relationship(
        back_populates="user", cascade="all, delete-orphan", passive_deletes=True
    )
    sheets: Mapped[list["Sheet"]] = relationship(
        back_populates="owner", cascade="all, delete-orphan", passive_deletes=True
    )
    chat_messages: Mapped[list["ChatMessage"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True
    )

    @property
    def is_admin(self) -> bool:
        return self.role == ROLE_ADMIN

    @property
    def display_name(self) -> str:
        return self.full_name or self.username


class AuthSession(Base):
    """Server-side login session. The browser holds the raw random token;
    only its SHA-256 hash is stored here."""

    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Short browser/OS label (e.g. "Chrome on macOS") for the Settings page's
    # list of signed-in devices. Not used for any security decision.
    device: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # Last request made with this session; refreshed at most once a minute.
    # A session unused for SESSION_IDLE_MINUTES stops working.
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped[User] = relationship(back_populates="sessions")

    def idle_deadline(self, idle_minutes: int) -> datetime:
        seen = self.last_seen_at or self.created_at
        seen = seen if seen.tzinfo else seen.replace(tzinfo=timezone.utc)
        return seen + timedelta(minutes=idle_minutes)

    def ends_at(self, idle_minutes: int) -> datetime:
        """When this session stops working: the idle deadline or the fixed
        expiry, whichever comes first."""
        exp = self.expires_at if self.expires_at.tzinfo else self.expires_at.replace(tzinfo=timezone.utc)
        return min(exp, self.idle_deadline(idle_minutes))

    @property
    def is_active(self) -> bool:
        from .config import settings

        return self.revoked_at is None and self.ends_at(settings.session_idle_minutes) > utcnow()


class ChatMessage(Base):
    """One message of a user's help-assistant conversation. Owned by one
    user; deleted with the user (ON DELETE CASCADE)."""

    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)        # user | assistant
    content: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str | None] = mapped_column(String(16), nullable=True)  # guide | model | error
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Pantry(Base):
    """One opening slot from the pantry directory."""

    __tablename__ = "pantries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    neighborhood: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    address: Mapped[str] = mapped_column(String(200), nullable=False)
    weekday: Mapped[int] = mapped_column(Integer, nullable=False)  # 0 = Monday
    opens_at: Mapped[time] = mapped_column(Time, nullable=False)
    closes_at: Mapped[time] = mapped_column(Time, nullable=False)
    phone: Mapped[str] = mapped_column(String(32), nullable=False)
    what_to_bring: Mapped[str] = mapped_column(String(200), nullable=False)
    pickup_note: Mapped[str] = mapped_column(String(200), nullable=False)
    last_verified: Mapped[date] = mapped_column(Date, nullable=False)

    @property
    def day_name(self) -> str:
        return WEEKDAYS[self.weekday]


class Sheet(Base):
    """A referral sheet the model wrote. Starts as a draft; the volunteer
    checks it against the kept rows and either saves or discards it."""

    __tablename__ = "sheets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    owner_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=STATUS_DRAFT)

    # What the volunteer asked for
    neighborhood: Mapped[str] = mapped_column(String(80), nullable=False)
    weekday: Mapped[int] = mapped_column(Integer, nullable=False)
    window_start: Mapped[time] = mapped_column(Time, nullable=False)
    window_end: Mapped[time] = mapped_column(Time, nullable=False)
    pantry_ids: Mapped[str] = mapped_column(String(200), nullable=False)  # "3,7"

    # What the model returned, plus the measurement for the README
    content: Mapped[str] = mapped_column(Text, nullable=False)
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    saved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    owner: Mapped[User] = relationship(back_populates="sheets")

    @property
    def pantry_id_list(self) -> list[int]:
        return [int(x) for x in self.pantry_ids.split(",") if x]

    @property
    def day_name(self) -> str:
        return WEEKDAYS[self.weekday]
