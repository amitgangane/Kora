"""Actions the LLM asked for that must wait for the user's yes or no.

Kept in memory: a restart clears them, and the server must run as one process.
"""

import secrets
import threading
import time
from dataclasses import dataclass, field

TTL_SECONDS = 300
MAX_PENDING = 100


@dataclass(frozen=True)
class PendingAction:
    action: str
    argument: str
    content: str = ""  # longer text to show, such as a note
    # The tool message in the conversation, updated with the user's decision so
    # the model knows later whether the action happened.
    tool_message: dict = field(default_factory=dict, repr=False, compare=False)
    # What the tool gets if the user approves.
    args: dict = field(default_factory=dict, repr=False, compare=False)
    id: str = field(default_factory=lambda: secrets.token_urlsafe(16))
    expires_at: float = field(default_factory=lambda: time.monotonic() + TTL_SECONDS)


_pending: dict[str, PendingAction] = {}
_lock = threading.Lock()


def add(
    action: str,
    argument: str,
    tool_message: dict | None = None,
    content: str = "",
    args: dict | None = None,
) -> PendingAction:
    """Store an action until the user decides. Nothing is executed here."""
    item = PendingAction(
        action, argument, content, {} if tool_message is None else tool_message, args or {}
    )
    with _lock:
        now = time.monotonic()
        for key in [k for k, v in _pending.items() if v.expires_at <= now]:
            del _pending[key]
        while len(_pending) >= MAX_PENDING:
            del _pending[next(iter(_pending))]  # oldest first
        _pending[item.id] = item
    return item


def take(approval_id: str) -> PendingAction | None:
    """Remove and return a pending action, so each can be used only once."""
    with _lock:
        item = _pending.pop(approval_id, None)
    if item is None or item.expires_at <= time.monotonic():
        return None
    return item
