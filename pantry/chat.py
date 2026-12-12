"""Help assistant (chatbot), following the course's chat request flow:

GET  /chat          chat page; no valid session -> redirect to login;
                    loads the signed-in user's saved history
POST /chat          checks the session again, stores the user's message,
                    sends the conversation to vLLM on the private model
                    server (or answers from the built-in help guide), stores
                    the response, and returns the updated conversation
GET  /chat/history  the user's saved conversation as JSON (for the panel)
POST /chat/clear    deletes the user's conversation

Every query is filtered by the signed-in user's id, so a user only ever sees
their own messages. The vLLM endpoint and key stay on the server."""

import logging
import re
import time as _time
from dataclasses import dataclass
from typing import Protocol

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .auth import get_current_user
from .config import settings
from .db import get_db
from .llm import _get_client, clean_output
from .models import ChatMessage, User
from .web import render

log = logging.getLogger("pantry.chat")
router = APIRouter()

MAX_TURNS = 12          # recent messages sent to the model
HISTORY_LIMIT = 100     # messages shown in the conversation
MAX_CHARS = 1000        # per message
MAX_REPLY_TOKENS = 160   # keeps answers short and the CPU model fast

# The assistant's main job is helping people use this app, so the server
# gives the model an accurate how-to guide for the signed-in user's role.
GUIDE_EVERYONE = """\
HOW TO USE THE PANTRY REFERRAL GUIDE
- Write a referral: click New referral. Choose the neighborhood, the day, and the time window the person can travel (leave 23:59 for any time after). Click Write referral sheet. The app keeps only pantries open in that window, and the model writes one short paragraph per pantry. It takes about 10 to 20 seconds.
- Check the draft: the sheet appears next to the directory rows it came from, with automatic checks (name, address, phone, opening time, number of entries). Save only if every check is green and the facts match.
- Save or discard: click Save sheet to keep it, or Discard to delete the draft. Saved sheets stay after you sign out and after the app restarts.
- Find a saved sheet: click Saved sheets. Search by pantry, street, or phone, or filter by neighborhood. Open a sheet to view it.
- Print a sheet: open a saved sheet and click Print. Only the sheet text is printed.
- Delete a saved sheet: open it and click Delete. This cannot be undone.
- No pantry open: if no pantry matches the window, the app says so and nothing is sent to the model. Try a wider window or another day.
- Directory: shows every pantry row with hours, address, phone, what to bring, and how to get in. Filter by neighborhood and day.
- Settings (gear icon or Settings in the menu): edit your full name and optional contact; change your password (enter the current one, then the new one twice, at least 8 characters); see your signed-in devices and click Sign out all other devices.
- Log out: the Log out button at the top right.
- Privacy: your saved sheets are visible only to you. Not even the administrator can read them.
- For security you are signed out after 30 minutes without activity (a warning with a Stay signed in button appears 2 minutes before) and after 8 hours at most. Then sign in again with your username and password.
"""

GUIDE_VOLUNTEER = """\
- Forgot your password: ask the desk administrator to reset it, then change it in Settings.
- Volunteers cannot create, edit, or delete accounts. Only the administrator can.
"""

GUIDE_ADMIN = """\
ADMINISTRATOR TASKS (this user is the administrator)
- Add a volunteer: Accounts, click Add volunteer to open the New volunteer form. Enter full name, username (no spaces), optional contact phone or email, and a first password twice. Click Create account. Tell them the password in person.
- Edit a volunteer: Accounts, click Edit on their row, change name or contact, Save details. Usernames cannot change.
- Reset a volunteer's password: Accounts, click Reset password on their row. Type a new password or click Generate, then Set new password. The volunteer is signed out on every device.
- Remove a volunteer: Accounts, click the trash icon on their row and confirm. Their account, saved sheets, and sessions are deleted, and their open browser loses access immediately.
- The dashboard shows volunteer count, who is signed in, and how many sheets each saved (counts only, never the content).
- The administrator account itself is created once on the server with a command and has no web reset. Change its password in Settings and keep it safe.
"""


