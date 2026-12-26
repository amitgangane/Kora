"""Small, local OS integrations used by the assistant."""

import os
import shlex
import subprocess
from pathlib import Path
import platform


def open_app(app_name: str) -> dict[str, str]:

    if not app_name.strip():
        raise ValueError("App name cannot be empty")

    system = platform.system()

    if system == "Windows":
        command = ["cmd", "/c", "start", "", app_name]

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
    """Run a command and return its output.

    This is powerful by design; keep the API on localhost and add an
    allow-list or approval flow before using it with untrusted input.
    """
    if not command.strip():
        raise ValueError("command cannot be empty")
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


def _is_macos() -> bool:
    return os.uname().sysname == "Darwin"
