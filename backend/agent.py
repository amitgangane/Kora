"""The chat logic: prompts, the tool loop and the local-to-cloud fallback.

The local model may request tools. Safe ones run right away; the others only
create an approval for the user to accept or refuse. The cloud API gets no
tools, so nothing about local files is sent to it.

Everything is async, so cancelling the task stops the model at once. Nothing
here is about a particular tool (see backend/tools/registry.py) or a particular
provider (see backend/llm/).
"""

import asyncio
import json
from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import dataclass, field

from backend import activity, approvals
from backend.applog import log
from backend.approvals import PendingAction
from backend.llm import (
    Answer,
    LLMUnavailableError,
    LLMUnreachableError,
    Model,
    Provider,
    ToolsNotSupportedError,
    get_providers,
    open_model,
)
from backend.memory import Turn
from backend.tools import registry
from backend.tools.registry import Risk

SYSTEM_PROMPT = "You are Kora, a desktop assistant on the user's own computer."

# Model calls per message. The last one gets no tools, so it has to answer.
MAX_ROUNDS = 3

@dataclass(frozen=True)
class AgentReply:
    reply: str
    approvals: list[PendingAction] = field(default_factory=list)
    turn: Turn | None = None  # what to remember about this exchange


@dataclass(frozen=True)
class Event:
    """Progress while a reply is being written.

    kind is one of:
    - "text": the next piece of the reply
    - "status": what Kora is doing, to show while waiting
    - "reset": drop the text so far, because a new answer is starting
    - "thinking": nothing to show, but the model is working
    """

    kind: str
    text: str = ""


def tools_prompt() -> str:
    """Added to the system prompt for a model that gets tools."""
    claims = " or ".join(tool.ask.never_claim for tool in registry.for_model() if tool.ask)
    never = f" Never claim {claims}: the user has to approve it first." if claims else ""
    return (
        " Use a tool only when the request needs one of them. Otherwise answer directly."
        f" If no tool can do what is asked, say so.{never}"
        " Earlier tool results may be out of date, so call the tool again when asked again."
    )


def no_tools_prompt() -> str:
    """Added to the system prompt for a model that can only chat."""
    *most, last = [tool.cannot for tool in registry.for_model() if tool.cannot] or ["use tools"]
    cannot = f"{', '.join(most)}, or {last}" if most else last
    return (
        f" You can only chat. You cannot {cannot}."
        " If asked for any of these, say you cannot do it. Never pretend that you did."
    )


def tool_definitions() -> list[dict]:
    """Tools the local model may request."""
    return [tool.definition() for tool in registry.for_model()]


def _run_tool(
    name: str, arguments: str, pending: list[PendingAction], tool_message: dict
) -> str:
    """Handle one tool call and return the text the model sees."""
    tool = registry.get(name)
    argument = ""
    try:
        args = json.loads(arguments or "{}")
        if not isinstance(args, dict):
            raise ValueError("arguments must be an object")
        if tool is None or not tool.for_model:
            raise ValueError(f"unknown tool: {name}")
        # Only the main argument is logged. Others may hold private text.
        argument = str(args.get(tool.main, ""))
        if tool.risk is not Risk.SAFE:
            return _request_approval(tool, args, pending, tool_message)
        result = tool.to_model(tool.run(args))
        activity.record("assistant", name, argument, "done")
        return result
    except (OSError, ValueError, RuntimeError) as exc:
        activity.record("assistant", name, argument, "failed", str(exc))
        return f"Error: {exc}"


def _request_approval(
    tool: registry.Tool, args: dict, pending: list[PendingAction], tool_message: dict
) -> str:
    """Check the request and leave it for the user to decide. Runs nothing."""
    item = tool.ask.prepare(args)
    if tool.ask.once and item.argument.lower() in {
        p.argument.lower() for p in pending if p.action == tool.name
    }:
        return "Already waiting for the user's approval."
    pending.append(
        approvals.add(tool.name, item.argument, tool_message, item.content, item.args)
    )
    activity.record("assistant", tool.name, item.argument, "asked")
    return f"Waiting for the user's approval. {tool.ask.waiting}"


