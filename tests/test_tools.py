"""Tests for OS tools — no network, no LLM, runs everywhere."""

import subprocess
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from backend.tools import open_app, read_file, run_shell


# --- open_app ---

def test_open_app_empty_name():
    with pytest.raises(ValueError, match="cannot be empty"):
        open_app("")


def test_open_app_whitespace_only():
    with pytest.raises(ValueError, match="cannot be empty"):
        open_app("   ")


@patch("backend.tools.subprocess.Popen")
@patch("backend.tools.platform.system", return_value="Windows")
def test_open_app_windows_command(mock_system, mock_popen):
    result = open_app("notepad")
    mock_popen.assert_called_once_with(
        ["cmd", "/c", "start", "", "notepad"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    assert result == {"app": "notepad", "status": "launch_requested"}


@patch("backend.tools.subprocess.Popen")
@patch("backend.tools.platform.system", return_value="Darwin")
def test_open_app_macos_command(mock_system, mock_popen):
    result = open_app("Safari")
    mock_popen.assert_called_once_with(
        ["open", "-a", "Safari"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    assert result == {"app": "Safari", "status": "launch_requested"}


@patch("backend.tools.subprocess.Popen")
@patch("backend.tools.platform.system", return_value="Linux")
def test_open_app_linux_command(mock_system, mock_popen):
    result = open_app("firefox")
    mock_popen.assert_called_once_with(
        ["firefox"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    assert result == {"app": "firefox", "status": "launch_requested"}


@patch("backend.tools.platform.system", return_value="FreeBSD")
def test_open_app_unsupported_os(mock_system):
    with pytest.raises(OSError, match="Unsupported"):
        open_app("anything")


@patch("backend.tools.subprocess.Popen", side_effect=OSError("not found"))
@patch("backend.tools.platform.system", return_value="Linux")
def test_open_app_oserror_returns_error(mock_system, mock_popen):
    result = open_app("badapp")
    assert result["status"] == "error"
    assert result["app"] == "badapp"
    assert "not found" in result["message"]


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