def build_system_prompt(user: User) -> str:
    role = "administrator" if user.is_admin else "volunteer"
    guide = GUIDE_EVERYONE + (GUIDE_ADMIN if user.is_admin else GUIDE_VOLUNTEER)
    return (
        f"You are the friendly help assistant inside the Pantry Referral Guide web app of a campus "
        f"food-security desk. You are talking to {user.display_name}, a {role}. Your main job is to help "
        f"them use the app: give short, clear, numbered steps based only on the guide below, using the "
        f"exact button and page names. If the guide does not cover something, say you are not sure and "
        f"suggest where to look. You may also answer general questions. Keep every answer under 80 "
        f"words: at most 5 short points, the most useful first, no filler. For specific pantry "
        f"hours, addresses, or phone numbers, tell them to check the Directory page, because you may be "
        f"wrong. Never ask for, repeat, or guess passwords.\n\n{guide}"
    )


# ---- Built-in help answers ---------------------------------------------------
# The small model sometimes invents steps, so the most common how-to questions
# are answered from this exact guide (instant and always correct). Anything
# else goes to the model. Each topic: who it is for, the word groups that must
# all appear (any alternative per group), and the answer.
_ADMIN_ONLY = "Only the administrator can do that. Ask the desk administrator, who manages accounts on the Accounts page."

HELP_TOPICS = [
    # administrator tasks (checked first; volunteers get _ADMIN_ONLY)
    ("reset_volunteer_password", "admin", [["reset", "change", "new", "forgot"], ["password"], ["volunteer", "user", "their", "his", "her", "someone"]],
     "1. Open Accounts in the menu.\n2. Find the volunteer and click Reset password on their row.\n3. Type a new password twice, or click Generate to create one (Show reveals it).\n4. Click Set new password.\nThe volunteer is signed out on every device. Tell them the new password in person; they can change it later in Settings."),
    ("add_volunteer", "admin", [["add", "create", "new", "make", "register"], ["volunteer", "user", "account", "member"]],
     "1. Open Accounts in the menu (or click Add volunteer on the Dashboard).\n2. Click Add volunteer. In the New volunteer form, enter their full name, a username (no spaces), and optionally a contact phone or email.\n3. Enter a first password twice (at least 8 characters).\n4. Click Create account.\nNo email is sent. Tell them the username and password in person; they can change the password in Settings."),
    ("edit_volunteer", "admin", [["edit", "change", "update", "rename", "fix"], ["volunteer", "user"], ["name", "contact", "phone", "email", "details"]],
     "1. Open Accounts in the menu.\n2. Click Edit on the volunteer's row.\n3. Change the full name or contact, then click Save details.\nUsernames cannot be changed."),
    ("remove_volunteer", "admin", [["remove", "delete", "deactivate"], ["volunteer", "user", "account", "member"]],
     "1. Open Accounts in the menu.\n2. Click the trash icon on the volunteer's row and confirm.\nTheir account, saved sheets, and sessions are deleted. Their open browser loses access immediately, and their old password stops working. This cannot be undone."),
    # everyone
    ("admin_forgot_password", "admin_self", [["forgot", "forget", "lost", "locked"], ["password"]],
     "The administrator account has no web reset, by design. If you are still signed in, change it now in Settings, under Password. Otherwise someone with access to the app server has to reset it there. For volunteers who forget theirs, use Reset password on the Accounts page."),
    ("forgot_password", "all", [["forgot", "forget", "lost", "locked"], ["password"]],
     "Ask the desk administrator to reset it. They will give you a new password in person. Then sign in and choose your own in Settings, under Password."),
    ("sign_out_devices", "all", [["sign", "log"], ["out"], ["device", "devices", "computer", "phone", "everywhere"]],
     "1. Open Settings.\n2. Go to Signed-in devices. It lists where you are signed in, with This device marked.\n3. Click Sign out all other devices and confirm.\nThis browser stays signed in."),
    ("change_password", "all", [["change", "update", "new", "reset", "set"], ["password"]],
     "1. Open Settings (the gear icon or Settings in the menu).\n2. Under Password, enter your current password.\n3. Enter the new password twice (at least 8 characters, different from the current one). Show reveals what you typed.\n4. Click Update password.\nYour other devices are signed out; this one stays signed in."),
    ("profile", "all", [["change", "edit", "update", "add", "set"], ["name", "contact", "phone", "email", "profile"]],
     "1. Open Settings.\n2. Under Profile, edit your full name or contact phone or email.\n3. Click Save profile.\nYour username cannot be changed."),
    ("no_pantry", "all", [["no", "none", "nothing", "zero", "empty"], ["pantry", "pantries", "open", "results", "match"]],
     "If no pantry is open in the window you chose, the app tells you and sends nothing to the model. Try a wider time window, another day, or a nearby neighborhood. You can browse every pantry in the Directory."),
    ("write_referral", "all", [["write", "make", "create", "start", "new", "generate"], ["referral", "sheet"]],
     "1. Click New referral.\n2. Choose the neighborhood and the day.\n3. Set the time window the person can travel (leave 23:59 for any time after).\n4. Click Write referral sheet and wait 10 to 20 seconds.\n5. Check the draft against the directory rows and the automatic checks, then click Save sheet (or Discard)."),
    ("save_print", "all", [["save", "print", "keep"], ["sheet", "referral", "it"]],
     "Save: after writing a referral, check the draft and click Save sheet. Saved sheets stay after you sign out and after restarts.\nPrint: open Saved sheets, open the sheet, and click Print. Only the sheet text is printed."),
    ("find_sheet", "all", [["find", "see", "open", "view", "where"], ["saved", "sheet", "sheets", "referral"]],
     "Click Saved sheets in the menu. Search by pantry, street, or phone, or filter by neighborhood, then click Open. Only you can see your sheets."),
    ("delete_sheet", "all", [["delete", "remove"], ["sheet", "referral"]],
     "Open the sheet from Saved sheets and click Delete, then confirm. This cannot be undone. A draft you have not saved can be dropped with Discard."),
    ("session_timeout", "all", [["why", "automatically", "keeps", "kicked", "timeout", "inactive", "inactivity", "long", "expire", "expired"], ["out", "off", "signed", "logged", "session", "timeout", "stay", "expire", "expired"]],
     f"For security, the app signs you out after {settings.session_idle_minutes} minutes without activity, which matters on shared desk computers. Two minutes before, a notice appears; click Stay signed in to continue. You are also signed out {settings.session_hours} hours after signing in. Just sign in again; your saved sheets and chat are kept."),
    ("logout", "all", [["log", "sign"], ["out", "off"]],
     "Click the log-out icon at the top right of any page. Signing in again needs your username and password."),
]

