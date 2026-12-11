"""Shell commands run on the app host:

    python -m pantry.cli init-db          create the tables
    python -m pantry.cli seed-directory   load the pantry directory (real DMV pantries)
    python -m pantry.cli create-admin     one-time: create the first admin
"""

import argparse
import getpass
import json
import re
import sys
from datetime import date, time
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import SessionLocal, init_db
from .models import ROLE_ADMIN, WEEKDAYS, Pantry, User
from .security import hash_password

SEED_FILE = Path(__file__).with_name("seed_directory.json")
MAX_USERNAME = 64
MIN_PASSWORD = 8
MAX_NAME = 120
MAX_CONTACT = 120
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE_RE = re.compile(r"^[0-9+()\-. ]+$")


def validate_password(password: str, confirm: str) -> str | None:
    """Shared rule for new accounts, password changes, and admin resets."""
    if len(password) < MIN_PASSWORD:
        return f"Password must be at least {MIN_PASSWORD} characters."
    if password != confirm:
        return "The two passwords do not match."
    return None


def validate_profile(full_name: str, contact: str) -> tuple[str, str | None, str | None]:
    """Full name is required; contact is optional but must look like a phone
    number or an email address. Returns (clean_name, clean_contact_or_None, error)."""
    full_name = " ".join(full_name.split())
    contact = contact.strip()
    if not full_name:
        return full_name, contact or None, "Full name cannot be empty."
    if len(full_name) > MAX_NAME:
        return full_name, contact or None, f"Full name must be at most {MAX_NAME} characters."
    if contact:
        digits = sum(ch.isdigit() for ch in contact)
        is_email = "@" in contact and _EMAIL_RE.match(contact)
        is_phone = "@" not in contact and _PHONE_RE.match(contact) and 7 <= digits <= 15
        if len(contact) > MAX_CONTACT or not (is_email or is_phone):
            return full_name, contact, "Contact must be a phone number or an email address."
    return full_name, contact or None, None


def validate_new_account(username: str, password: str, confirm: str) -> tuple[str, str | None]:
    """Shared by the CLI and the admin page. Returns (clean_username, error)."""
    # Normalize like an email address would be: trim and lowercase, so
    # "Vol1" and "vol1" are the same account.
    username = username.strip().lower()
    if not username:
        return username, "Username cannot be empty."
    if len(username) > MAX_USERNAME:
        return username, f"Username must be at most {MAX_USERNAME} characters."
    if any(c.isspace() for c in username):
        return username, "Username cannot contain spaces."
    return username, validate_password(password, confirm)


def cmd_init_db() -> int:
    init_db()
    print("Database tables are ready.")
    return 0


def seed_directory(db: Session, path: Path = SEED_FILE) -> int:
    rows = json.loads(path.read_text())
    db.query(Pantry).delete()
    for r in rows:
        db.add(
            Pantry(
                name=r["name"],
                neighborhood=r["neighborhood"],
                address=r["address"],
                weekday=WEEKDAYS.index(r["weekday"]),
                opens_at=time.fromisoformat(r["opens_at"]),
                closes_at=time.fromisoformat(r["closes_at"]),
                phone=r["phone"],
                what_to_bring=r["what_to_bring"],
                pickup_note=r["pickup_note"],
                last_verified=date.fromisoformat(r["last_verified"]),
            )
        )
    db.commit()
    return len(rows)


def cmd_seed_directory() -> int:
    init_db()
    with SessionLocal() as db:
        n = seed_directory(db)
    print(f"Loaded {n} pantry directory rows.")
    return 0


def admin_exists(db: Session) -> bool:
    return db.scalar(select(func.count()).select_from(User).where(User.role == ROLE_ADMIN)) > 0


def cmd_create_admin() -> int:
    init_db()
    with SessionLocal() as db:
        if admin_exists(db):
            print("An admin account already exists. Nothing was changed.")
            return 1

        username = input("Admin username: ")
        password = getpass.getpass("Admin password: ")
        confirm = getpass.getpass("Repeat password: ")
        username, error = validate_new_account(username, password, confirm)
        if error:
            print(error)
            return 2
        if db.scalar(select(User).where(func.lower(User.username) == username)):
            print("That username is already taken.")
            return 2

        db.add(User(username=username, password_hash=hash_password(password), role=ROLE_ADMIN))
        db.commit()
    print(f"Admin account '{username}' created.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pantry.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init-db", help="create database tables")
    sub.add_parser("seed-directory", help="load the pantry directory (real DMV pantries)")
    sub.add_parser("create-admin", help="one-time: create the first admin account")
    args = parser.parse_args(argv)

    return {
        "init-db": cmd_init_db,
        "seed-directory": cmd_seed_directory,
        "create-admin": cmd_create_admin,
    }[args.command]()


if __name__ == "__main__":
    sys.exit(main())
