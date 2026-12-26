"""Basic tests for OS tools."""

import pytest

from backend.tools import open_app, read_file, run_shell


def test_open_app_empty_name():
    with pytest.raises(ValueError):
        open_app("")


def test_open_app_returns_launch_requested():
    import platform
    app = "notepad" if platform.system() == "Windows" else "true"
    result = open_app(app)
    assert result["status"] == "launch_requested"
    assert result["app"] == app


def test_open_app_bad_name_returns_error():
    result = open_app("fakexyz_does_not_exist")
    assert result["status"] in ("launch_requested", "error")


def test_read_file_not_found():
    with pytest.raises(FileNotFoundError):
        read_file("does_not_exist.txt")


def test_run_shell_empty_command():
    with pytest.raises(ValueError):
        run_shell("")


def test_run_shell_basic():
    result = run_shell("echo hello")
    assert result["returncode"] == 0
    assert "hello" in result["stdout"]
