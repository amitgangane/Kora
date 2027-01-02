"""Tests for OS tools — no network, no LLM, runs everywhere."""

import subprocess
from unittest.mock import patch

import pytest

from backend import tools
from backend.tools import (
    SHELL_ALLOW_LIST,
    create_note,
    find_files,
    list_files,
    open_app,
    read_file,
    run_shell,
)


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


# --- open_app: allow-list ---

@pytest.fixture
def allow(monkeypatch):
    """Set ALLOWED_APPS for the test."""
    return lambda names: monkeypatch.setenv("ALLOWED_APPS", names)


@pytest.mark.parametrize("name", ["powershell", "cmd", "C:\\tools\\notepad", "../notepad"])
@patch("backend.tools.apps.subprocess.Popen")
def test_open_app_not_in_allow_list(mock_popen, name, monkeypatch):
    monkeypatch.delenv("ALLOWED_APPS", raising=False)
    with pytest.raises(PermissionError, match="app not allowed"):
        open_app(name)
    mock_popen.assert_not_called()


@patch("backend.tools.apps.subprocess.Popen")
@patch("backend.tools.apps.platform.system", return_value="Linux")
def test_open_app_allow_list_from_env(mock_system, mock_popen, allow):
    allow("Code, vlc")
    assert open_app("code")["status"] == "launch_requested"
    with pytest.raises(PermissionError):
        open_app("firefox")  # a default, but the setting replaces the defaults


# --- open_app: platform commands (mocked) ---

