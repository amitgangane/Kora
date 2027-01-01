"""Small, local OS integrations used by the assistant."""

import fnmatch
import getpass
import os
import platform
import re
import shutil
import socket
import subprocess
import time
from datetime import datetime
from pathlib import Path

# Shell metacharacters that could chain or redirect commands.
_UNSAFE_PATTERN = re.compile(r"[&|;<>`$(){}!\"\']")

# run_shell is stricter: it has no quoting, globbing or variable expansion, so
# those characters are refused instead of being silently taken literally.
_SHELL_UNSAFE_PATTERN = re.compile(r"[&|;<>`$(){}!\"'%^*?\[\]~\r\n]")

# Apps open_app may launch when ALLOWED_APPS is not set.
DEFAULT_ALLOWED_APPS = {
    "Windows": {"notepad", "calc", "mspaint", "explorer"},
    "Darwin": {"calculator", "textedit", "safari"},
    "Linux": {"firefox", "gedit", "gnome-calculator"},
}

MAX_READ_CHARS = 100_000

NOTES_FOLDER = "Notes"
MAX_NOTE_CHARS = 10_000
# Names Windows reserves for devices, with or without an extension.
_RESERVED_NAMES = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)(\..*)?$", re.IGNORECASE)

MAX_FOUND = 20
MAX_SEARCH_SECONDS = 5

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


def allowed_apps() -> set[str]:
    """Lower-cased app names open_app may launch (ALLOWED_APPS, comma-separated)."""
    configured = {
        name.strip().lower()
        for name in (os.getenv("ALLOWED_APPS") or "").split(",")
        if name.strip()
    }
    return configured or DEFAULT_ALLOWED_APPS.get(platform.system(), set())


def check_app(app_name: str) -> str:
    """Return the cleaned app name, or raise if open_app would refuse it."""
    app_name = app_name.strip()
    if not app_name:
        raise ValueError("App name cannot be empty")

    if _UNSAFE_PATTERN.search(app_name):
        raise ValueError(f"App name contains unsafe characters: {app_name}")

    allowed = allowed_apps()
    if app_name.lower() not in allowed:
        raise PermissionError(
            f"app not allowed: {app_name}. Permitted: {', '.join(sorted(allowed))}. "
            "Set ALLOWED_APPS to change this."
        )
    return app_name


def open_app(app_name: str) -> dict[str, str]:
    """Launch an allowed app. Raises if it is refused, missing or fails to start."""
    app_name = check_app(app_name)
    system = platform.system()

    if system == "Windows":
        # Verify the app exists before launching via cmd.
        resolved = shutil.which(app_name)
        if resolved is None:
            raise FileNotFoundError(f"app not found: {app_name}")
        command = ["cmd", "/c", "start", "", resolved]

    elif system == "Darwin":
        command = ["open", "-a", app_name]

    elif system == "Linux":
        command = [app_name]

    else:
        raise OSError("Unsupported operating system")

    subprocess.Popen(
        command,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return {"app": app_name, "status": "launch_requested"}


def read_file(file_path: str, max_chars: int = MAX_READ_CHARS) -> str:
    path = safe_path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"file not found: {file_path}")
    # Read only what is returned, so a huge file is never loaded into memory.
    with path.open(encoding="utf-8") as file:
        return file.read(max_chars)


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


def _list_entry(entry: Path, long: bool) -> str:
    if not long:
        return entry.name
    info = entry.lstat()
    kind = "d" if entry.is_dir() else "-"
    modified = datetime.fromtimestamp(info.st_mtime).strftime("%Y-%m-%d %H:%M")
    return f"{kind} {info.st_size:>12} {modified} {entry.name}"


