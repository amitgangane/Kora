"""Tests for the tool registry: one definition is all a tool needs."""

import json
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from backend import activity, agent
from backend.main import app
from backend.tools import registry
from backend.tools.registry import Ask, Outcome, Prepared, Risk, Tool

client = TestClient(app)
HEADERS = {"X-API-Key": "test-secret-key"}
BACKEND = Path(registry.__file__).parent.parent


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("API_KEY", HEADERS["X-API-Key"])
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.delenv("LLM_TIMEOUT", raising=False)
    # Tools registered by a test disappear afterwards.
    monkeypatch.setattr(registry, "_tools", dict(registry._tools))


def _lamp(run, **changes) -> Tool:
    """A made-up tool, defined the way a real one would be."""

    def prepare(args: dict) -> Prepared:
        if args.get("room") not in {"kitchen", "hall"}:
            raise ValueError("no such room")
        return Prepared(args=args, argument=args["room"], content=args["message"])

    return Tool(**{
        "name": "paint_lamp",
        "description": "Change a lamp.",
        "parameters": {"room": "Which room", "message": "Private text", "level": "0 to 9"},
        "main": "room",
        "risk": Risk.ASK,
        "for_model": True,
        "run": run,
        "label": lambda room: f"Change the {room} lamp",
        "status": "Finding the lamp…",
        "ask": Ask(
            prepare=prepare,
            question=lambda rooms: f"Change {', '.join(rooms)}?",
            yes_label=lambda room: f"Yes, change {room}",
            waiting="The lamp is unchanged.",
            never_claim="a lamp was changed",
            done=lambda room, _result: Outcome(
                reply=f"Changed {room}.", display="All bright!", for_model="The lamp changed."
            ),
            refused=lambda _room: Outcome(reply="Left alone.", for_model="The lamp is the same."),
        ),
        **changes,
    })


def _say(args: dict | str, name="paint_lamp") -> tuple[dict, MagicMock]:
    """Send a message. The mocked model calls one tool, then answers "ok"."""
    arguments = args if isinstance(args, str) else json.dumps(args)
    call = SimpleNamespace(id="1", function=SimpleNamespace(name=name, arguments=arguments))
    create = AsyncMock(side_effect=[
        SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(content=text, tool_calls=calls)
        )])
        for text, calls in (("", [call]), ("ok", None))
    ])
    with patch("backend.llm.openai_compatible.get_client") as get_client:
        get_client.return_value.chat.completions.create = create
        get_client.return_value.close = AsyncMock()
        body = client.post("/chat", json={"message": "hi"}, headers=HEADERS).json()
    return body, create


LAMP_ARGS = {"room": "hall", "message": "private words", "level": "7"}


@pytest.mark.parametrize("approve, reply, display, outcome", [
    (True, "Changed hall.", "All bright!", "done"),
    (False, "Left alone.", "Left alone.", "refused"),
])
def test_new_tool_needs_only_one_definition(log_dir, approve, reply, display, outcome):
    run = MagicMock(return_value={"ok": True})
    registry.register(_lamp(run))

    body, create = _say(LAMP_ARGS)
    request = create.call_args_list[0].kwargs
    assert "paint_lamp" in [t["function"]["name"] for t in request["tools"]]
    assert "a lamp was changed" in request["messages"][0]["content"]
    assert body["reply"] == "Change hall?"
    [approval] = body["approvals"]
    assert approval["yes_label"] == "Yes, change hall"
    assert approval["content"] == "private words"
    run.assert_not_called()  # nothing happens before the click

    url = f"/approvals/{approval['id']}"
    decided = client.post(url, json={"approve": approve}, headers=HEADERS).json()
    assert (decided["reply"], decided["display_reply"]) == (reply, display)
    if approve:
        run.assert_called_once_with(LAMP_ARGS)  # every argument, not only the main one
    else:
        run.assert_not_called()

    newest, asked = client.get("/activity", headers=HEADERS).json()
    assert (asked["outcome"], newest["outcome"]) == ("asked", outcome)
    assert newest["label"] == "Change the hall lamp"
    log = (log_dir / "activity.jsonl").read_text(encoding="utf-8")
    assert "private words" not in log
    assert "label" not in log


def test_refused_request_never_reaches_the_user():
    run = MagicMock()
    registry.register(_lamp(run))
    body, _ = _say({"room": "moon", "message": "x"})
    assert body["approvals"] == []
    assert activity.recent(1)[0]["detail"] == "no such room"
    run.assert_not_called()


def test_new_safe_tool_runs_at_once():
    registry.register(_lamp(lambda args: args["level"], risk=Risk.SAFE, ask=None))
    body, create = _say(LAMP_ARGS)
    assert body["approvals"] == []
    assert create.call_args.kwargs["messages"][-1]["content"] == "7"


@pytest.mark.parametrize("name", ["read_file", "shell"])
def test_direct_only_tools_are_kept_from_the_model(name):
    assert name not in [t["function"]["name"] for t in agent.tool_definitions()]
    _, create = _say({"path": "a.txt", "command": "pwd"}, name)
    assert create.call_args.kwargs["messages"][-1]["content"] == f"Error: unknown tool: {name}"


def test_model_only_tools_are_not_direct_actions():
    body = {"message": "x", "action": "create_note", "argument": "title"}
    response = client.post("/chat", json=body, headers=HEADERS)
    assert response.status_code == 400
    assert "unknown action" in response.json()["detail"]


@pytest.mark.parametrize("changes", [
    {"ask": None},  # would have no approval step
    {"risk": Risk.SAFE},  # would skip its approval step
    {"risk": "ask"},
    {"direct": True, "main": ""},
    {"name": "open_app"},  # already taken
])
def test_unsafe_definitions_are_refused(changes):
    with pytest.raises(ValueError):
        registry.register(_lamp(MagicMock(), **changes))


def test_risk_has_no_default():
    with pytest.raises(TypeError, match="risk"):
        Tool(name="x", description="x", run=str, label=str)


def test_risk_of_every_tool():
    """Changing a risk level should be a deliberate decision."""
    assert {t.name for t in registry._tools.values() if t.risk is Risk.ASK} == {
        "open_app", "create_note",
    }


def test_activity_label_for_an_unknown_tool():
    assert registry.label("gone", "x") == "gone x"


@pytest.mark.parametrize("file", ["agent.py", "routes.py", "static/app.js"])
def test_shared_code_names_no_tool(file):
    text = (BACKEND / file).read_text(encoding="utf-8")
    assert [n for n in registry._tools if re.search(rf"\b{n}\b", text)] == []
