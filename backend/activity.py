"""Activity log: which actions Kora was asked to do, and what happened.

One JSON object per line in LOG_DIR/activity.jsonl. Chat messages, replies and
file contents are never written here.
"""

import json
import sys
import threading
from datetime import datetime
from pathlib import Path

from backend.applog import folder, log

MAX_BYTES = 1_000_000  # then the file becomes activity.1.jsonl, replacing the last one
MAX_TEXT = 300

_lock = threading.Lock()


def _files() -> tuple[Path, Path]:
    """The current log file and the previous one."""
    return folder() / "activity.jsonl", folder() / "activity.1.jsonl"


def record(source: str, action: str, argument: str, outcome: str, detail: str = "") -> None:
    """Add one entry. A logging problem never stops the action itself.

    source: "assistant" (the LLM asked) or "api" (a client asked directly)
    outcome: "asked", "done", "failed" or "refused"
    """
    entry = {
        "time": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": source,
        "action": action[:MAX_TEXT],
        "argument": argument[:MAX_TEXT],
        "outcome": outcome,
        "detail": detail[:MAX_TEXT],
    }
    # %r keeps every entry on one line.
    log.info(
        "action %s %r: %s %r", entry["action"], entry["argument"], outcome, entry["detail"]
    )
    current, previous = _files()
    try:
        with _lock:
            current.parent.mkdir(parents=True, exist_ok=True)
            if current.exists() and current.stat().st_size >= MAX_BYTES:
                current.replace(previous)
            with current.open("a", encoding="utf-8") as file:
                file.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError as exc:
        print(f"could not write the activity log: {exc}", file=sys.stderr)


def recent(limit: int) -> list[dict]:
    """The latest entries, newest first."""
    entries: list[dict] = []
    with _lock:
        for path in _files():
            if len(entries) >= limit or not path.exists():
                continue
            for line in reversed(path.read_text(encoding="utf-8", errors="replace").splitlines()):
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue  # for example, half a line after a crash
                if isinstance(entry, dict):
                    entries.append(entry)
    return entries[:limit]
