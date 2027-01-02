"""What a tool is, and the list of tools Kora has.

A tool is defined once, next to its code, by calling register(Tool(...)). The
agent, the HTTP routes and the chat window read everything from that definition
and contain nothing about any particular tool.

The model only ever requests a tool. The risk level is set here in code, and
decides whether the user must click Yes first.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Risk(Enum):
    SAFE = "safe"  # only looks at things, so it runs straight away
    ASK = "ask"  # opens, adds or changes something, so the user must click Yes


@dataclass(frozen=True)
class Prepared:
    """A request that passed its checks and can be shown to the user."""

    args: dict[str, Any]  # what run() gets if the user approves
    argument: str  # short description of the target. Shown and logged
    content: str = ""  # longer text to show. Never logged


@dataclass(frozen=True)
class Outcome:
    """What to say once the user has decided."""

    reply: str
    for_model: str  # so the model knows what really happened
    display: str = ""  # friendlier reply for the chat window, if different
    argument: str = ""  # what to log, if different from what was shown


@dataclass(frozen=True, kw_only=True)
class Ask:
    """The approval step of a Risk.ASK tool."""

    # Checks the model's arguments, and raises ValueError or OSError to refuse.
    # run() must check again, because things can change before the user decides.
    prepare: Callable[[dict], Prepared]
    question: Callable[[list[str]], str]  # gets the argument of every request
    yes_label: Callable[[str], str]
    waiting: str  # tells the model that nothing has happened yet
    never_claim: str  # completes "Never claim ..." in the system prompt
    done: Callable[[str, Any], Outcome]  # gets the argument and run()'s result
    refused: Callable[[str], Outcome]
    once: bool = False  # ignore a repeated request for the same argument


def _no_failure(_result: Any) -> str | None:
    return None


@dataclass(frozen=True, kw_only=True)
class Tool:
    name: str
    description: str
    risk: Risk
    # Does the work. Raises ValueError, OSError or RuntimeError if it can't.
    run: Callable[[dict], Any]
    label: Callable[[str], str]  # describes a log entry, given its argument

    # Name -> description. A function if it depends on settings.
    parameters: dict[str, str] | Callable[[], dict[str, str]] = field(default_factory=dict)
    # The one parameter that may be logged. It also receives the "argument" of
    # a direct action.
    main: str = ""

    for_model: bool = False  # the model may request it
    direct: bool = False  # a client may name it in POST /chat

    to_model: Callable[[Any], str] = str  # turns the result into text for the model
    failure: Callable[[Any], str | None] = _no_failure  # the reason, if a result means failure
    status: str = ""  # shown while it runs
    cannot: str = ""  # completes "You cannot ..." for models without tools
    ask: Ask | None = None  # required for Risk.ASK

    def definition(self) -> dict:
        """The tool in the format the model expects."""
        params = self.parameters() if callable(self.parameters) else self.parameters
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": {
                        name: {"type": "string", "description": text}
                        for name, text in params.items()
                    },
                    "required": list(params),
                },
            },
        }


_tools: dict[str, Tool] = {}


def register(tool: Tool) -> None:
    """Add a tool. Refuses definitions that could skip the approval step."""
    if tool.name in _tools:
        raise ValueError(f"tool defined twice: {tool.name}")
    if not isinstance(tool.risk, Risk):
        raise ValueError(f"{tool.name}: risk must be a Risk")
    if (tool.risk is Risk.ASK) != (tool.ask is not None):
        raise ValueError(f"{tool.name}: Risk.ASK and ask= must be used together")
    if tool.direct and not tool.main:
        raise ValueError(f"{tool.name}: a direct action needs main=")
    _tools[tool.name] = tool


def get(name: str) -> Tool | None:
    return _tools.get(name)


def for_model() -> list[Tool]:
    """Tools the model may request."""
    return [tool for tool in _tools.values() if tool.for_model]


def label(name: str, argument: str) -> str:
    """Describe a logged action. The log may name tools that don't exist."""
    tool = get(name)
    return tool.label(argument) if tool else f"{name} {argument}".strip()