_WORD_RE = re.compile(r"[a-z]+")


def match_help(question: str, user: User) -> tuple[str, str] | None:
    """Return (topic, answer) when every word group of a topic appears in
    the question; otherwise None (the model answers)."""
    words = set(_WORD_RE.findall(question.lower()))
    for topic, audience, groups, answer in HELP_TOPICS:
        if audience == "admin_self" and not user.is_admin:
            continue
        if all(words & set(g) for g in groups):
            if audience == "admin" and not user.is_admin:
                return topic, _ADMIN_ONLY
            return topic, answer
    return None


class ChatIn(BaseModel):
    message: str


@dataclass
class ChatReply:
    reply: str
    model: str
    latency_ms: int


class ChatBackend(Protocol):
    def __call__(self, messages: list[dict], system_prompt: str) -> ChatReply: ...


_ITEM_RE = re.compile(r"^\s*(\d+[.)]|[-*•])(\s+|$)")
_NUM_RE = re.compile(r"^(\s*)\d+([.)])")


def tidy_reply(text: str, max_items: int = 5) -> str:
    """Small models repeat themselves and get cut off mid-list. Drop repeated
    lines, keep at most max_items list points, and drop a dangling last line."""
    out, seen, items = [], set(), 0
    for line in text.splitlines():
        key = _ITEM_RE.sub("", line).strip().lower().rstrip(".")
        if key and key in seen:
            continue
        if _ITEM_RE.match(line):
            if not key:                      # e.g. "14." with nothing after it
                continue
            items += 1
            if items > max_items:
                continue
            line = _NUM_RE.sub(lambda m: f"{m.group(1)}{items}{m.group(2)}", line)  # renumber after drops
        if key:
            seen.add(key)
        out.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def vllm_chat(messages: list[dict], system_prompt: str) -> ChatReply:
    start = _time.perf_counter()
    resp = _get_client().chat.completions.create(
        model=settings.vllm_model,
        messages=[{"role": "system", "content": system_prompt}, *messages],
        temperature=0.2,
        max_tokens=MAX_REPLY_TOKENS,
        frequency_penalty=0.5,
        extra_body={"repetition_penalty": 1.15},  # vLLM option; small models tend to loop
    )
    latency_ms = round((_time.perf_counter() - start) * 1000)
    reply = ChatReply(tidy_reply(clean_output(resp.choices[0].message.content or "")), resp.model or settings.vllm_model, latency_ms)
    usage = resp.usage
    log.info(
        "vllm_chat model=%s turns=%d latency_ms=%d prompt_tokens=%s completion_tokens=%s",
        reply.model, len(messages), latency_ms,
        usage.prompt_tokens if usage else None, usage.completion_tokens if usage else None,
    )
    return reply


