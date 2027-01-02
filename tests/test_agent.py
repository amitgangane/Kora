"""Tests for agent.py and the llm package — LLM calls are mocked, no Ollama or cloud API needed."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from openai import APIConnectionError, APITimeoutError, NotFoundError

from backend import agent
from backend.llm import LLMTimeoutError, LLMUnavailableError, get_providers
from backend.llm.openai_compatible import get_client

def chat(*args):
    return asyncio.run(agent.chat(*args))


def _fake_client() -> MagicMock:
    client = MagicMock(close=AsyncMock())
    client.chat.completions.create = AsyncMock()
    return client


def _patched_client():
    return patch("backend.llm.openai_compatible.get_client", return_value=_fake_client())


_REQUEST = httpx.Request("POST", "http://test/v1/chat/completions")

CLOUD_ENV = {
    "LLM_API_KEY": "sk-test",
    "LLM_API_MODEL": "cloud-model",
    "LLM_API_BASE_URL": "https://cloud.example/v1",
}


def _mock_completion(content: str) -> MagicMock:
    """Build a fake OpenAI ChatCompletion response."""
    mock = MagicMock()
    mock.choices[0].message.content = content
    mock.choices[0].message.tool_calls = None
    return mock


def _connection_error() -> APIConnectionError:
    return APIConnectionError(request=_REQUEST)


def _not_found_error() -> NotFoundError:
    response = httpx.Response(404, request=_REQUEST)
    return NotFoundError("model not found", response=response, body=None)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for key in ("LLM_PROVIDER", "LLM_TIMEOUT", "MODEL", "OLLAMA_BASE_URL",
                "LLM_API_KEY", "LLM_API_MODEL", "LLM_API_BASE_URL"):
        monkeypatch.delenv(key, raising=False)


def _timeout_error(cause: Exception) -> APITimeoutError:
    """A timeout as the SDK raises it, with the httpx error as its cause."""
    error = APITimeoutError(request=_REQUEST)
    error.__cause__ = cause
    return error


def _set(monkeypatch, env: dict[str, str]) -> None:
    for key, value in env.items():
        monkeypatch.setenv(key, value)


# --- basic chat (default: ollama) ---

def test_chat_returns_model_response():
    with _patched_client() as mock_get:
        mock_get.return_value.chat.completions.create.return_value = _mock_completion("Hi there!")
        assert chat("hello").reply == "Hi there!"


def test_chat_sends_user_message():
    with _patched_client() as mock_get:
        create = mock_get.return_value.chat.completions.create
        create.return_value = _mock_completion("ok")
        chat("what is 2+2")

    assert create.call_args.kwargs["messages"][1:] == [{"role": "user", "content": "what is 2+2"}]


def test_chat_uses_model_from_env(monkeypatch):
    monkeypatch.setenv("MODEL", "test-model")
    with _patched_client() as mock_get:
        create = mock_get.return_value.chat.completions.create
        create.return_value = _mock_completion("ok")
        chat("hi")

    assert create.call_args.kwargs["model"] == "test-model"


def test_chat_none_content_returns_empty_string():
    with _patched_client() as mock_get:
        mock_get.return_value.chat.completions.create.return_value = _mock_completion(None)
        assert chat("hi").reply == ""


# --- provider selection ---

def test_default_provider_is_ollama():
    providers = get_providers()
    assert [p.name for p in providers] == ["ollama"]
    assert providers[0].base_url == "http://localhost:11434/v1"
    assert providers[0].model == "gemma3:4b"


def test_api_provider_uses_cloud_settings(monkeypatch):
    _set(monkeypatch, {"LLM_PROVIDER": "api", **CLOUD_ENV})
    [provider] = get_providers()
    assert provider.name == "api"
    assert provider.base_url == "https://cloud.example/v1"
    assert provider.api_key == "sk-test"
    assert provider.model == "cloud-model"


def test_api_provider_defaults_to_openai_url(monkeypatch):
    _set(monkeypatch, {"LLM_PROVIDER": "api", "LLM_API_KEY": "k", "LLM_API_MODEL": "m"})
    assert get_providers()[0].base_url == "https://api.openai.com/v1"


def test_api_provider_without_key_raises(monkeypatch):
    _set(monkeypatch, {"LLM_PROVIDER": "api", "LLM_API_MODEL": "m"})
    with pytest.raises(LLMUnavailableError, match="LLM_API_KEY"):
        get_providers()


def test_auto_orders_local_then_cloud(monkeypatch):
    _set(monkeypatch, {"LLM_PROVIDER": "auto", **CLOUD_ENV})
    assert [p.name for p in get_providers()] == ["ollama", "api"]


def test_auto_without_cloud_config_is_local_only(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    assert [p.name for p in get_providers()] == ["ollama"]


def test_invalid_provider_raises(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "banana")
    with pytest.raises(LLMUnavailableError, match="invalid LLM_PROVIDER"):
        get_providers()


def test_provider_name_is_case_insensitive(monkeypatch):
    _set(monkeypatch, {"LLM_PROVIDER": " API ", **CLOUD_ENV})
    assert get_providers()[0].name == "api"


# --- fallback ---

def _clients_by_provider(local: Exception | str):
    """Return a get_client side_effect giving each provider its own mock client.

    `local` is either the error Ollama raises or the text it answers with.
    """
    clients = {}

    def factory(provider):
        if provider.name not in clients:
            client = _fake_client()
            create = client.chat.completions.create
            if provider.name == "ollama" and isinstance(local, Exception):
                create.side_effect = local
            else:
                text = local if provider.name == "ollama" else "from cloud"
                create.return_value = _mock_completion(text)
            clients[provider.name] = client
        return clients[provider.name]

    return factory, clients


@pytest.mark.parametrize("error", [
    _connection_error(),
    _not_found_error(),
    _timeout_error(httpx.ConnectTimeout("no route")),
])
def test_auto_falls_back_to_cloud(monkeypatch, error):
    _set(monkeypatch, {"LLM_PROVIDER": "auto", **CLOUD_ENV})
    factory, clients = _clients_by_provider(error)
    with patch("backend.llm.openai_compatible.get_client", side_effect=factory):
        assert chat("hi").reply == "from cloud"

    assert clients["api"].chat.completions.create.call_args.kwargs["model"] == "cloud-model"


def test_auto_prefers_local_when_available(monkeypatch):
    _set(monkeypatch, {"LLM_PROVIDER": "auto", **CLOUD_ENV})
    factory, clients = _clients_by_provider("from local")
    with patch("backend.llm.openai_compatible.get_client", side_effect=factory):
        assert chat("hi").reply == "from local"
    assert "api" not in clients


def test_all_providers_down_raises(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    with _patched_client() as mock_get:
        mock_get.return_value.chat.completions.create.side_effect = _connection_error()
        with pytest.raises(LLMUnavailableError, match="no LLM provider available"):
            chat("hi")


# --- timeout ---

def test_slow_local_model_does_not_fall_back(monkeypatch):
    """A slow reply must not send the message to the cloud."""
    _set(monkeypatch, {"LLM_PROVIDER": "auto", **CLOUD_ENV})
    factory, clients = _clients_by_provider(_timeout_error(httpx.ReadTimeout("slow")))
    with patch("backend.llm.openai_compatible.get_client", side_effect=factory):
        with pytest.raises(LLMTimeoutError):
            chat("hi")
    assert "api" not in clients


@pytest.mark.parametrize("value, expected", [(None, 120), ("", 120), ("30", 30)])
def test_client_timeout(monkeypatch, value, expected):
    if value is not None:
        monkeypatch.setenv("LLM_TIMEOUT", value)
    timeout = get_client(get_providers()[0]).timeout
    assert timeout.read == expected
    assert timeout.connect == 5


@pytest.mark.parametrize("value", ["soon", "0", "-1", "nan", "inf"])
def test_invalid_timeout_raises(monkeypatch, value):
    monkeypatch.setenv("LLM_TIMEOUT", value)
    with pytest.raises(LLMUnavailableError, match="invalid LLM_TIMEOUT"):
        chat("hi")