@patch("backend.tools.apps.subprocess.Popen")
@patch("backend.tools.apps.shutil.which", return_value="C:\\Windows\\notepad.exe")
@patch("backend.tools.apps.platform.system", return_value="Windows")
def test_open_app_windows_uses_resolved_path(mock_sys, mock_which, mock_popen, allow):
    allow("notepad")
    result = open_app("notepad")
    mock_which.assert_called_once_with("notepad")
    mock_popen.assert_called_once_with(
        ["cmd", "/c", "start", "", "C:\\Windows\\notepad.exe"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    assert result == {"app": "notepad", "status": "launch_requested"}


@patch("backend.tools.apps.shutil.which", return_value=None)
@patch("backend.tools.apps.platform.system", return_value="Windows")
def test_open_app_windows_missing_app(mock_sys, mock_which, allow):
    allow("fakexyz")
    with pytest.raises(FileNotFoundError, match="app not found"):
        open_app("fakexyz")


@patch("backend.tools.apps.subprocess.Popen")
@patch("backend.tools.apps.platform.system", return_value="Darwin")
def test_open_app_macos_command(mock_system, mock_popen, allow):
    allow("safari")
    result = open_app("Safari")
    mock_popen.assert_called_once_with(
        ["open", "-a", "Safari"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    assert result == {"app": "Safari", "status": "launch_requested"}


@patch("backend.tools.apps.subprocess.Popen")
@patch("backend.tools.apps.platform.system", return_value="Linux")
def test_open_app_linux_command(mock_system, mock_popen, allow):
    allow("firefox")
    result = open_app("firefox")
    mock_popen.assert_called_once_with(
        ["firefox"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    assert result == {"app": "firefox", "status": "launch_requested"}


@patch("backend.tools.apps.platform.system", return_value="FreeBSD")
def test_open_app_unsupported_os(mock_system, allow):
    allow("anything")
    with pytest.raises(OSError, match="Unsupported"):
        open_app("anything")


@patch("backend.tools.apps.subprocess.Popen", side_effect=OSError("not found"))
@patch("backend.tools.apps.platform.system", return_value="Linux")
def test_open_app_launch_failure_raises(mock_system, mock_popen, allow):
    allow("badapp")
    with pytest.raises(OSError, match="not found"):
        open_app("badapp")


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


def test_read_file_does_not_load_whole_file(root):
    # The invalid byte is far past max_chars, so it only fails if all is read.
    (root / "big.txt").write_bytes(b"a" * 1_000_000 + b"\xff")
    assert read_file("big.txt", max_chars=10) == "a" * 10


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
    try:
        (root / "link.txt").symlink_to(outside)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("creating symlinks needs Developer Mode or admin on Windows")
        raise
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


@pytest.mark.parametrize("system", ["Windows", "Linux"])
def test_run_shell_never_starts_a_process(root, system):
    (root / "a.txt").write_text("x")
    with patch("backend.tools.apps.platform.system", return_value=system), \
         patch("subprocess.Popen", side_effect=AssertionError("started a process")):
        for command in ("echo hi", "date", "whoami", "hostname", "pwd",
                        "ls -la", "dir /b", "cat a.txt", "type a.txt"):
            assert run_shell(command)["returncode"] == 0, command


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


@pytest.mark.parametrize("command", [
    "cat /etc/passwd", "cat ../x", "ls /", "dir /", "type /etc/passwd",
    "cat /c/Users", "ls -a ..", "dir /b ..",
])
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


@pytest.mark.parametrize("separator", [",", "=", " "])
@pytest.mark.parametrize("command", ["type", "cat"])
def test_run_shell_separator_cannot_reach_secret(root, command, separator):
    """cmd used to split "a.txt,.env" into two files after the path check."""
    (root / "a.txt").write_text("ok")
    (root / ".env").write_text("API_KEY=secret")
    try:
        result = run_shell(f"{command} a.txt{separator}.env")
    except PermissionError:
        return
    assert result["returncode"] == 1
    assert result["stdout"] == ""


@pytest.mark.parametrize("command", ["type a.txt,..\\outside.txt", "type a.txt,../outside.txt"])
def test_run_shell_separator_cannot_leave_root(tmp_path, monkeypatch, command):
    root = tmp_path / "root"
    root.mkdir()
    monkeypatch.setenv("FILES_ROOT", str(root))
    (root / "a.txt").write_text("ok")
    (tmp_path / "outside.txt").write_text("secret")
    result = run_shell(command)
    assert result["returncode"] == 1
    assert result["stdout"] == ""


@pytest.mark.parametrize("command", [
    "date -f notes.txt", "date --file=notes.txt", "hostname -F notes.txt", "whoami x", "pwd x",
])
def test_run_shell_no_argument_commands_reject_arguments(root, command):
    with pytest.raises(ValueError, match="takes no arguments"):
        run_shell(command)


def test_run_shell_unsupported_option_rejected(root):
    with pytest.raises(ValueError, match="unsupported option"):
        run_shell("ls -R")


def test_run_shell_cat_needs_a_path(root):
    with pytest.raises(ValueError, match="needs a file path"):
        run_shell("cat")


def test_run_shell_ls_hides_dotfiles_unless_asked(root):
    (root / ".hidden").write_text("")
    (root / "shown.txt").write_text("")
    assert run_shell("ls")["stdout"] == "shown.txt\n"
    assert run_shell("ls -a")["stdout"] == ".hidden\nshown.txt\n"
    assert run_shell("dir /a")["stdout"] == ".hidden\nshown.txt\n"


def test_run_shell_ls_multiple_targets(root):
    for name in ("one", "two"):
        (root / name).mkdir()
        (root / name / f"{name}.txt").write_text("")
    assert run_shell("ls one two")["stdout"] == "one:\none.txt\n\ntwo:\ntwo.txt\n"


# --- list_files ---

@pytest.mark.parametrize("path", [".", "", "/"])
def test_list_files_top_folder(root, path):
    (root / "my notes.txt").write_text("")
    (root / ".env").write_text("")
    assert list_files(path) == "my notes.txt\n"


def test_list_files_outside_root_denied(root):
    with pytest.raises(PermissionError, match="outside"):
        list_files("..")


# --- create_note ---

@pytest.mark.parametrize("title, expected", [
    ("Shopping list", "Shopping list"),
    ("../../evil", "evil"),
    ("C:\\Windows\\x", "C Windows x"),
    ("/etc/passwd", "etc passwd"),
    (".env", "env"),
    ("what? why: a*b", "what why a b"),
    ("con", "Note con"),
    ("NUL.txt", "Note NUL.txt"),
    ("two\nlines", "two lines"),
    ("trailing. ", "trailing"),
    ("ख़रीदारी", "ख़रीदारी"),
])
def test_note_title_becomes_a_safe_name(root, title, expected):
    assert create_note(title, "x") == f"Notes/{expected}.txt"
    assert [p.name for p in (root / "Notes").iterdir()] == [f"{expected}.txt"]


def test_note_never_overwrites(root):
    paths = [create_note("a", f"text {i}") for i in range(3)]
    assert paths == ["Notes/a.txt", "Notes/a (2).txt", "Notes/a (3).txt"]
    assert (root / "Notes" / "a.txt").read_text() == "text 0\n"


@pytest.mark.parametrize("title, text", [
    ("", "x"), ("...", "x"), ("a", ""), ("a", "  "), ("a", "x" * (tools.MAX_NOTE_CHARS + 1)),
])
def test_bad_note_refused(root, title, text):
    with pytest.raises(ValueError):
        create_note(title, text)
    assert not (root / "Notes").exists()


def test_note_keeps_any_language(root):
    create_note("a", "नमस्ते ☕")
    assert (root / "Notes" / "a.txt").read_text(encoding="utf-8") == "नमस्ते ☕\n"


# --- find_files ---

@pytest.fixture
def tree(root):
    for path in ("Budget 2026.csv", "Work/old budget.xlsx", "Work/plan.pdf",
                 ".env", ".git/budget", ".hidden/budget.txt"):
        (root / path).parent.mkdir(exist_ok=True)
        (root / path).write_text("")
    return root


@pytest.mark.parametrize("name, expected", [
    ("budget", ["Budget 2026.csv", "Work/old budget.xlsx"]),
    ("2026 BUDGET", ["Budget 2026.csv"]),
    ("*.pdf", ["Work/plan.pdf"]),
    ("env", []),
    ("../", []),
])
def test_find_files(tree, name, expected):
    assert find_files(name) == (expected, True)


def test_find_files_needs_a_name(root):
    with pytest.raises(ValueError):
        find_files("  ")


def test_find_files_is_limited(root):
    for i in range(tools.MAX_FOUND + 5):
        (root / f"a{i}.txt").write_text("")
    found, complete = find_files("a")
    assert (len(found), complete) == (tools.MAX_FOUND, False)
