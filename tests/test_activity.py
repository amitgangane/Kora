"""Tests for the activity log. The LLM is not called."""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend import activity, approvals
from backend.agent import _run_tool
from backend.main import app

client = TestClient(app)
HEADERS = {"X-API-Key": "test-secret-key"}


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("API_KEY", HEADERS["X-API-Key"])
    monkeypatch.setenv("ALLOWED_APPS", "calc")
    monkeypatch.setenv("FILES_ROOT", str(tmp_path))
    return tmp_path


def _log() -> list[tuple]:
    """Entries, oldest first."""
    return [
        (e["source"], e["action"], e["argument"], e["outcome"])
        for e in reversed(activity.recent(100))
    ]


def _action(action, argument):
    body = {"message": "my private words", "action": action, "argument": argument}
    return client.post("/chat", json=body, headers=HEADERS)


@pytest.mark.parametrize("approve, outcome", [(True, "done"), (False, "refused")])
@patch("backend.tools.apps.subprocess.Popen")
@patch("backend.tools.apps.shutil.which", return_value="calc.exe")
def test_request_and_decision_are_logged(mock_which, mock_popen, approve, outcome):
    pending = []
    _run_tool("open_app", '{"app_name": "calc"}', pending, {})
    client.post(f"/approvals/{pending[0].id}", json={"approve": approve}, headers=HEADERS)
    assert _log() == [
        ("assistant", "open_app", "calc", "asked"), ("assistant", "open_app", "calc", outcome),
    ]


@patch("backend.tools.apps.shutil.which", return_value="calc.exe")
@patch("backend.tools.apps.subprocess.Popen", side_effect=OSError("broken"))
def test_failed_launch_is_logged(mock_popen, mock_which):
    item = approvals.add("open_app", "calc")
    client.post(f"/approvals/{item.id}", json={"approve": True}, headers=HEADERS)
    assert _log() == [("assistant", "open_app", "calc", "failed")]
    assert activity.recent(1)[0]["detail"] == "broken"


def test_llm_tools_are_logged():
    _run_tool("list_files", '{"path": "."}', [], {})
    _run_tool("list_files", '{"path": "../.."}', [], {})
    _run_tool("open_app", '{"app_name": "powershell"}', [], {})
    _run_tool("get_date_time", "{}", [], {})
    _run_tool("format_disk", "not json", [], {})
    assert _log() == [
        ("assistant", "list_files", ".", "done"),
        ("assistant", "list_files", "../..", "failed"),
        ("assistant", "open_app", "powershell", "failed"),
        ("assistant", "get_date_time", "", "done"),
        ("assistant", "format_disk", "", "failed"),
    ]


def test_direct_actions_are_logged_without_private_text(env, log_dir):
    (env / "notes.txt").write_text("file secret")
    _action("read_file", "notes.txt")
    _action("read_file", ".env")
    _action("shell", "cat missing.txt")
    _action("hack", "x")
    assert _log() == [
        ("api", "read_file", "notes.txt", "done"),
        ("api", "read_file", ".env", "failed"),
        ("api", "shell", "cat missing.txt", "failed"),
        ("api", "hack", "x", "failed"),
    ]
    text = (log_dir / "activity.jsonl").read_text()
    assert "file secret" not in text
    assert "private words" not in text


def test_an_entry_cannot_fake_another_line(log_dir):
    activity.record("api", "read_file", 'x\n{"action": "fake"}', "failed")
    assert len((log_dir / "activity.jsonl").read_text().splitlines()) == 1


def test_unwritable_log_does_not_stop_actions(env, monkeypatch):
    blocker = env / "file"
    blocker.write_text("")
    monkeypatch.setenv("LOG_DIR", str(blocker / "logs"))
    assert _action("shell", "echo hi").status_code == 200


def test_old_entries_are_limited(log_dir, monkeypatch):
    monkeypatch.setattr(activity, "MAX_BYTES", 500)
    for i in range(30):
        activity.record("api", "shell", f"echo {i}", "done")
    assert sum(1 for _ in log_dir.iterdir()) == 2
    assert all(f.stat().st_size < 800 for f in log_dir.iterdir())
    entries = activity.recent(3)
    assert [e["argument"] for e in entries] == ["echo 29", "echo 28", "echo 27"]


def test_activity_endpoint(log_dir):
    activity.record("api", "shell", "pwd", "done")
    with (log_dir / "activity.jsonl").open("a") as file:
        file.write('{"broken\n')
    activity.record("api", "shell", "ls", "done")
    response = client.get("/activity?limit=5", headers=HEADERS)
    assert [e["argument"] for e in response.json()] == ["ls", "pwd"]
    assert client.get("/activity").status_code == 401
    assert client.get("/activity?limit=0", headers=HEADERS).status_code == 422


@pytest.mark.parametrize("arguments", [
    '{"title": "T", "text": "note secret"}',
    '{"title": "", "text": "note secret"}',
    '{"title": "T", "text": "note secret"',
])
def test_note_text_is_never_logged(log_dir, arguments):
    pending = []
    _run_tool("create_note", arguments, pending, {})
    for item in pending:
        client.post(f"/approvals/{item.id}", json={"approve": True}, headers=HEADERS)
    text = (log_dir / "activity.jsonl").read_text()
    assert "create_note" in text
    assert "note secret" not in text
