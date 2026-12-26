"""Tests for agent.py — LLM calls are mocked, no Ollama needed."""

from unittest.mock import MagicMock, patch


def _mock_completion(content: str) -> MagicMock:
    """Build a fake OpenAI ChatCompletion response."""
    mock = MagicMock()
    mock.choices[0].message.content = content
    return mock


def test_chat_returns_model_response():
    with patch("backend.agent.get_client") as mock_get:
        mock_get.return_value.chat.completions.create.return_value = (
            _mock_completion("Hi there!")
        )
        from backend.agent import chat
        result = chat("hello")

    assert result == "Hi there!"


def test_chat_sends_user_message():
    with patch("backend.agent.get_client") as mock_get:
        mock_client = mock_get.return_value
        mock_client.chat.completions.create.return_value = (
            _mock_completion("ok")
        )
        from backend.agent import chat
        chat("what is 2+2")

    call_kwargs = mock_client.chat.completions.create.call_args
    messages = call_kwargs.kwargs.get("messages") or call_kwargs[1].get("messages")
    assert messages == [{"role": "user", "content": "what is 2+2"}]


def test_chat_uses_model_from_env():
    with patch("backend.agent.get_client") as mock_get, \
         patch("backend.agent.os.getenv", return_value="test-model"):
        mock_client = mock_get.return_value
        mock_client.chat.completions.create.return_value = (
            _mock_completion("ok")
        )
        from backend.agent import chat
        chat("hi")

    call_kwargs = mock_client.chat.completions.create.call_args
    model = call_kwargs.kwargs.get("model") or call_kwargs[1].get("model")
    assert model == "test-model"