def get_chat_backend() -> ChatBackend:
    """Dependency so tests can swap in a fake model."""
    return vllm_chat


def _history(db: Session, user: User, limit: int = HISTORY_LIMIT) -> list[ChatMessage]:
    rows = db.scalars(
        select(ChatMessage).where(ChatMessage.owner_id == user.id)
        .order_by(ChatMessage.id.desc()).limit(limit)
    ).all()
    return list(reversed(rows))


def _as_json(rows: list[ChatMessage]) -> list[dict]:
    return [
        {"role": m.role, "content": m.content, "source": m.source, "model": m.model, "latency_ms": m.latency_ms}
        for m in rows
    ]


@router.get("/chat")
def chat_page(request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return render(request, "chat.html", user=user, active="chat", history=_as_json(_history(db, user)))


@router.get("/chat/history")
def chat_history(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return {"messages": _as_json(_history(db, user))}


@router.post("/chat")
def chat(
    body: ChatIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),     # the session is checked again on every prompt
    backend: ChatBackend = Depends(get_chat_backend),
):
    text = body.message.strip()
    if not text:
        return JSONResponse({"error": "Type a message first."}, status_code=400)
    if len(text) > MAX_CHARS:
        return JSONResponse({"error": f"Messages can be at most {MAX_CHARS} characters."}, status_code=400)

    # 1. Store the user's message.
    db.add(ChatMessage(owner_id=user.id, role="user", content=text))
    db.commit()

    # 2. Answer: exact help-guide answer, or the model with recent history.
    hit = match_help(text, user)
    if hit:
        topic, answer = hit
        log.info("chat_guide topic=%s user_id=%s", topic, user.id)
        reply = ChatMessage(owner_id=user.id, role="assistant", content=answer, source="guide", model="help guide", latency_ms=0)
    else:
        context = [{"role": m.role, "content": m.content} for m in _history(db, user, MAX_TURNS)]
        try:
            r = backend(context, build_system_prompt(user))
        except Exception:  # model down, timeout, etc. Do not leak details.
            log.exception("vllm_chat failed user_id=%s", user.id)
            return JSONResponse(
                {"error": "The assistant is not reachable right now. Try again in a minute.",
                 "messages": _as_json(_history(db, user))},
                status_code=502,
            )
        reply = ChatMessage(owner_id=user.id, role="assistant", content=r.reply or "(no answer)",
                            source="model", model=r.model, latency_ms=r.latency_ms)

    # 3. Store the response, 4. return the updated conversation.
    db.add(reply)
    db.commit()
    return {"messages": _as_json(_history(db, user))}


@router.post("/chat/clear")
def chat_clear(request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    db.execute(delete(ChatMessage).where(ChatMessage.owner_id == user.id))
    db.commit()
    if "application/json" in request.headers.get("accept", ""):
        return {"messages": []}
    return RedirectResponse("/chat", status_code=303)
