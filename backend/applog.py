"""Kora's running log: starts, stops, reply times, actions and errors.

A plain text file, LOG_DIR/kora.log, for finding out what went wrong. Chat
messages, replies, note text and keys are never written to it on purpose.
"""

import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

MAX_BYTES = 1_000_000  # then the file becomes kora.log.1, replacing the last one

log = logging.getLogger("kora")
# Uvicorn reports crashes here, with the traceback.
_server_log = logging.getLogger("uvicorn.error")


def folder() -> Path:
    default = Path(__file__).resolve().parent.parent / "logs"
    return Path(os.environ.get("LOG_DIR") or default).expanduser()


def start() -> logging.Handler | None:
    """Open the log file. If that fails, Kora runs without it."""
    try:
        folder().mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            folder() / "kora.log", maxBytes=MAX_BYTES, backupCount=1, encoding="utf-8"
        )
    except OSError as exc:
        print(f"could not open the log file: {exc}", file=sys.stderr)
        return None
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.setLevel(logging.INFO)
    log.addHandler(handler)
    _server_log.addHandler(handler)
    log.info(
        "Kora started: provider=%s model=%s files=%s",
        os.getenv("LLM_PROVIDER", "ollama"),
        os.getenv("MODEL", "gemma3:4b"),
        os.getenv("FILES_ROOT") or "(default)",
    )
    return handler


def stop(handler: logging.Handler | None) -> None:
    if handler is None:
        return
    log.info("Kora stopped")
    log.removeHandler(handler)
    _server_log.removeHandler(handler)
    handler.close()
