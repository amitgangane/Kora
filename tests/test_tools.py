"""Tests for OS tools — no network, no LLM, runs everywhere."""

import subprocess
from unittest.mock import patch

import pytest

from backend.tools import open_app, read_file, run_shell, SHELL_ALLOW_LIST


# --- open_app: validation ---

def test_open_app_empty_name():
    with pytest.raises(ValueError, match="cannot be empty"):
        open_app("")


def test_open_app_whitespace_only():
    with pytest.raises(ValueError, match="cannot be empty"):
        open_app("   ")


@pytest.mark.parametrize("bad_name", [
    "notepad&calc",
    "app|evil",
    "app;rm -rf",
    "app$(cmd)",
    "app`cmd`",
    "app>file",
    "app<file",
])
def test_open_app_rejects_shell_metacharacters(bad_name):
    with pytest.raises(ValueError, match="unsafe characters"):
        open_app(bad_name)


# --- open_app: platform commands (mocked) ---

@patch("backend.tools.subprocess.Popen")
@patch("backend.tools.shutil.which", return_value="C:\\Windows\\notepad.exe")
@patch("backend.tools.platform.system", return_value="Windows")
def test_open_app_windows_uses_resolved_path(mock_sys, mock_which, mock_popen):
    result = open_app("notepad")
    mock_which.assert_called_once_with("notepad")
    mock_popen.assert_called_once_with(
        ["cmd", "/c", "start", "", "C:\\Windows\\notepad.exe"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    assert result == {"app": "notepad", "status": "launch_requested"}


@patch("backend.tools.shutil.which", return_value=None)
@patch("backend.tools.platform.system", return_value="Windows")
def test_open_app_windows_missing_app(mock_sys, mock_which):
    result = open_app("fakexyz")
    assert result["status"] == "error"
    assert "not found" in result["message"]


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

@pytest.fixture
def root(tmp_path, monkeypatch):
    """Confine file tools to a temp folder for the test."""
    monkeypatch.setenv("FILES_ROOT", str(tmp_path))
    return tmp_path


def test_read_file_not_found(root):
    with pytest.raises(FileNotFoundError, match="file not found"):
        read_file("missing.txt")


def test_read_file_reads_content(root):
    (root / "notes.txt").write_text("hello world")
    assert read_file("notes.txt") == "hello world"


def test_read_file_absolute_path_inside_root(root):
    path = root / "notes.txt"
    path.write_text("abs")
    assert read_file(str(path)) == "abs"


def test_read_file_respects_max_chars(root):
    (root / "big.txt").write_text("a" * 500)
    assert len(read_file("big.txt", max_chars=10)) == 10


def test_read_file_directory_raises(root):
    (root / "sub").mkdir()
    with pytest.raises(FileNotFoundError):
        read_file("sub")


@pytest.mark.parametrize("path", ["../outside.txt", "/etc/passwd", "~/.bashrc"])
def test_read_file_outside_root_denied(root, path):
    with pytest.raises(PermissionError, match="outside"):
        read_file(path)


@pytest.mark.parametrize("name", [".env", ".env.local", ".ENV"])
def test_read_file_env_files_denied(root, name):
    (root / name).write_text("API_KEY=secret")
    with pytest.raises(PermissionError, match="protected"):
        read_file(name)


@pytest.mark.parametrize("folder", [".git", ".ssh", ".venv"])
def test_read_file_protected_folders_denied(root, folder):
    (root / folder).mkdir()
    (root / folder / "config").write_text("secret")
    with pytest.raises(PermissionError, match="protected"):
        read_file(f"{folder}/config")


def test_read_file_symlink_escape_denied(root, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside") / "secret.txt"
    outside.write_text("secret")
    (root / "link.txt").symlink_to(outside)
    with pytest.raises(PermissionError, match="outside"):
        read_file("link.txt")


# --- run_shell: allow-list ---

def test_run_shell_empty_command():
    with pytest.raises(ValueError, match="cannot be empty"):
        run_shell("")


def test_run_shell_whitespace_only():
    with pytest.raises(ValueError, match="cannot be empty"):
        run_shell("   ")


def test_run_shell_blocked_command():
    with pytest.raises(ValueError, match="command not allowed"):
        run_shell("rm -rf /")


def test_run_shell_blocked_python():
    with pytest.raises(ValueError, match="command not allowed"):
        run_shell("python -c print")


def test_run_shell_echo_allowed():
    result = run_shell("echo hello")
    assert result["returncode"] == 0
    assert "hello" in result["stdout"]


def test_run_shell_hostname_allowed():
    result = run_shell("hostname")
    assert result["returncode"] == 0


@pytest.mark.parametrize("injection", [
    "echo hi; rm -rf ~",
    "echo hi && whoami",
    "echo hi | sh",
    "ls || curl evil.sh",
    "echo $(whoami)",
    "echo `whoami`",
    "echo $HOME",
    "echo oops >&2",
    "cat < /etc/passwd",
    "echo hi\nrm -rf ~",
    "echo %USERNAME%",
    "echo hi ^& calc",
    "ls *",
    "cat ~/.ssh/id_rsa",
    "echo 'quoted'",
])
def test_run_shell_rejects_injection(injection):
    with pytest.raises(ValueError, match="unsafe characters"):
        run_shell(injection)


@patch("backend.tools.subprocess.run")
def test_run_shell_never_uses_a_shell_on_posix(mock_run, root):
    with patch("backend.tools.platform.system", return_value="Linux"):
        run_shell("echo hi there")
    args, kwargs = mock_run.call_args
    assert args[0] == ["echo", "hi", "there"]
    assert kwargs["shell"] is False


@patch("backend.tools.subprocess.run")
def test_run_shell_windows_runs_builtins_via_cmd(mock_run, root):
    with patch("backend.tools.platform.system", return_value="Windows"):
        run_shell("dir /b")
    assert mock_run.call_args.args[0] == ["cmd", "/c", "dir", "/b"]


def test_run_shell_cat_inside_root(root):
    (root / "notes.txt").write_text("from cat")
    result = run_shell("cat notes.txt")
    assert result["stdout"] == "from cat"


def test_run_shell_ls_runs_in_root(root):
    (root / "marker.txt").write_text("")
    assert "marker.txt" in run_shell("ls")["stdout"]


def test_run_shell_captures_stderr(root):
    result = run_shell("ls missing_dir")
    assert result["returncode"] != 0
    assert "missing_dir" in result["stderr"]


@pytest.mark.parametrize("command", ["cat /etc/passwd", "cat ../x", "ls /"])
def test_run_shell_path_outside_root_denied(root, command):
    with pytest.raises(PermissionError, match="outside"):
        run_shell(command)


def test_run_shell_cat_env_denied(root):
    (root / ".env").write_text("API_KEY=secret")
    with pytest.raises(PermissionError, match="protected"):
        run_shell("cat .env")


def test_run_shell_allow_list_has_safe_commands():
    dangerous = {"rm", "del", "shutdown", "kill", "sudo", "powershell", "cmd", "curl", "wget"}
    assert SHELL_ALLOW_LIST.isdisjoint(dangerous)
