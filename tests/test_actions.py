"""Tests for actions requested by the LLM, and the approval step. LLM is mocked."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from openai import BadRequestError

from backend import agent, approvals, memory, routes
from backend.agent import MAX_ROUNDS, stream_chat
from backend.main import app
from backend.memory import Turn
from backend.models import MessageRequest

client = TestClient(app)
HEADERS = {"X-API-Key": "test-secret-key"}


def chat(*args):
    return asyncio.run(agent.chat(*args))


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    for key in ("LLM_TIMEOUT", "LLM_API_KEY", "LLM_API_MODEL", "LLM_API_BASE_URL"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("API_KEY", HEADERS["X-API-Key"])
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("ALLOWED_APPS", "calc,notepad")
    monkeypatch.setenv("FILES_ROOT", str(tmp_path))
    approvals._pending.clear()
    memory._conversations.clear()
    return tmp_path


def _answer(content="", *calls):
    """A model response, with optional (tool name, arguments) calls."""
    tool_calls = [
        SimpleNamespace(
            id=f"call_{i}",
            function=SimpleNamespace(
                name=name, arguments=args if isinstance(args, str) else json.dumps(args)
            ),
        )
        for i, (name, args) in enumerate(calls)
    ]
    message = SimpleNamespace(content=content, tool_calls=tool_calls or None)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


@pytest.fixture
def model():
    """The mocked completions call. Set side_effect to the model's answers."""
    create = AsyncMock()
    with patch("backend.llm.openai_compatible.get_client") as get_client, \
         patch("backend.tools.apps.subprocess.Popen") as popen, \
         patch("backend.tools.apps.shutil.which", return_value="app.exe"):
        get_client.return_value.chat.completions.create = create
        get_client.return_value.close = create.client_closed = AsyncMock()
        create.popen = popen
        yield create


def _tool_results(create) -> list[str]:
    messages = create.call_args.kwargs["messages"]
    return [m["content"] for m in messages if m["role"] == "tool"]


# --- agent ---

def test_open_app_only_asks(model):
    model.side_effect = [_answer("", ("open_app", {"app_name": "calc"}))]
    answer = chat("open calculator")
    assert answer.reply == "Open calc?"
    assert [(a.action, a.argument) for a in answer.approvals] == [("open_app", "calc")]
    model.popen.assert_not_called()
    assert model.call_count == 1


def test_two_apps_get_separate_approvals(model):
    model.side_effect = [_answer(
        "", ("open_app", {"app_name": "calc"}), ("open_app", {"app_name": "notepad"})
    )]
    answer = chat("open both")
    assert answer.reply == "Open calc and notepad?"
    assert len({a.id for a in answer.approvals}) == 2


def test_forbidden_app_is_reported_to_model(model):
    model.side_effect = [
        _answer("", ("open_app", {"app_name": "powershell"})), _answer("I can't open that."),
    ]
    answer = chat("open powershell")
    assert answer.reply == "I can't open that."
    assert answer.approvals == []
    assert "not allowed" in _tool_results(model)[0]


def test_list_files_result_goes_back_to_model(model, env):
    (env / "budget.csv").write_text("")
    model.side_effect = [_answer("", ("list_files", {"path": "."})), _answer("Yes, you do.")]
    assert chat("do I have a budget file?").reply == "Yes, you do."
    assert _tool_results(model) == ["budget.csv\n"]


def test_long_listing_is_cut(model, env):
    for i in range(300):
        (env / f"a_long_file_name_{i}.txt").write_text("")
    model.side_effect = [_answer("", ("list_files", {"path": "."})), _answer("ok")]
    chat("list")
    assert _tool_results(model)[0].endswith("(list cut short)")
    assert len(_tool_results(model)[0]) < 2100


def test_mixed_request_keeps_both_parts(model):
    model.side_effect = [
        _answer("", ("get_date_time", {}), ("open_app", {"app_name": "calc"})),
        _answer("It is 10:00."),
    ]
    answer = chat("time, and open calc")
    assert answer.reply == "It is 10:00.\n\nOpen calc?"
    assert len(answer.approvals) == 1


