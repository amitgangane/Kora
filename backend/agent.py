"""LLM client and chat logic.

Supports a local Ollama model and any OpenAI-compatible cloud API.
LLM_PROVIDER picks which one to use:

- "ollama" (default): local model only.
- "api": cloud API only.
- "auto": try Ollama first; if it is unreachable or the model is not
  pulled, fall back to the cloud API.

The local model may also request a few actions. Harmless ones run right away;
opening an app only creates an approval for the user to accept or refuse. The
cloud API gets no actions, so nothing about local files is sent to it.
"""

import json
import os
from dataclasses import dataclass, field
from datetime import datetime

import httpx
from openai import (
    APIConnectionError,
    APITimeoutError,
    BadRequestError,
    NotFoundError,
    OpenAI,
)

from backend import approvals
from backend.approvals import PendingAction
from backend.memory import Turn
from backend.tools import allowed_apps, check_app, list_files

DEFAULT_TIMEOUT_SECONDS = 120.0
CONNECT_TIMEOUT_SECONDS = 5.0

SYSTEM_PROMPT = "You are Kora, a desktop assistant on the user's own computer."
TOOLS_PROMPT = (
    " Use a tool only when the request needs one of them. Otherwise answer directly."
    " If no tool can do what is asked, say so. Never claim an app was opened:"
    " the user has to approve it first."
    " Earlier tool results may be out of date, so call the tool again when asked again."
)
NO_TOOLS_PROMPT = (
    " You can only chat. You cannot open apps, see files, or know the current date or time."
    " If asked for any of these, say you cannot do it. Never pretend that you did."
)

# Model calls per message. The last one gets no tools, so it has to answer.
MAX_ROUNDS = 3
# Local models have a small context window, so long listings are cut.
MAX_TOOL_CHARS = 2000

VALID_PROVIDERS = {"ollama", "api", "auto"}


class LLMUnavailableError(RuntimeError):
    """No configured LLM provider could answer the request."""


@dataclass(frozen=True)
class AgentReply:
    reply: str
    approvals: list[PendingAction] = field(default_factory=list)
    turn: Turn | None = None  # what to remember about this exchange


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str
    api_key: str
    model: str
    max_retries: int = 2


def _ollama_provider() -> Provider:
    return Provider(
        name="ollama",
        base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/") + "/v1",
        api_key="ollama",
        model=os.getenv("MODEL", "gemma3:4b"),
        # Fail fast so "auto" mode can fall back without waiting on retries.
        max_retries=0,
    )


def _api_provider() -> Provider:
    api_key = os.getenv("LLM_API_KEY")
    model = os.getenv("LLM_API_MODEL")
    if not api_key or not model:
        raise LLMUnavailableError(
            "cloud API not configured: set LLM_API_KEY and LLM_API_MODEL"
        )
    return Provider(
        name="api",
        base_url=os.getenv("LLM_API_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
        api_key=api_key,
        model=model,
    )


def get_providers() -> list[Provider]:
    """Return the providers to try, in order."""
    mode = (os.getenv("LLM_PROVIDER") or "ollama").strip().lower()
    if mode not in VALID_PROVIDERS:
        raise LLMUnavailableError(
            f"invalid LLM_PROVIDER: {mode}. Use one of: {', '.join(sorted(VALID_PROVIDERS))}"
        )
    if mode == "ollama":
        return [_ollama_provider()]
    if mode == "api":
        return [_api_provider()]

    # auto: local first, cloud as fallback when it is configured.
    providers = [_ollama_provider()]
    try:
        providers.append(_api_provider())
    except LLMUnavailableError:
        pass
    return providers


def get_timeout() -> httpx.Timeout:
    """Per-attempt limit on waiting for the model (LLM_TIMEOUT, in seconds)."""
    raw = os.getenv("LLM_TIMEOUT") or DEFAULT_TIMEOUT_SECONDS
    try:
        seconds = float(raw)
    except ValueError:
        seconds = 0.0
    if not 0 < seconds < float("inf"):
        raise LLMUnavailableError(f"invalid LLM_TIMEOUT: {raw}. Use a number of seconds above 0")
    return httpx.Timeout(seconds, connect=min(seconds, CONNECT_TIMEOUT_SECONDS))


def get_client(provider: Provider) -> OpenAI:
    return OpenAI(
        base_url=provider.base_url,
        api_key=provider.api_key,
        max_retries=provider.max_retries,
        timeout=get_timeout(),
    )


def _tool(name: str, description: str, **params: str) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": {k: {"type": "string", "description": v} for k, v in params.items()},
                "required": list(params),
            },
        },
    }


def tool_definitions() -> list[dict]:
    """Actions the local model may request."""
    return [
        _tool("open_app", "Open a desktop application.",
              app_name=f"Executable name, one of: {', '.join(sorted(allowed_apps()))}"),
        _tool("list_files", "List the files in a folder.",
              path="Folder relative to the files folder. Use . for the folder itself"),
        _tool("get_date_time", "Get the current date and time."),
    ]