def _ls(name: str, args: list[str]) -> str:
    show_hidden = long = False
    targets: list[str] = []
    for arg in args:
        # Only these exact flags are recognised. Anything else is a path and
        # gets checked, including arguments that start with "/".
        if name == "dir" and arg.lower() in {"/a", "/b"}:
            show_hidden = show_hidden or arg.lower() == "/a"
        elif re.fullmatch(r"-[al1]+", arg):
            show_hidden = show_hidden or "a" in arg
            long = long or "l" in arg
        elif arg.startswith("-"):
            raise ValueError(f"unsupported option for {name}: {arg}")
        else:
            targets.append(arg)

    paths = [(target, safe_path(target)) for target in targets or ["."]]
    sections = []
    for target, path in paths:
        if path.is_dir():
            entries = sorted(path.iterdir(), key=lambda entry: entry.name.lower())
            if not show_hidden:
                entries = [entry for entry in entries if not entry.name.startswith(".")]
        elif path.exists():
            entries = [path]
        else:
            raise FileNotFoundError(f"file not found: {target}")
        listing = "".join(_list_entry(entry, long) + "\n" for entry in entries)
        sections.append(f"{target}:\n{listing}" if len(paths) > 1 else listing)
    return "\n".join(sections)


def list_files(path: str = ".") -> str:
    """List a folder inside FILES_ROOT, without hidden files."""
    folder = path.strip()
    # Models often write "/" for the top folder.
    return _ls("ls", ["." if folder in {"", "/"} else folder])


def _is_hidden(name: str) -> bool:
    return name.startswith(".") or name.lower() in _BLOCKED_DIRS


def find_files(name: str) -> tuple[list[str], bool]:
    """Search FILES_ROOT by file name.

    Matches names containing every word of `name`, or a pattern such as *.pdf.
    Returns the paths and whether the search was complete. Hidden files and
    folders are skipped, and links to other folders are not followed.
    """
    query = name.strip().lower()
    if not query:
        raise ValueError("file name cannot be empty")
    is_pattern = "*" in query or "?" in query
    words = query.split()

    root = files_root()
    deadline = time.monotonic() + MAX_SEARCH_SECONDS
    found: list[str] = []
    for folder, subfolders, files in os.walk(root):
        subfolders[:] = sorted(s for s in subfolders if not _is_hidden(s))
        for file in sorted(files):
            lowered = file.lower()
            if is_pattern:
                matches = fnmatch.fnmatchcase(lowered, query)
            else:
                matches = all(word in lowered for word in words)
            if matches and not _is_hidden(file):
                if len(found) == MAX_FOUND:
                    return found, False
                found.append((Path(folder) / file).relative_to(root).as_posix())
        if time.monotonic() > deadline:
            return found, False
    return found, True


def _note_paths(title: str):
    """Possible paths for a note, best first: Title.txt, Title (2).txt, ..."""
    # Drop characters that are not allowed in file names or could form a path.
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]+', " ", title)
    name = " ".join(name.split())[:60].strip(" .")
    if not name:
        raise ValueError("the note needs a title")
    if _RESERVED_NAMES.match(name):
        name = f"Note {name}"
    for number in range(1, 100):
        suffix = f" ({number})" if number > 1 else ""
        yield safe_path(f"{NOTES_FOLDER}/{name}{suffix}.txt")
    raise ValueError(f"too many notes are called {name}")


def _relative(path: Path) -> str:
    return path.relative_to(files_root()).as_posix()


def check_note(title: str, text: str) -> str:
    """Return the path a note would get, or raise if create_note would refuse it."""
    if not text.strip():
        raise ValueError("the note is empty")
    if len(text) > MAX_NOTE_CHARS:
        raise ValueError(f"the note is longer than {MAX_NOTE_CHARS} characters")
    return next(_relative(path) for path in _note_paths(title) if not path.exists())


def create_note(title: str, text: str) -> str:
    """Save a new text file in the Notes folder and return its path."""
    check_note(title, text)
    for path in _note_paths(title):
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            # "x" fails if the file exists, so a note is never overwritten.
            with path.open("x", encoding="utf-8") as file:
                file.write(text.rstrip() + "\n")
        except FileExistsError:
            continue
        return _relative(path)
    raise ValueError("could not find a free name for the note")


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
