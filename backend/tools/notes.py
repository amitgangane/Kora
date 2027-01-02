"""Saving notes as new text files. Existing files are never changed."""

import re
from pathlib import Path, PurePosixPath

from backend.tools.files import files_root, safe_path
from backend.tools.registry import Ask, Outcome, Prepared, Risk, Tool, register

NOTES_FOLDER = "Notes"
MAX_NOTE_CHARS = 10_000
# Names Windows reserves for devices, with or without an extension.
_RESERVED_NAMES = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)(\..*)?$", re.IGNORECASE)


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


# --- tool definition ---


def _prepare(args: dict) -> Prepared:
    text = str(args.get("text", ""))
    path = check_note(str(args.get("title", "")), text)
    # Save under the name the user was shown, not the title the model wrote.
    title = PurePosixPath(path).stem
    return Prepared(args={"title": title, "text": text}, argument=path, content=text)


def _done(_path: str, result: dict) -> Outcome:
    path = result["path"]  # differs from the one shown if that name was taken meanwhile
    return Outcome(
        reply=f"Saved as {path}.", for_model=f"The note was saved as {path}.", argument=path
    )


register(Tool(
    name="create_note",
    description="Save a new note as a text file.",
    parameters={
        "title": "Short title, used as the file name",
        "text": "The full text of the note",
    },
    main="title",  # the text must stay out of the logs
    risk=Risk.ASK,
    for_model=True,
    run=lambda args: {"path": create_note(args["title"], args["text"])},
    label=lambda path: f"Save note {path}",
    ask=Ask(
        prepare=_prepare,
        question=lambda paths: "\n".join(f"Save this note as {path}?" for path in paths),
        yes_label=lambda _path: "Yes, save it",
        waiting="The note is not saved yet.",
        never_claim="a note was saved",
        done=_done,
        refused=lambda _path: Outcome(
            reply="OK, I didn't save the note.", for_model="The note was not saved."
        ),
    ),
))
