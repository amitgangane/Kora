"""Conversation memory: the recent turns of each chat.

Kept in memory only. Nothing is written to disk, and a restart forgets it all.
"""

import secrets
import threading
from collections import OrderedDict
from dataclasses import dataclass, field

MAX_CONVERSATIONS = 50
# Local models have a small context window (Ollama often uses 4096 tokens), so
# only the newest turns that fit are kept.
MAX_TURNS = 10
MAX_CHARS = 4000


@dataclass(frozen=True)
class Turn:
    """One exchange, from the user's message to the final answer.

    `provider` records who answered, so that turns answered on this computer
    are never sent to a cloud provider later.
    """

    provider: str
    messages: list[dict]

    def size(self) -> int:
        total = 0
        for message in self.messages:
            total += len(message.get("content") or "")
            for call in message.get("tool_calls", []):
                total += len(call["function"]["name"]) + len(call["function"]["arguments"])
        return total


@dataclass
class Conversation:
    id: str = field(default_factory=lambda: secrets.token_urlsafe(16))
    turns: list[Turn] = field(default_factory=list)


_conversations: OrderedDict[str, Conversation] = OrderedDict()
_lock = threading.Lock()


def history(conversation_id: str | None) -> tuple[str, list[Turn]]:
    """Return (id, turns). An unknown id gets a new, empty conversation."""
    with _lock:
        conversation = _conversations.get(conversation_id) if conversation_id else None
        if conversation is None:
            conversation = Conversation()
            _conversations[conversation.id] = conversation
        _conversations.move_to_end(conversation.id)
        while len(_conversations) > MAX_CONVERSATIONS:
            _conversations.popitem(last=False)  # least recently used
        return conversation.id, list(conversation.turns)


def remember(conversation_id: str, turn: Turn) -> None:
    """Add a turn and drop the oldest ones that no longer fit."""
    with _lock:
        conversation = _conversations.get(conversation_id)
        if conversation is None:
            return
        turns = [*conversation.turns, turn][-MAX_TURNS:]
        while turns and sum(t.size() for t in turns) > MAX_CHARS:
            turns.pop(0)
        conversation.turns = turns
