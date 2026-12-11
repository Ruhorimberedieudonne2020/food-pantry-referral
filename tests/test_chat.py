"""Help assistant, following the chat request flow: the chat page needs a
valid session (else redirect to login) and loads that user's history; each
prompt re-checks the session, stores the user's message, gets an answer
(help guide or vLLM), stores the response, and returns the conversation."""

import pytest
from sqlalchemy import func, select

from pantry import db as dbmod
from pantry.chat import ChatReply, get_chat_backend, tidy_reply
from pantry.main import app
from pantry.models import ChatMessage, User

from .conftest import VOLUNTEER, login

calls = []


def fake_chat(messages, system_prompt):
    calls.append((messages, system_prompt))
    return ChatReply(f"echo: {messages[-1]['content']}", "fake-model", 7)


def broken_chat(messages, system_prompt):
    raise RuntimeError("connection refused to 172.31.24.120:8000 with key sk-secret")


@pytest.fixture(autouse=True)
def _fake_backend():
    calls.clear()
    app.dependency_overrides[get_chat_backend] = lambda: fake_chat
    yield
    app.dependency_overrides.pop(get_chat_backend, None)


def _say(client, text):
    return client.post("/chat", json={"message": text})


def _stored(username=None):
    with dbmod.SessionLocal() as s:
        q = select(func.count()).select_from(ChatMessage)
        if username:
            q = q.join(User, User.id == ChatMessage.owner_id).where(User.username == username)
        return s.scalar(q)


# --- session checks -------------------------------------------------------------

def test_chat_page_redirects_to_login_without_a_session(make_client):
    r = make_client().get("/chat")
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_prompt_without_a_session_is_refused_and_nothing_is_stored(make_client):
    assert _say(make_client(), "hello").status_code == 401
    assert make_client().get("/chat/history").status_code == 303
    assert calls == [] and _stored() == 0


# --- store, answer, store, return ------------------------------------------------

def test_model_answer_is_stored_and_conversation_returned(volunteer):
    r = _say(volunteer, "What should I bring to a pantry?")
    assert r.status_code == 200
    msgs = r.json()["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    assert msgs[1] == {"role": "assistant", "content": "echo: What should I bring to a pantry?",
                       "source": "model", "model": "fake-model", "latency_ms": 7}
    assert _stored(VOLUNTEER[0]) == 2


def test_model_gets_the_saved_history_as_context(volunteer):
    _say(volunteer, "first question about pantries")
    _say(volunteer, "and a follow-up")
    context = calls[-1][0]
    assert [m["content"] for m in context] == [
        "first question about pantries", "echo: first question about pantries", "and a follow-up"]


def test_only_recent_turns_go_to_the_model(volunteer):
    for i in range(10):
        _say(volunteer, f"question number {i} about food")
    assert len(calls[-1][0]) == 12 and calls[-1][0][-1]["content"] == "question number 9 about food"


def test_common_questions_come_from_the_help_guide_and_are_stored(volunteer):
    msgs = _say(volunteer, "How do I change my password?").json()["messages"]
    assert msgs[-1]["source"] == "guide" and "Update password" in msgs[-1]["content"]
    assert calls == [] and _stored(VOLUNTEER[0]) == 2


# --- history: returning user, ownership, clear, delete ----------------------------

def test_returning_user_sees_history_on_the_chat_page(volunteer, make_client):
    _say(volunteer, "remember this message")
    later = make_client()
    login(later, *VOLUNTEER)                     # signs in again in a new browser session
    page = later.get("/chat").text
    assert 'id="chat-page"' in page and "remember this message" in page
    assert later.get("/chat/history").json()["messages"][0]["content"] == "remember this message"


def test_users_never_see_each_others_conversation(volunteer, admin):
    _say(volunteer, "volunteer secret about a client")
    assert admin.get("/chat/history").json()["messages"] == []
    assert "volunteer secret" not in admin.get("/chat").text
    _say(admin, "admin question about food")
    assert all("volunteer secret" not in m["content"] for m in calls[-1][0])   # not in the admin's context


