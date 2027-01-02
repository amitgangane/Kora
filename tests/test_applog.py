"""Tests for the running log, kora.log. The LLM is not called."""

import asyncio
import logging
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend import activity, applog
from backend.agent import AgentReply, Event, LLMUnavailableError
from backend.main import app

HEADERS = {"X-API-Key": "test-secret-key"}


async def _items(*items):
    for item in items:
        yield item


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("API_KEY", HEADERS["X-API-Key"])
    monkeypatch.setenv("MODEL", "test-model")


@pytest.fixture
def client():
    with TestClient(app) as running:  # "with" runs startup and shutdown
        yield running


def _text(log_dir) -> str:
    return (log_dir / "kora.log").read_text(encoding="utf-8")


def _say(client, path="/chat"):
    return client.post(path, json={"message": "my private words"}, headers=HEADERS)


def test_start_and_stop_are_logged(log_dir):
    with TestClient(app):
        assert "Kora started" in _text(log_dir)
        assert "model=test-model" in _text(log_dir)
    assert "Kora stopped" in _text(log_dir)
    assert not logging.getLogger("kora").handlers


@patch("backend.routes.agent_chat", return_value=AgentReply("my private reply", [], None))
def test_reply_time_is_logged_without_the_text(mock_chat, client, log_dir):
    assert _say(client).status_code == 200
    assert "INFO reply finished after" in _text(log_dir)
    assert "private" not in _text(log_dir)


@patch("backend.routes.stream_chat")
def test_streamed_reply_is_logged_without_the_text(mock_stream, client, log_dir):
    mock_stream.return_value = _items(
        Event("text", "my private reply"), AgentReply("my private reply", [], None)
    )
    assert _say(client, "/chat/stream").status_code == 200
    assert _text(log_dir).count("reply finished after") == 1
    assert "private" not in _text(log_dir)


@pytest.mark.parametrize("path, target", [
    ("/chat", "backend.routes.agent_chat"), ("/chat/stream", "backend.routes.stream_chat"),
])
def test_model_failure_is_logged(path, target, client, log_dir):
    with patch(target, side_effect=LLMUnavailableError("ollama is off")):
        _say(client, path)
    assert "ERROR reply failed after" in _text(log_dir)
    assert "ollama is off" in _text(log_dir)
    assert "private" not in _text(log_dir)


@patch("backend.routes.stream_chat")
def test_stopped_reply_is_logged(mock_stream, log_dir):
    from backend.models import MessageRequest
    from backend.routes import chat_stream

    mock_stream.return_value = _items(Event("text", "a"), Event("text", "b"))

    async def run():
        lines = chat_stream(MessageRequest(message="hi"), "key")._lines
        await anext(lines)
        await lines.aclose()

    handler = applog.start()
    try:
        asyncio.run(run())
    finally:
        applog.stop(handler)
    assert "reply stopped after" in _text(log_dir)


def test_wrong_key_is_logged_without_the_key(client, log_dir):
    client.post("/chat", json={"message": "hi"}, headers={"X-API-Key": "guessed-key"})
    assert "WARNING request refused: invalid API key" in _text(log_dir)
    assert "guessed-key" not in _text(log_dir)
    assert HEADERS["X-API-Key"] not in _text(log_dir)


def test_actions_appear_on_one_line(client, log_dir):
    activity.record("api", "shell", "ls\nfake line", "failed", "not\nallowed")
    line = _text(log_dir).splitlines()[-1]
    assert "shell" in line and "fake line" in line and "allowed" in line


def test_server_crash_is_logged(client, log_dir):
    try:
        raise KeyError("oops")
    except KeyError:
        logging.getLogger("uvicorn.error").exception("Exception in ASGI application")
    assert "Traceback" in _text(log_dir)


def test_kora_runs_without_a_log_file(monkeypatch, tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    monkeypatch.setenv("LOG_DIR", str(blocker))
    with TestClient(app) as running:
        assert running.get("/health").status_code == 200