def _run_tool(
    name: str, arguments: str, pending: list[PendingAction], tool_message: dict
) -> str:
    """Handle one tool call and return the text the model sees."""
    try:
        args = json.loads(arguments or "{}")
        if not isinstance(args, dict):
            raise ValueError("arguments must be an object")
        if name == "open_app":
            app = check_app(str(args.get("app_name", "")))
            if app.lower() in {item.argument.lower() for item in pending}:
                return "Already waiting for the user's approval."
            pending.append(approvals.add("open_app", app, tool_message))
            return "Waiting for the user's approval. The app is not open yet."
        if name == "list_files":
            listing = list_files(str(args.get("path", "."))) or "(empty folder)"
            if len(listing) > MAX_TOOL_CHARS:
                listing = listing[:MAX_TOOL_CHARS] + "\n(list cut short)"
            return listing
        if name == "get_date_time":
            return datetime.now().astimezone().strftime("%A, %d %B %Y, %H:%M (UTC%z)")
        raise ValueError(f"unknown tool: {name}")
    except (OSError, ValueError, RuntimeError) as exc:
        return f"Error: {exc}"


def _approval_question(pending: list[PendingAction]) -> str:
    return f"Open {' and '.join(item.argument for item in pending)}?"


def _past_messages(turns: list[Turn], provider: Provider, use_tools: bool) -> list[dict]:
    """Earlier messages this provider may see, oldest first."""
    if provider.name != "ollama":
        # Never send turns that were answered on this computer to the cloud.
        turns = [turn for turn in turns if turn.provider == provider.name]
    messages = []
    for turn in turns:
        if use_tools:
            messages.extend(turn.messages)
            continue
        # Without tools, keep only the question and the final answer.
        last = turn.messages[-1]
        if last["role"] == "assistant" and last["content"]:
            messages.extend([turn.messages[0], last])
    return messages


def _complete(provider: Provider, message: str, turns: list[Turn]) -> AgentReply:
    client = get_client(provider)
    use_tools = provider.name == "ollama"
    # Messages of this exchange. They are remembered once it is answered.
    new: list[dict] = [{"role": "user", "content": message}]

    def build() -> list[dict]:
        prompt = SYSTEM_PROMPT + (TOOLS_PROMPT if use_tools else NO_TOOLS_PROMPT)
        return [
            {"role": "system", "content": prompt},
            *_past_messages(turns, provider, use_tools),
            *new,
        ]

    pending: list[PendingAction] = []

    for remaining in reversed(range(MAX_ROUNDS)):
        extra = {"tools": tool_definitions()} if use_tools and remaining else {}
        try:
            response = client.chat.completions.create(
                model=provider.model, messages=build(), **extra
            )
        except BadRequestError as exc:
            if not extra or "does not support tools" not in str(exc):
                raise
            # A model without tool support can still chat.
            use_tools = False
            response = client.chat.completions.create(model=provider.model, messages=build())

        answer = response.choices[0].message
        calls = answer.tool_calls if use_tools and remaining else None
        if not calls:
            break

        new.append({
            "role": "assistant",
            "content": answer.content or "",
            "tool_calls": [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.function.name, "arguments": call.function.arguments},
                }
                for call in calls
            ],
        })
        waiting = len(pending)
        for call in calls:
            result = {"role": "tool", "tool_call_id": call.id, "content": ""}
            result["content"] = _run_tool(
                call.function.name, call.function.arguments, pending, result
            )
            new.append(result)
        # Only approvals were requested: ask the user now, without another
        # slow model call.
        if len(pending) - waiting == len(calls):
            return AgentReply(_approval_question(pending), pending, Turn(provider.name, new))

    reply = answer.content or ""
    new.append({"role": "assistant", "content": reply})
    if pending:
        reply = f"{reply}\n\n{_approval_question(pending)}".strip()
    return AgentReply(reply, pending, Turn(provider.name, new))


def chat(message: str, turns: list[Turn] | None = None) -> AgentReply:
    """Answer a message, given the earlier turns of the conversation."""
    providers = get_providers()
    failures: list[str] = []

    for provider in providers:
        try:
            return _complete(provider, message, turns or [])
        except (APIConnectionError, NotFoundError) as exc:
            # APITimeoutError is a connection error too. If we did connect, the
            # model is just slow: don't resend the message to another provider.
            if isinstance(exc, APITimeoutError) and not isinstance(
                exc.__cause__, httpx.ConnectTimeout
            ):
                raise
            # Unreachable server or missing model: try the next provider.
            failures.append(f"{provider.name}: {exc}")

    raise LLMUnavailableError("no LLM provider available (" + "; ".join(failures) + ")")