def _approval_question(pending: list[PendingAction]) -> str:
    questions = []
    for tool in registry.for_model():
        targets = [item.argument for item in pending if item.action == tool.name]
        if targets:
            questions.append(tool.ask.question(targets))
    return "\n".join(questions)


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


async def _complete(
    provider: Provider, message: str, turns: list[Turn], stream: bool
) -> AsyncGenerator[Event | AgentReply, None]:
    """Get an answer from one provider. Yields Events, then the AgentReply."""
    model = open_model(provider)
    try:
        async with aclosing(_run_loop(model, provider, message, turns, stream)) as items:
            async for item in items:
                yield item
    finally:
        await model.close()


async def _run_loop(
    model: Model, provider: Provider, message: str, turns: list[Turn], stream: bool
) -> AsyncGenerator[Event | AgentReply, None]:
    use_tools = provider.name == "ollama"
    # Messages of this exchange. They are remembered once it is answered.
    new: list[dict] = [{"role": "user", "content": message}]

    def build() -> list[dict]:
        prompt = SYSTEM_PROMPT + (tools_prompt() if use_tools else no_tools_prompt())
        return [
            {"role": "system", "content": prompt},
            *_past_messages(turns, provider, use_tools),
            *new,
        ]

    pending: list[PendingAction] = []

    for remaining in reversed(range(MAX_ROUNDS)):
        answer = Answer("")
        while True:
            tools = tool_definitions() if use_tools and remaining else []
            try:
                async with aclosing(model.reply(build(), tools, stream)) as pieces:
                    async for piece in pieces:
                        if isinstance(piece, Answer):
                            answer = piece
                        elif piece.text:
                            yield Event("text", piece.text)
                        else:
                            yield Event("thinking")
                break
            except ToolsNotSupportedError:
                if not tools:
                    raise
                # A model without tool support can still chat.
                use_tools = False

        text, calls = answer.text, answer.calls
        if not (calls and use_tools and remaining):
            break
        if text:
            yield Event("reset")

        new.append({
            "role": "assistant",
            "content": text,
            "tool_calls": [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": call.arguments},
                }
                for call in calls
            ],
        })
        waiting = len(pending)
        for call in calls:
            tool = registry.get(call.name)
            if tool and tool.for_model and tool.status:
                yield Event("status", tool.status)
            result = {"role": "tool", "tool_call_id": call.id, "content": ""}
            # In a thread, so a slow tool can't hold up other requests.
            result["content"] = await asyncio.to_thread(
                _run_tool, call.name, call.arguments, pending, result
            )
            new.append(result)
        # Only approvals were requested: ask the user now, without another
        # slow model call.
        if len(pending) - waiting == len(calls):
            yield AgentReply(_approval_question(pending), pending, Turn(provider.name, new))
            return

    reply = text
    new.append({"role": "assistant", "content": reply})
    if pending:
        reply = f"{reply}\n\n{_approval_question(pending)}".strip()
    yield AgentReply(reply, pending, Turn(provider.name, new))


async def _answer(
    message: str, turns: list[Turn] | None, stream: bool
) -> AsyncGenerator[Event | AgentReply, None]:
    """Try each provider in order. Yields Events, then the AgentReply."""
    failures: list[str] = []

    for provider in get_providers():
        try:
            async with aclosing(_complete(provider, message, turns or [], stream)) as items:
                async for item in items:
                    yield item
            return
        except LLMUnreachableError as exc:
            failures.append(f"{provider.name}: {exc}")
            log.warning("%s could not answer: %.300r", provider.name, str(exc))
            yield Event("reset")

    raise LLMUnavailableError("no LLM provider available (" + "; ".join(failures) + ")")


async def chat(message: str, turns: list[Turn] | None = None) -> AgentReply:
    """Answer a message, given the earlier turns of the conversation."""
    async with aclosing(_answer(message, turns, stream=False)) as items:
        async for item in items:
            if isinstance(item, AgentReply):
                return item
    raise RuntimeError("the reply ended without an answer")


def stream_chat(
    message: str, turns: list[Turn] | None = None
) -> AsyncGenerator[Event | AgentReply, None]:
    """Like chat, but yields Events while working. The AgentReply comes last."""
    return _answer(message, turns, stream=True)
