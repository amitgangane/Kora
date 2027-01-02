"""Reading, listing and finding files, confined to FILES_ROOT."""

import fnmatch
import os
import re
import time
from datetime import datetime
from pathlib import Path

from backend.tools.registry import Risk, Tool, register

MAX_READ_CHARS = 100_000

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


def read_file(file_path: str, max_chars: int = MAX_READ_CHARS) -> str:
    path = safe_path(file_path)
    if not path.is_file():
        raise FileNotFoundError(f"file not found: {file_path}")
    # Read only what is returned, so a huge file is never loaded into memory.
    with path.open(encoding="utf-8") as file:
        return file.read(max_chars)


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


# --- tool definitions ---

# Local models have a small context window, so long listings are cut.
MAX_LISTING_CHARS = 2000


def _listing_for_model(listing: str) -> str:
    if len(listing) > MAX_LISTING_CHARS:
        return listing[:MAX_LISTING_CHARS] + "\n(list cut short)"
    return listing or "(empty folder)"


def _found_for_model(result: tuple[list[str], bool]) -> str:
    found, complete = result
    lines = found or ["No files found."]
    if not complete:
        lines = [*lines, "(search stopped early, there may be more)"]
    return "\n".join(lines)


register(Tool(
    name="list_files",
    description="List the files in a folder.",
    parameters={"path": "Folder relative to the files folder. Use . for the folder itself"},
    main="path",
    risk=Risk.SAFE,
    for_model=True,
    run=lambda args: list_files(str(args.get("path", "."))),
    to_model=_listing_for_model,
    status="Looking at your files…",
    label=lambda path: (
        "List your files" if path in {".", "/", ""} else f"List files in {path}"
    ),
    cannot="see files",
))

register(Tool(
    name="find_files",
    description="Find files by name, in all folders.",
    parameters={"name": "Part of the file name, or a pattern such as *.pdf"},
    main="name",
    risk=Risk.SAFE,
    for_model=True,
    run=lambda args: find_files(str(args.get("name", ""))),
    to_model=_found_for_model,
    status="Searching your files…",
    label=lambda name: f"Find “{name}”",
))

# Not offered to the model: reading documents is planned for later.
register(Tool(
    name="read_file",
    description="Read a text file.",
    parameters={"path": "File relative to the files folder"},
    main="path",
    risk=Risk.SAFE,
    direct=True,
    run=lambda args: read_file(args["path"]),
    label=lambda path: f"Read {path}",
))
