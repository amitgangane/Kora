"""Tests for API key authentication."""

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend.agent import AgentReply
from backend.main import app

client = TestClient(app)

API_KEY = "test-secret-key"


def _env(key):
    """Return API_KEY for auth, fall through for others."""
    if key == "API_KEY":
        return API_KEY
    return None


def test_chat_no_key_returns_401():
    with patch("backend.auth.os.getenv", side_effect=_env):
        response = client.post("/chat", json={"message": "hi"})
    assert response.status_code == 401
    assert "missing" in response.json()["detail"]


def test_chat_wrong_key_returns_403():
    with patch("backend.auth.os.getenv", side_effect=_env):
        response = client.post(
            "/chat",
            json={"message": "hi"},
            headers={"X-API-Key": "wrong-key"},
        )
    assert response.status_code == 403
    assert "invalid" in response.json()["detail"]


def test_chat_correct_key_passes():
    with patch("backend.auth.os.getenv", side_effect=_env), \
         patch("backend.routes.agent_chat", return_value=AgentReply("hello")):
        response = client.post(
            "/chat",
            json={"message": "hi"},
            headers={"X-API-Key": API_KEY},
        )
    assert response.status_code == 200
    assert response.json()["reply"] == "hello"


def test_chat_no_api_key_configured_returns_500():
    with patch("backend.auth.os.getenv", return_value=None):
        response = client.post(
            "/chat",
            json={"message": "hi"},
            headers={"X-API-Key": "anything"},
        )
    assert response.status_code == 500
    assert "not configured" in response.json()["detail"]


@pytest.mark.parametrize("placeholder", ["change-me", "dev-secret-key-change-me"])
def test_chat_placeholder_api_key_rejected(placeholder):
    with patch("backend.auth.os.getenv", return_value=placeholder):
        response = client.post(
            "/chat", json={"message": "hi"}, headers={"X-API-Key": placeholder}
        )
    assert response.status_code == 500
    assert "example value" in response.json()["detail"]


def test_health_needs_no_key():
    response = client.get("/health")
    assert response.status_code == 200
