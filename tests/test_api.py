"""Tests for the FastAPI endpoints — full HTTP layer, mocked LLM."""

import importlib
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from openai import APITimeoutError, InternalServerError

import backend.main
from backend.agent import AgentReply, LLMUnavailableError
from backend.main import app

client = TestClient(app)

API_KEY = "test-secret-key"
HEADERS = {"X-API-Key": API_KEY}


def _env(key):
    if key == "API_KEY":
        return API_KEY
    return None


def _auth():
    """Context manager that patches auth for all API tests."""
    return patch("backend.auth.os.getenv", side_effect=_env)


# --- /health ---

def test_health_returns_ok():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


# --- chat window ---

def test_chat_page_is_served_without_the_key():
    with _auth():
        response = client.get("/")
    assert response.status_code == 200
    assert "Kora" in response.text
    assert API_KEY not in response.text
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


def test_chat_page_files_exist():
    for name in ("app.js", "style.css"):
        assert client.get(f"/static/{name}").status_code == 200


# --- /chat with LLM ---

def test_chat_plain_message():
    with _auth(), patch("backend.routes.agent_chat", return_value=AgentReply("Hello back!")):
        response = client.post("/chat", json={"message": "hi"}, headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["reply"] == "Hello back!"


def test_chat_llm_unavailable_returns_503():
    with _auth(), patch("backend.routes.agent_chat", side_effect=LLMUnavailableError("no LLM provider available")):
        response = client.post("/chat", json={"message": "hi"}, headers=HEADERS)
    assert response.status_code == 503
    assert "no LLM provider" in response.json()["detail"]


def test_chat_llm_provider_error_returns_502():
    request = httpx.Request("POST", "http://test/v1/chat/completions")
    error = InternalServerError("boom", response=httpx.Response(500, request=request), body=None)
    with _auth(), patch("backend.routes.agent_chat", side_effect=error):
        response = client.post("/chat", json={"message": "hi"}, headers=HEADERS)
    assert response.status_code == 502
    assert "LLM provider error" in response.json()["detail"]


def test_chat_empty_message_rejected():
    with _auth():
        response = client.post("/chat", json={"message": ""}, headers=HEADERS)
    assert response.status_code == 422


def test_chat_missing_message_rejected():
    with _auth():
        response = client.post("/chat", json={}, headers=HEADERS)
    assert response.status_code == 422


# --- /chat with actions ---

def test_chat_action_without_argument():
    with _auth():
        response = client.post(
            "/chat", json={"message": "do it", "action": "open_app"}, headers=HEADERS
        )
    assert response.status_code == 400
    assert "argument is required" in response.json()["detail"]


def test_chat_unknown_action():
    with _auth():
        response = client.post(
            "/chat",
            json={"message": "x", "action": "hack_nasa", "argument": "go"},
            headers=HEADERS,
        )
    assert response.status_code == 400
    assert "unknown action" in response.json()["detail"]


def test_chat_open_app_action():
    with _auth(), patch("backend.tools.apps.open_app", return_value={"app": "calc", "status": "launch_requested"}):
        response = client.post(
            "/chat",
            json={"message": "open calc", "action": "open_app", "argument": "calc"},
            headers=HEADERS,
        )
    assert response.status_code == 200
    assert response.json()["result"]["status"] == "launch_requested"


def test_chat_read_file_action():
    with _auth(), patch("backend.tools.files.read_file", return_value="file content here"):
        response = client.post(
            "/chat",
            json={"message": "read", "action": "read_file", "argument": "test.txt"},
            headers=HEADERS,
        )
    assert response.status_code == 200
    assert response.json()["result"] == "file content here"


def test_chat_shell_action():
    with _auth(), patch("backend.tools.system.run_shell", return_value={"returncode": 0, "stdout": "ok", "stderr": "", "command": "echo ok"}):
        response = client.post(
            "/chat",
            json={"message": "run", "action": "shell", "argument": "echo ok"},
            headers=HEADERS,
        )
    assert response.status_code == 200
    assert response.json()["result"]["returncode"] == 0


def test_chat_action_tool_error_returns_400():
    with _auth(), patch("backend.tools.files.read_file", side_effect=FileNotFoundError("file not found: /x")):
        response = client.post(
            "/chat",
            json={"message": "read", "action": "read_file", "argument": "/x"},
            headers=HEADERS,
        )
    assert response.status_code == 400
    assert "file not found" in response.json()["detail"]


def test_chat_action_permission_error_returns_400():
    with _auth(), patch("backend.tools.files.read_file", side_effect=PermissionError("access denied")):
        response = client.post(
            "/chat",
            json={"message": "read", "action": "read_file", "argument": "/etc/shadow"},
            headers=HEADERS,
        )
    assert response.status_code == 400
    assert "access denied" in response.json()["detail"]


def test_chat_action_os_error_returns_400():
    with _auth(), patch("backend.tools.apps.open_app", side_effect=OSError("Unsupported operating system")):
        response = client.post(
            "/chat",
            json={"message": "open", "action": "open_app", "argument": "app"},
            headers=HEADERS,
        )
    assert response.status_code == 400
    assert "Unsupported" in response.json()["detail"]


def test_chat_open_app_failure_is_not_reported_as_success():
    with _auth(), patch("backend.tools.apps.open_app", side_effect=FileNotFoundError("app not found: calc")):
        response = client.post(
            "/chat",
            json={"message": "open", "action": "open_app", "argument": "calc"},
            headers=HEADERS,
        )
    assert response.status_code == 400
    assert "app not found" in response.json()["detail"]


def test_chat_llm_timeout_returns_504():
    error = APITimeoutError(request=httpx.Request("POST", "http://test/v1/chat/completions"))
    with _auth(), patch("backend.routes.agent_chat", side_effect=error):
        response = client.post("/chat", json={"message": "hi"}, headers=HEADERS)
    assert response.status_code == 504
    assert "timed out" in response.json()["detail"]


# --- startup ---

def test_env_file_overrides_existing_variables():
    """A stale API_KEY in the terminal must not win over .env."""
    with patch("dotenv.load_dotenv") as mock_load:
        importlib.reload(backend.main)
    mock_load.assert_called_once_with(override=True)
