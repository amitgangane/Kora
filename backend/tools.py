"""Small, local OS integrations used by the assistant."""

import re
import shlex
import shutil
import subprocess
from pathlib import Path
import platform

# Shell metacharacters that could chain or redirect commands.
_UNSAFE_PATTERN = re.compile(r"[&|;<>`$(){}!\"\']")

# Only these commands may be run through run_shell.
SHELL_ALLOW_LIST = {"echo", "date", "whoami", "hostname", "dir", "ls", "pwd", "type", "cat"}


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
    path = Path(file_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"file not found: {path}")
    return path.read_text(encoding="utf-8")[:max_chars]


def run_shell(command: str) -> dict[str, str | int]:
    """Run an allowed command and return its output."""
    if not command.strip():
        raise ValueError("command cannot be empty")

    base_cmd = command.split()[0]
    if base_cmd not in SHELL_ALLOW_LIST:
        raise ValueError(
            f"command not allowed: {base_cmd}. "
            f"Permitted: {', '.join(sorted(SHELL_ALLOW_LIST))}"
        )

    completed = subprocess.run(
        command,
        shell=True,
        text=True,
        capture_output=True,
        timeout=30,
    )
    return {
        "command": shlex.join(command.split()),
        "returncode": completed.returncode,
        "stdout": completed.stdout,
        "stderr": completed.stderr,
    }