@pytest.mark.parametrize("name, args", [
    ("read_file", {"path": "notes.txt"}),
    ("shell", {"command": "ls"}),
    ("list_files", {"path": "../.."}),
    ("list_files", "not json"),
    ("list_files", "[]"),
])
def test_bad_tool_calls_become_errors_for_model(model, name, args):
    model.side_effect = [_answer("", (name, args)), _answer("Sorry.")]
    assert chat("x").reply == "Sorry."
    assert _tool_results(model)[0].startswith("Error:")


def test_model_cannot_loop_forever(model):
    model.side_effect = lambda **kwargs: _answer("done", ("get_date_time", {}))
    assert chat("x").reply == "done"
    assert model.call_count == MAX_ROUNDS
    assert "tools" not in model.call_args.kwargs


def test_model_without_tool_support_still_chats(model):
    request = httpx.Request("POST", "http://test")
    error = BadRequestError(
        "gemma3:4b does not support tools",
        response=httpx.Response(400, request=request), body=None,
    )
    model.side_effect = [error, _answer("Hi!")]
    assert chat("hello").reply == "Hi!"
    assert "tools" not in model.call_args.kwargs
    assert "You can only chat" in model.call_args.kwargs["messages"][0]["content"]


def test_cloud_gets_no_tools(model, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "api")
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setenv("LLM_API_MODEL", "m")
    model.side_effect = [_answer("Hi!")]
    chat("hello")
    assert "tools" not in model.call_args.kwargs


# --- approval endpoint ---

def _ask(model) -> str:
    model.side_effect = [_answer("", ("open_app", {"app_name": "calc"}))]
    body = client.post("/chat", json={"message": "open calc"}, headers=HEADERS).json()
    [approval] = body["approvals"]
    assert (approval["action"], approval["argument"]) == ("open_app", "calc")
    return f"/approvals/{approval['id']}"


