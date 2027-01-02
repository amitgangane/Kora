"""Tests for the model layer: errors, cancelling, and chats at the same time.

The cancelling tests use the real SDK and a small server on this computer,
because a mock cannot show whether the connection to the model was closed.
"""

import asyncio
import json
import re
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from openai import (
    APIConnectionError,
    APITimeoutError,
    BadRequestError,
    InternalServerError,
    NotFoundError,
)

from backend import agent, memory, routes
from backend.llm import (
    LLMError,
    LLMTimeoutError,
    LLMUnreachableError,
    Provider,
    ToolsNotSupportedError,
    open_model,
)
from backend.models import ChatRequest, MessageRequest

BACKEND = Path(agent.__file__).parent
REQUEST = httpx.Request("POST", "http://test")
WAIT = 5  # seconds before a test gives up


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    for key in ("LLM_TIMEOUT", "LLM_API_KEY", "LLM_API_MODEL", "MODEL"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("FILES_ROOT", str(tmp_path))
    memory._conversations.clear()


# --- a small model server ---

def _sse(**delta) -> bytes:
    chunk = {"id": "1", "object": "chat.completion.chunk", "created": 0, "model": "m",
             "choices": [{"index": 0, "delta": delta, "finish_reason": None}]}
    return f"data: {json.dumps(chunk)}\n\n".encode()


def _tool_call(name: str, arguments: str) -> bytes:
    return _sse(tool_calls=[{
        "index": 0, "id": "1", "type": "function",
        "function": {"name": name, "arguments": arguments},
    }])


DONE = b"data: [DONE]\n\n"
HANG = None  # send nothing more, and wait for Kora to hang up


class _Server:
    """Answers each request with the next script. None as the whole script sends no headers."""

    def __init__(self, *scripts):
        self.scripts = list(scripts)
        self.requests = 0
        self.asked = asyncio.Event()
        self.hung_up = asyncio.Event()

    async def handle(self, reader, writer):
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            await reader.readexactly(int(re.search(rb"content-length: (\d+)", head.lower())[1]))
            script = self.scripts[self.requests]
            self.requests += 1
            self.asked.set()
            if script is not HANG:
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                             b"Connection: close\r\n\r\n")
                for part in script:
                    if part is HANG:
                        break
                    writer.write(part)
                    await writer.drain()
                else:
                    return
            await reader.read()  # returns when the other side hangs up
            self.hung_up.set()
        except ConnectionError:
            self.hung_up.set()
        finally:
            writer.close()


