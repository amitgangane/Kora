"""The date and time, and a few shell-like commands written in Python."""

import getpass
import re
import socket
from datetime import datetime

from backend.tools.files import MAX_READ_CHARS, _ls, files_root, read_file, safe_path
from backend.tools.registry import Risk, Tool, register

# run_shell is stricter: it has no quoting, globbing or variable expansion, so
# those characters are refused instead of being silently taken literally.
_SHELL_UNSAFE_PATTERN = re.compile(r"[&|;<>`$(){}!\"'%^*?\[\]~\r\n]")

# --- run_shell commands ---
# These are Python functions, not real programs. No shell or executable ever
# sees the arguments, so there is no second parser that could split or read
# them differently from the checks in safe_path.


def _no_args(name: str, args: list[str]) -> None:
    if args:
        raise ValueError(f"{name} takes no arguments")


def _echo(_name: str, args: list[str]) -> str:
    return " ".join(args) + "\n"


def _date(name: str, args: list[str]) -> str:
    _no_args(name, args)
    return datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %z") + "\n"


def _whoami(name: str, args: list[str]) -> str:
    _no_args(name, args)
    return getpass.getuser() + "\n"


def _hostname(name: str, args: list[str]) -> str:
    _no_args(name, args)
    return socket.gethostname() + "\n"


def _pwd(name: str, args: list[str]) -> str:
    _no_args(name, args)
    return f"{files_root()}\n"


def _cat(name: str, args: list[str]) -> str:
    if not args:
        raise ValueError(f"{name} needs a file path")
    # Check every path first, so one bad path means nothing is read.
    for arg in args:
        safe_path(arg)
    return "".join(read_file(arg) for arg in args)[:MAX_READ_CHARS]


_COMMANDS = {
    "echo": _echo,
    "date": _date,
    "whoami": _whoami,
    "hostname": _hostname,
    "pwd": _pwd,
    "cat": _cat,
    "type": _cat,
    "ls": _ls,
    "dir": _ls,
}

# Only these commands may be run through run_shell.
SHELL_ALLOW_LIST = frozenset(_COMMANDS)


def run_shell(command: str) -> dict[str, str | int]:
    """Run one built-in command and return its output. Never starts a process."""
    if not command.strip():
        raise ValueError("command cannot be empty")

    if _SHELL_UNSAFE_PATTERN.search(command):
        raise ValueError(f"command contains unsafe characters: {command}")

    name, *args = command.split()
    handler = _COMMANDS.get(name)
    if handler is None:
        raise ValueError(
            f"command not allowed: {name}. "
            f"Permitted: {', '.join(sorted(SHELL_ALLOW_LIST))}"
        )

    returncode, stdout, stderr = 0, "", ""
    try:
        stdout = handler(name, args)
    except FileNotFoundError as exc:
        returncode, stderr = 1, f"{name}: {exc}\n"
    return {
        "command": " ".join([name, *args]),
        "returncode": returncode,
        "stdout": stdout,
        "stderr": stderr,
    }


# --- tool definitions ---


def date_time() -> str:
    return datetime.now().astimezone().strftime("%A, %d %B %Y, %H:%M (UTC%z)")


register(Tool(
    name="get_date_time",
    description="Get the current date and time.",
    risk=Risk.SAFE,
    for_model=True,
    run=lambda _args: date_time(),
    status="Checking the time…",
    label=lambda _argument: "Check the date and time",
    cannot="know the current date or time",
))

# Not offered to the model: only a client can name it directly.
register(Tool(
    name="shell",
    description="Run one built-in command.",
    parameters={"command": "The command line"},
    main="command",
    risk=Risk.SAFE,
    direct=True,
    run=lambda args: run_shell(args["command"]),
    failure=lambda result: result["stderr"].strip() if result["returncode"] else None,
    label=lambda command: f"Run “{command}”",
))