def test_clear_deletes_only_my_conversation(volunteer, admin):
    _say(volunteer, "volunteer message")
    _say(admin, "admin message")
    r = volunteer.post("/chat/clear", headers={"accept": "application/json"})
    assert r.json() == {"messages": []}
    assert _stored(VOLUNTEER[0]) == 0 and _stored("admin") == 2


def test_deleting_a_user_deletes_their_conversation(admin, volunteer):
    _say(volunteer, "something")
    with dbmod.SessionLocal() as s:
        uid = s.scalar(select(User.id).where(User.username == VOLUNTEER[0]))
    admin.post(f"/admin/users/{uid}/delete")
    assert _stored() == 0


# --- safety ------------------------------------------------------------------------

def test_validation_stores_nothing(volunteer):
    assert _say(volunteer, "   ").status_code == 400
    assert _say(volunteer, "x" * 1001).status_code == 400
    assert volunteer.post("/chat", json={"messages": [{"role": "system", "content": "x"}]}).status_code == 422
    assert calls == [] and _stored() == 0


def test_model_failure_returns_502_without_leaking_details(volunteer):
    app.dependency_overrides[get_chat_backend] = lambda: broken_chat
    r = _say(volunteer, "tell me about food")
    assert r.status_code == 502
    assert "172.31" not in r.text and "sk-secret" not in r.text and "not reachable" in r.json()["error"]


def test_guide_is_role_aware(volunteer, admin):
    _say(volunteer, "tell me something about food")
    _say(admin, "tell me something about food")
    vol_prompt, admin_prompt = calls[0][1], calls[1][1]
    assert "Test Volunteer, a volunteer" in vol_prompt and "ADMINISTRATOR TASKS" not in vol_prompt
    assert "ADMINISTRATOR TASKS" in admin_prompt


def test_admin_tasks_answer_by_role(volunteer, admin):
    assert "Only the administrator" in _say(volunteer, "How do I add a volunteer?").json()["messages"][-1]["content"]
    a = _say(admin, "How do I add a volunteer?").json()["messages"][-1]["content"]
    assert "Create account" in a and "No email is sent" in a


def test_forgot_password_differs_for_admin(volunteer, admin):
    assert "Ask the desk administrator" in _say(volunteer, "I forgot my password").json()["messages"][-1]["content"]
    assert "no web reset" in _say(admin, "I forgot my password").json()["messages"][-1]["content"]


def test_tidy_reply_removes_loops_and_dangling_items():
    raw = "Bring:\n1. A bag.\n2. ID.\n3. A bag.\n4. Water.\n5. Snack.\n6. Cart.\n7. List.\n8. Mug.\n14."
    out = tidy_reply(raw)
    assert out.count("A bag") == 1 and "14." not in out
    assert [line.split(".")[0] for line in out.splitlines()[1:]] == ["1", "2", "3", "4", "5"]


def test_assistant_in_nav_and_widget_on_other_pages(volunteer, admin):
    page = volunteer.get("/dashboard").text
    assert 'href="/chat"' in page and 'id="chat-panel"' in page and "How do I write a referral?" in page
    assert "How do I add a volunteer?" not in page
    assert "How do I add a volunteer?" in admin.get("/dashboard").text
    assert 'id="chat-panel"' not in volunteer.get("/chat").text    # the page itself replaces the panel


# --- usernames are normalized ---------------------------------------------------------

def test_usernames_are_lowercased_at_creation_and_sign_in(admin, make_client):
    r = admin.post("/admin/users", data={"full_name": "Ana Diaz", "username": "  Ana.Diaz ", "password": "ana-pass-1", "confirm": "ana-pass-1"})
    assert r.status_code == 303
    with dbmod.SessionLocal() as s:
        assert s.scalar(select(User.username).where(User.full_name == "Ana Diaz")) == "ana.diaz"
    assert login(make_client(), "ANA.DIAZ", "ana-pass-1").status_code == 303
    dup = admin.post("/admin/users", data={"full_name": "Other", "username": "ana.DIAZ", "password": "x-pass-123", "confirm": "x-pass-123"})
    assert dup.status_code == 400                                  # same account name, different case
