"""Small, local OS integrations used by the assistant.

Importing a module here is what makes its tools available. The order is the
order in which the model sees them.
"""

from backend.tools.apps import allowed_apps, check_app, open_app
from backend.tools.files import (
    MAX_FOUND,
    files_root,
    find_files,
    list_files,
    read_file,
    safe_path,
)
from backend.tools.notes import MAX_NOTE_CHARS, check_note, create_note
from backend.tools.system import SHELL_ALLOW_LIST, run_shell

__all__ = [
    "MAX_FOUND",
    "MAX_NOTE_CHARS",
    "SHELL_ALLOW_LIST",
    "allowed_apps",
    "check_app",
    "check_note",
    "create_note",
    "files_root",
    "find_files",
    "list_files",
    "open_app",
    "read_file",
    "run_shell",
    "safe_path",
]