def test_approve_opens_app_once(model):
    url = _ask(model)
    response = client.post(url, json={"approve": True}, headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["result"]["status"] == "launch_requested"
    assert client.post(url, json={"approve": True}, headers=HEADERS).status_code == 404
    model.popen.assert_called_once()


def test_refuse_does_not_open_app(model):
    url = _ask(model)
    response = client.post(url, json={"approve": False}, headers=HEADERS)
    assert "won't open calc" in response.json()["reply"]
    assert client.post(url, json={"approve": True}, headers=HEADERS).status_code == 404
    model.popen.assert_not_called()


def test_approval_needs_api_key(model):
    url = _ask(model)
    assert client.post(url, json={"approve": True}).status_code == 401
    model.popen.assert_not_called()


def test_expired_approval_is_refused(model):
    url = _ask(model)
    later = approvals.time.monotonic() + approvals.TTL_SECONDS + 1
    with patch("backend.approvals.time.monotonic", return_value=later):
        assert client.post(url, json={"approve": True}, headers=HEADERS).status_code == 404
    model.popen.assert_not_called()


def test_app_is_checked_again_on_approval(model, monkeypatch):
    url = _ask(model)
    monkeypatch.setenv("ALLOWED_APPS", "notepad")
    assert client.post(url, json={"approve": True}, headers=HEADERS).status_code == 400
    model.popen.assert_not_called()


def test_pending_approvals_are_limited():
    for _ in range(approvals.MAX_PENDING + 5):
        approvals.add("open_app", "calc")
    assert len(approvals._pending) == approvals.MAX_PENDING


# --- conversation memory ---

def _say(message, conversation_id=None) -> dict:
    body = {"message": message, "conversation_id": conversation_id}
    return client.post("/chat", json=body, headers=HEADERS).json()


def _seen(model) -> list[tuple[str, str]]:
    """What the model was sent last, without the system prompt."""
    return [(m["role"], m["content"]) for m in model.call_args.kwargs["messages"][1:]]


def _turn(user, answer, provider="ollama") -> Turn:
    return Turn(provider, [
        {"role": "user", "content": user}, {"role": "assistant", "content": answer},
    ])


def test_second_message_includes_the_first(model):
    model.side_effect = [_answer("Hi Sam!"), _answer("Sam.")]
    first = _say("I'm Sam")
    second = _say("What's my name?", first["conversation_id"])
    assert second["conversation_id"] == first["conversation_id"]
    assert _seen(model) == [
        ("user", "I'm Sam"), ("assistant", "Hi Sam!"), ("user", "What's my name?"),
    ]


@pytest.mark.parametrize("conversation_id", [None, "unknown"])
def test_conversations_are_separate(model, conversation_id):
    model.side_effect = [_answer("Hi Sam!"), _answer("I don't know.")]
    first = _say("I'm Sam")
    second = _say("What's my name?", conversation_id)
    assert second["conversation_id"] not in (first["conversation_id"], conversation_id)
    assert _seen(model) == [("user", "What's my name?")]


@pytest.mark.parametrize("approve, expected", [
    (None, "Waiting for the user's approval. The app is not open yet."),
    (True, "The user approved. calc was opened."),
    (False, "The user said no. calc was not opened."),
])
def test_model_learns_the_decision(model, approve, expected):
    model.side_effect = [_answer("", ("open_app", {"app_name": "calc"})), _answer("ok")]
    first = _say("open calc")
    if approve is not None:
        url = f"/approvals/{first['approvals'][0]['id']}"
        client.post(url, json={"approve": approve}, headers=HEADERS)
    _say("did it open?", first["conversation_id"])
    assert ("tool", expected) in _seen(model)


def test_model_learns_that_opening_failed(model):
    model.side_effect = [_answer("", ("open_app", {"app_name": "calc"})), _answer("ok")]
    first = _say("open calc")
    model.popen.side_effect = OSError("broken")
    url = f"/approvals/{first['approvals'][0]['id']}"
    assert client.post(url, json={"approve": True}, headers=HEADERS).status_code == 400
    _say("did it open?", first["conversation_id"])
    assert ("tool", "The user approved, but it failed: broken") in _seen(model)


def test_failed_reply_is_not_remembered(model):
    error = httpx.Request("POST", "http://test")
    model.side_effect = [
        _answer("Hi!"),
        BadRequestError("bad", response=httpx.Response(400, request=error), body=None),
        _answer("ok"),
    ]
    conversation = _say("one")["conversation_id"]
    _say("two", conversation)
    _say("three", conversation)
    assert _seen(model) == [("user", "one"), ("assistant", "Hi!"), ("user", "three")]


def test_cloud_never_sees_local_turns(model, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "api")
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setenv("LLM_API_MODEL", "m")
    model.side_effect = [_answer("ok")]
    chat("now", [_turn("private", "secret-file.txt"), _turn("cloud q", "cloud a", "api")])
    assert _seen(model) == [("user", "cloud q"), ("assistant", "cloud a"), ("user", "now")]


def test_model_without_tools_gets_plain_history(model):
    error = BadRequestError(
        "x does not support tools",
        response=httpx.Response(400, request=httpx.Request("POST", "http://test")), body=None,
    )
    listing = Turn("ollama", [
        {"role": "user", "content": "files?"},
        {"role": "assistant", "content": "", "tool_calls": []},
        {"role": "tool", "tool_call_id": "1", "content": "a.txt"},
        {"role": "assistant", "content": "You have a.txt."},
    ])
    model.side_effect = [error, _answer("ok")]
    chat("thanks", [listing])
    assert _seen(model) == [
        ("user", "files?"), ("assistant", "You have a.txt."), ("user", "thanks"),
    ]


def test_old_turns_are_dropped():
    conversation, _ = memory.history(None)
    for i in range(memory.MAX_TURNS + 3):
        memory.remember(conversation, _turn(f"q{i}", "a"))
    turns = memory.history(conversation)[1]
    assert len(turns) == memory.MAX_TURNS
    assert turns[-1].messages[0]["content"] == f"q{memory.MAX_TURNS + 2}"


def test_long_turns_are_limited_by_size():
    conversation, _ = memory.history(None)
    for i in range(3):
        memory.remember(conversation, _turn(f"q{i}", "a" * (memory.MAX_CHARS // 2)))
    assert [t.messages[0]["content"] for t in memory.history(conversation)[1]] == ["q2"]


def test_number_of_conversations_is_limited():
    first, _ = memory.history(None)
    for _ in range(memory.MAX_CONVERSATIONS):
        memory.history(None)
    assert len(memory._conversations) == memory.MAX_CONVERSATIONS
    assert memory.history(first)[0] != first


# --- streaming ---

class _Stream:
    """A streamed model response. Items are chunks, or an error to raise."""

    def __init__(self, *items):
        self.items = items
        self.closed = False
        self.response = httpx.Response(200, request=httpx.Request("POST", "http://test"))

    async def __aiter__(self):
        for item in self.items:
            await asyncio.sleep(0)  # a real connection also lets other work run
            if isinstance(item, Exception):
                raise item
            yield item

    async def close(self):
        self.closed = True


def _chunk(content="", *calls):
    """calls are (id, name, arguments) parts."""
    parts = [
        SimpleNamespace(id=i, index=0, function=SimpleNamespace(name=n, arguments=a))
        for i, n, a in calls
    ]
    delta = SimpleNamespace(content=content, tool_calls=parts or None)
    return SimpleNamespace(choices=[SimpleNamespace(delta=delta)])


def _stream(message, conversation_id=None) -> list[dict]:
    body = {"message": message, "conversation_id": conversation_id}
    response = client.post("/chat/stream", json=body, headers=HEADERS)
    assert response.status_code == 200
    return [json.loads(line) for line in response.text.splitlines() if line]


def test_stream_sends_text_in_pieces(model):
    model.side_effect = [_Stream(_chunk(), _chunk("Hel"), _chunk("lo"))]
    *events, done = _stream("hi")
    assert events == [{"type": "text", "text": "Hel"}, {"type": "text", "text": "lo"}]
    assert (done["type"], done["reply"], done["approvals"]) == ("done", "Hello", [])


def test_stream_and_chat_share_memory(model):
    model.side_effect = [_Stream(_chunk("Hi Sam!")), _answer("Sam.")]
    done = _stream("I'm Sam")[-1]
    _say("my name?", done["conversation_id"])
    assert _seen(model)[:2] == [("user", "I'm Sam"), ("assistant", "Hi Sam!")]


def test_stream_runs_tool_then_answers(model, env):
    (env / "a.txt").write_text("")
    model.side_effect = [
        _Stream(_chunk("Let me look."), _chunk("", ("1", "list_files", '{"path"')),
                _chunk("", (None, None, ': "."}'))),
        _Stream(_chunk("You have a.txt.")),
    ]
    events = _stream("files?")
    assert [e["type"] for e in events] == ["text", "reset", "status", "text", "done"]
    assert events[-1]["reply"] == "You have a.txt."
    assert _tool_results(model) == ["a.txt\n"]


def test_stream_asks_for_each_app(model):
    # Both calls use index 0, as some servers do. The ids tell them apart.
    model.side_effect = [_Stream(_chunk(
        "", ("1", "open_app", '{"app_name": "calc"}'), ("2", "open_app", '{"app_name": "notepad"}')
    ))]
    [done] = _stream("open both")
    assert [a["argument"] for a in done["approvals"]] == ["calc", "notepad"]
    model.popen.assert_not_called()


@pytest.mark.parametrize("error, status", [
    (httpx.ReadTimeout("slow"), 504), (httpx.ReadError("gone"), 503),
])
def test_stream_failure_is_reported_and_not_remembered(model, error, status):
    model.side_effect = [_Stream(_chunk("Hel"), error), _answer("ok")]
    last = _stream("hi")[-1]
    assert (last["type"], last["status"]) == ("error", status)
    assert all(not c.turns for c in memory._conversations.values())


def test_slow_stream_does_not_fall_back_to_cloud(model, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("LLM_API_KEY", "k")
    monkeypatch.setenv("LLM_API_MODEL", "m")
    model.side_effect = [_Stream(_chunk("Hel"), httpx.ReadTimeout("slow"))]
    assert _stream("hi")[-1]["status"] == 504
    assert model.call_count == 1


def test_stopping_closes_the_model_stream(model):
    stream = _Stream(_chunk("one"), _chunk("two"))
    model.side_effect = [stream]

    async def run():
        events = stream_chat("hi")
        assert (await anext(events)).text == "one"
        await events.aclose()

    asyncio.run(run())
    assert stream.closed


def test_disconnect_stops_the_model(model):
    """Uses the response directly, because TestClient cannot disconnect midway."""
    stream = _Stream(*[_chunk(f"{i} ") for i in range(10_000)])
    model.side_effect = [stream]
    sent = []

    async def run():
        disconnected = asyncio.Event()

        async def receive():
            await disconnected.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            sent.append(message)
            if len(sent) == 5:
                disconnected.set()

        response = routes.chat_stream(MessageRequest(message="hi"), "key")
        scope = {"type": "http", "asgi": {"spec_version": "2.3"}}
        await response(scope, receive, send)

    asyncio.run(run())
    assert stream.closed
    assert len(sent) < 1000
    assert all(not c.turns for c in memory._conversations.values())


def test_stream_needs_api_key(model):
    assert client.post("/chat/stream", json={"message": "hi"}).status_code == 401
    model.assert_not_called()


# --- notes and file search ---

NOTE = {"title": "Shopping", "text": "buy milk"}


def _ask_note(model, note=NOTE) -> tuple[dict, str]:
    model.side_effect = [_answer("", ("create_note", note)), _answer("ok")]
    body = _say("save a note")
    return body, f"/approvals/{body['approvals'][0]['id']}"


def test_note_is_shown_and_saved_only_after_yes(model, env):
    body, url = _ask_note(model)
    assert body["reply"] == "Save this note as Notes/Shopping.txt?"
    [approval] = body["approvals"]
    assert (approval["argument"], approval["content"]) == ("Notes/Shopping.txt", "buy milk")
    assert not (env / "Notes").exists()

    reply = client.post(url, json={"approve": True}, headers=HEADERS).json()["reply"]
    assert reply == "Saved as Notes/Shopping.txt."
    assert (env / "Notes" / "Shopping.txt").read_text() == "buy milk\n"
    _say("did you save it?", body["conversation_id"])
    assert ("tool", "The user approved. The note was saved as Notes/Shopping.txt.") in _seen(model)


def test_refused_note_is_not_saved(model, env):
    body, url = _ask_note(model)
    reply = client.post(url, json={"approve": False}, headers=HEADERS).json()["reply"]
    assert reply == "OK, I didn't save the note."
    assert not (env / "Notes").exists()


def test_note_created_meanwhile_is_not_overwritten(model, env):
    _, url = _ask_note(model)
    (env / "Notes").mkdir()
    (env / "Notes" / "Shopping.txt").write_text("mine")
    reply = client.post(url, json={"approve": True}, headers=HEADERS).json()["reply"]
    assert reply == "Saved as Notes/Shopping (2).txt."
    assert (env / "Notes" / "Shopping.txt").read_text() == "mine"


def test_app_and_note_together(model):
    model.side_effect = [_answer("", ("open_app", {"app_name": "calc"}), ("create_note", NOTE))]
    answer = chat("both")
    assert answer.reply == "Open calc?\nSave this note as Notes/Shopping.txt?"


@pytest.mark.parametrize("name, expected", [
    ("budget", "Work/budget.csv"), ("nothing", "No files found."),
])
def test_find_files_result_goes_to_model(model, env, name, expected):
    (env / "Work").mkdir()
    (env / "Work" / "budget.csv").write_text("")
    model.side_effect = [_answer("", ("find_files", {"name": name})), _answer("ok")]
    chat("where is it?")
    assert _tool_results(model) == [expected]