@asynccontextmanager
async def _serving(monkeypatch, *scripts):
    fake = _Server(*scripts)
    server = await asyncio.start_server(fake.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    monkeypatch.setenv("OLLAMA_BASE_URL", f"http://127.0.0.1:{port}")
    try:
        yield fake
    finally:
        server.close()


class _Browser:
    """Opens /chat/stream and can disconnect at any moment."""

    def __init__(self):
        self.lines = []
        self.got_text = asyncio.Event()
        self.gone = asyncio.Event()

    async def _receive(self):
        await self.gone.wait()
        return {"type": "http.disconnect"}

    async def _send(self, message):
        for line in message.get("body", b"").splitlines():
            if line:
                self.lines.append(json.loads(line))
                self.got_text.set()

    async def open(self, message="hi", spec_version="2.3"):
        response = routes.chat_stream(MessageRequest(message=message), "key")
        scope = {"type": "http", "asgi": {"spec_version": spec_version}}
        await response(scope, self._receive, self._send)


def _nothing_remembered() -> bool:
    return all(not c.turns for c in memory._conversations.values())


# --- stopping ---

@pytest.mark.parametrize("spec_version", ["2.3", "2.4"])
@pytest.mark.parametrize("script", [HANG, [HANG]], ids=["no answer yet", "headers only"])
def test_stop_before_the_first_word(monkeypatch, script, spec_version):
    async def run():
        async with _serving(monkeypatch, script) as server:
            browser = _Browser()
            reply = asyncio.create_task(browser.open(spec_version=spec_version))
            await asyncio.wait_for(server.asked.wait(), WAIT)
            browser.gone.set()
            await asyncio.wait_for(reply, WAIT)
            await asyncio.wait_for(server.hung_up.wait(), WAIT)
            assert browser.lines == []

    asyncio.run(run())
    assert _nothing_remembered()


def test_stop_in_the_middle(monkeypatch):
    async def run():
        async with _serving(monkeypatch, [_sse(content="Once"), HANG]) as server:
            browser = _Browser()
            reply = asyncio.create_task(browser.open())
            await asyncio.wait_for(browser.got_text.wait(), WAIT)
            browser.gone.set()
            await asyncio.wait_for(reply, WAIT)
            await asyncio.wait_for(server.hung_up.wait(), WAIT)
            assert browser.lines == [{"type": "text", "text": "Once"}]

    asyncio.run(run())
    assert _nothing_remembered()


def test_stop_during_a_file_search(monkeypatch):
    """The search may finish in the background, but the model is not asked again."""
    started, finish = threading.Event(), threading.Event()

    def slow_search(_name):
        started.set()
        finish.wait(WAIT)
        return [], True

    async def run():
        script = [_tool_call("find_files", '{"name": "x"}'), DONE]
        async with _serving(monkeypatch, script) as server:
            browser = _Browser()
            reply = asyncio.create_task(browser.open())
            assert await asyncio.to_thread(started.wait, WAIT)
            browser.gone.set()
            await asyncio.wait_for(reply, WAIT)
            assert not finish.is_set()  # it did not wait for the search
            finish.set()
            assert server.requests == 1

    with patch("backend.tools.files.find_files", slow_search):
        asyncio.run(run())
    assert _nothing_remembered()


# --- more than one chat ---

def test_a_waiting_chat_does_not_block_another(monkeypatch):
    async def run():
        scripts = HANG, [_sse(content="Hello"), DONE]
        async with _serving(monkeypatch, *scripts) as server:
            stuck = _Browser()
            first = asyncio.create_task(stuck.open())
            await asyncio.wait_for(server.asked.wait(), WAIT)
            second = _Browser()
            await asyncio.wait_for(second.open(), WAIT)
            assert second.lines[-1]["reply"] == "Hello"
            assert not first.done()
            stuck.gone.set()
            await asyncio.wait_for(first, WAIT)

    asyncio.run(run())


def test_a_slow_direct_action_does_not_block_others():
    """The action can only finish if other work runs meanwhile."""
    finish = threading.Event()

    def slow_read(_path):
        assert finish.wait(WAIT)
        return "text"

    async def run():
        request = ChatRequest(message="x", action="read_file", argument="a.txt")
        action = asyncio.create_task(routes.chat(request, "key"))
        await asyncio.sleep(0.05)
        finish.set()
        assert (await action).result == "text"

    with patch("backend.tools.files.read_file", slow_read):
        asyncio.run(run())


# --- errors ---

def _timeout(cause: Exception) -> APITimeoutError:
    error = APITimeoutError(request=REQUEST)
    error.__cause__ = cause
    return error


def _status(kind, code: int, text="bad"):
    return kind(text, response=httpx.Response(code, request=REQUEST), body=None)


@pytest.mark.parametrize("error, expected", [
    (APIConnectionError(request=REQUEST), LLMUnreachableError),
    (_status(NotFoundError, 404), LLMUnreachableError),
    (_timeout(httpx.ConnectTimeout("x")), LLMUnreachableError),
    (_timeout(httpx.ReadTimeout("x")), LLMTimeoutError),
    (_status(BadRequestError, 400, "m does not support tools"), ToolsNotSupportedError),
    (_status(BadRequestError, 400), LLMError),
    (_status(InternalServerError, 500), LLMError),
])
def test_provider_errors_become_kora_errors(error, expected):
    client = MagicMock(close=AsyncMock())
    client.chat.completions.create = AsyncMock(side_effect=error)

    async def run():
        model = open_model(Provider("ollama", "http://test", "k", "m"))
        await anext(model.reply([], [], stream=False))

    with patch("backend.llm.openai_compatible.get_client", return_value=client):
        with pytest.raises(LLMError) as caught:
            asyncio.run(run())
    assert type(caught.value) is expected


def test_connection_is_released_after_each_message():
    client = MagicMock(close=AsyncMock())
    client.chat.completions.create = AsyncMock(side_effect=APIConnectionError(request=REQUEST))
    with patch("backend.llm.openai_compatible.get_client", return_value=client):
        with pytest.raises(LLMError):
            asyncio.run(agent.chat("hi"))
    client.close.assert_awaited_once()


def test_only_one_file_uses_the_openai_package():
    users = [
        path.relative_to(BACKEND).as_posix() for path in BACKEND.rglob("*.py")
        if re.search(r"^\s*(from|import) openai\b", path.read_text(encoding="utf-8"), re.M)
    ]
    assert users == ["llm/openai_compatible.py"]


def test_api_key_is_not_shown_when_a_provider_is_printed():
    assert "secret" not in repr(Provider("api", "http://test", "secret", "m"))
