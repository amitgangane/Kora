"""What every model looks like to Kora, and what can go wrong with one."""

from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from typing import Protocol


class LLMError(Exception):
    """The provider returned an error."""


class LLMUnavailableError(LLMError):
    """No configured LLM provider could answer the request."""


class LLMUnreachableError(LLMError):
    """The provider can't be reached or doesn't have the model. Another one may work."""


class LLMTimeoutError(LLMError):
    """The provider was reached, but the model took too long."""


class ToolsNotSupportedError(LLMError):
    """The model can only chat."""


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str
    api_key: str = field(repr=False)
    model: str
    max_retries: int = 2
    timeout: float = 120.0  # seconds to wait for the model, per attempt


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON, as the model wrote it


@dataclass(frozen=True)
class Piece:
    """Part of a reply that is being written. Empty while the model thinks."""

    text: str = ""


@dataclass(frozen=True)
class Answer:
    """The whole reply. Always the last item."""

    text: str
    calls: list[ToolCall] = field(default_factory=list)


class Model(Protocol):
    def reply(
        self, messages: list[dict], tools: list[dict], stream: bool
    ) -> AsyncGenerator[Piece | Answer, None]:
        """Ask the model once. Yields Pieces if streaming, then one Answer.

        Cancelling the task or closing the generator must stop the model.
        Raises only LLMError and its subclasses.
        """
        ...

    async def close(self) -> None:
        """Release the connection."""
        ...
