"""Small, local OS integrations used by the assistant."""

import os
import platform
import re
import shlex
import shutil
import subprocess
from pathlib import Path

# Shell metacharacters that could chain or redirect commands.
_UNSAFE_PATTERN = re.compile(r"[&|;<>`$(){}!\"\']")

# run_shell is stricter: also blocks quoting, globbing, variable expansion
# (% on Windows, ~ on POSIX), cmd escapes (^) and line breaks.
_SHELL_UNSAFE_PATTERN = re.compile(r"[&|;<>`$(){}!\"'%^*?\[\]~\r\n]")

# Only these commands may be run through run_shell.
SHELL_ALLOW_LIST = {"echo", "date", "whoami", "hostname", "dir", "ls", "pwd", "type", "cat"}

# Commands whose arguments are file paths and must stay inside FILES_ROOT.
_PATH_COMMANDS = {"cat", "type", "ls", "dir"}

# Files and folders that are never readable, even inside FILES_ROOT.
_SECRET_FILE_PATTERN = re.compile(r"^\.env(\..*)?$", re.IGNORECASE)
_BLOCKED_DIRS = {".git", ".ssh", ".aws", ".gnupg", ".venv"}


def files_root() -> Path:
    """Folder that file tools are confined to (FILES_ROOT, default: working dir)."""
    return Path(os.getenv("FILES_ROOT") or Path.cwd()).expanduser().resolve()


def safe_path(file_path: str) -> Path:
    """Resolve a path and refuse anything outside FILES_ROOT or holding secrets."""
    root = files_root()
    path = Path(file_path).expanduser()
    if not path.is_absolute():
        path = root / path
    # resolve() follows symlinks, so a link pointing outside the root is caught.
    path = path.resolve()

    if not path.is_relative_to(root):
        raise PermissionError(f"access denied: {file_path} is outside {root}")

    for part in path.relative_to(root).parts:
        if part.lower() in _BLOCKED_DIRS or _SECRET_FILE_PATTERN.match(part):
            raise PermissionError(f"access denied: {part} is protected")
    return path


def open_app(app_name: str) -> dict[str, str]:

    if not app_name.strip():
        raise ValueError("App name cannot be empty")

    if _UNSAFE_PATTERN.search(app_name):
        raise ValueError(f"App name contains unsafe characters: {app_name}")

    system = platform.system()

    if system == "Windows":
        # Verify the app exists before launching via cmd.
        resolved = shutil.which(app_name)
        if resolved is None:
            return {"app": app_name, "status": "error", "message": "app not found"}
        command = ["cmd", "/c", "start", "", resolved]

    elif system == "Darwin":
        command = ["open", "-a", app_name]

    elif system == "Linux":
        command = [app_name]

    else:
        raise OSError("Unsupported operating system")

    try:
        subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True
        )

        return {
            "app": app_name,
            "status": "launch_requested"
        }

    except OSError as e:
        return {
            "app": app_name,
            "status": "error",
            "message": str(e)
        }


def read_file(file_path: str, max_chars: int = 100_000) -> str:
    path = safe_path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"file not found: {file_path}")
    return path.read_text(encoding="utf-8")[:max_chars]


def _is_flag(arg: str, windows: bool) -> bool:
    return arg.startswith("-") or (windows and arg.startswith("/"))


def run_shell(command: str) -> dict[str, str | int]:
    """Run one allowed command, without a shell on POSIX, and return its output."""
    if not command.strip():
        raise ValueError("command cannot be empty")

    if _SHELL_UNSAFE_PATTERN.search(command):
        raise ValueError(f"command contains unsafe characters: {command}")

    args = command.split()
    base_cmd = args[0]
    if base_cmd not in SHELL_ALLOW_LIST:
        raise ValueError(
            f"command not allowed: {base_cmd}. "
            f"Permitted: {', '.join(sorted(SHELL_ALLOW_LIST))}"
        )

    windows = platform.system() == "Windows"
    if base_cmd in _PATH_COMMANDS:
        for arg in args[1:]:
            if not _is_flag(arg, windows):
                safe_path(arg)

    # echo, date, dir and type are cmd built-ins on Windows, so they need cmd.
    # That is safe here because every cmd metacharacter is rejected above.
    argv = ["cmd", "/c", *args] if windows else args

    completed = subprocess.run(
        argv,
        shell=False,
        text=True,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        cwd=files_root(),
        timeout=30,
    )
    return {
        "command": shlex.join(args),
        "returncode": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
    }
