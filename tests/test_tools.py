"""Tests for OS tools — no network, no LLM, runs everywhere."""

import platform
import tempfile
from pathlib import Path

import pytest

from backend.tools import open_app, read_file, run_shell


# --- open_app ---

def test_open_app_empty_name():
    with pytest.raises(ValueError, match="cannot be empty"):
        open_app("")


def test_open_app_whitespace_only():
    with pytest.raises(ValueError, match="cannot be empty"):
        open_app("   ")


def test_open_app_valid_app():
    app = "notepad" if platform.system() == "Windows" else "true"
    result = open_app(app)
    assert result["status"] == "launch_requested"
    assert result["app"] == app


def test_open_app_nonexistent_returns_error():
    result = open_app("fakexyz_no_such_app_123")
    # On Windows, cmd /c start may still return launch_requested
    assert result["status"] in ("launch_requested", "error")
    assert result["app"] == "fakexyz_no_such_app_123"


# --- read_file ---

def test_read_file_not_found():
    with pytest.raises(FileNotFoundError, match="file not found"):
        read_file("/nonexistent/path/xyz.txt")


def test_read_file_reads_content():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as f:
        f.write("hello world")
        f.flush()
        result = read_file(f.name)
    assert result == "hello world"
    Path(f.name).unlink()


def test_read_file_respects_max_chars():
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as f:
        f.write("a" * 500)
        f.flush()
        result = read_file(f.name, max_chars=10)
    assert len(result) == 10
    Path(f.name).unlink()


def test_read_file_directory_raises():
    with tempfile.TemporaryDirectory() as d:
        with pytest.raises(FileNotFoundError):
            read_file(d)


# --- run_shell ---

def test_run_shell_empty_command():
    with pytest.raises(ValueError, match="cannot be empty"):
        run_shell("")


def test_run_shell_whitespace_only():
    with pytest.raises(ValueError, match="cannot be empty"):
        run_shell("   ")


def test_run_shell_echo():
    result = run_shell("echo hello")
    assert result["returncode"] == 0
    assert "hello" in result["stdout"]


def test_run_shell_captures_stderr():
    result = run_shell("echo oops >&2")
    assert "oops" in result["stderr"]


def test_run_shell_nonzero_exit():
    result = run_shell("exit 1")
    assert result["returncode"] == 1
