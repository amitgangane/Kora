"""HTTP route definitions."""

import asyncio
import json
import time
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
from typing import Any

import anyio
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from backend import activity, approvals, memory
from backend.agent import AgentReply, chat as agent_chat, stream_chat
from backend.applog import log
from backend.auth import require_api_key
from backend.llm import LLMError, LLMTimeoutError, LLMUnavailableError
from backend.models import (
    Approval,
    ApprovalDecision,
    ChatRequest,
    ChatResponse,
    MessageRequest,
)
from backend.tools import registry

router = APIRouter()


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def _log_failures(source: str, action: str, argument: str, run: Callable[[], Any]) -> Any:
    """Call run(), and turn its errors into a log entry and HTTP 400."""
    try:
        return run()
    except (OSError, ValueError, RuntimeError) as exc:
        # OSError covers FileNotFoundError and PermissionError.
        activity.record(source, action, argument, "failed", str(exc))
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _run_direct(action: str, argument: str) -> Any:
    """Run an action a client named in /chat."""
    tool = registry.get(action)

    def run() -> Any:
        if tool is None or not tool.direct:
            raise ValueError(f"unknown action: {action}")
        return tool.run({tool.main: argument})

    result = _log_failures("api", action, argument, run)
    failure = tool.failure(result)
    if failure is None:
        activity.record("api", action, argument, "done")
    else:
        activity.record("api", action, argument, "failed", failure)
    return result


def _run_approved(item: approvals.PendingAction) -> tuple[registry.Outcome, Any]:
    """Run an approved action. Returns (outcome, result)."""
    tool = registry.get(item.action)
    args = item.args or {tool.main: item.argument}
    result = _log_failures("assistant", item.action, item.argument, lambda: tool.run(args))
    outcome = tool.ask.done(item.argument, result)
    activity.record("assistant", item.action, outcome.argument or item.argument, "done")
    return outcome, result


class _ReplyStream(StreamingResponse):
    """Streams lines, and stops the model as soon as the client disconnects."""

    def __init__(self, lines: AsyncGenerator[str, None]) -> None:
        super().__init__(
            lines, media_type="application/x-ndjson", headers={"Cache-Control": "no-store"}
        )
        self._lines = lines

    async def __call__(self, scope, receive, send) -> None:
        # From version 2.4, Starlette only notices a disconnect when it sends
        # something. Below that it listens for one and cancels the reply at
        # once, even if the model has not written anything yet.
        scope = {**scope, "asgi": {**scope.get("asgi", {}), "spec_version": "2.3"}}
        try:
            await super().__call__(scope, receive, send)
        finally:
            # If the reply was cancelled between two lines, it is still open,
            # and the model would keep writing.
            with anyio.CancelScope(shield=True):
                await self._lines.aclose()


def _llm_error(exc: Exception) -> tuple[int, str]:
    """HTTP status and message for a failed LLM request."""
    if isinstance(exc, LLMUnavailableError):
        return 503, str(exc)
    if isinstance(exc, LLMTimeoutError):
        return 504, "LLM provider timed out"
    return 502, f"LLM provider error: {exc}"


def _log_reply(outcome: str, started: float, error: str = "") -> None:
    """Log how a reply ended and how long it took, but never what was said."""
    seconds = time.monotonic() - started
    if error:
        log.error("reply %s after %.1f s: %.300r", outcome, seconds, error)
    else:
        log.info("reply %s after %.1f s", outcome, seconds)


def _finish(conversation_id: str, answer: AgentReply) -> ChatResponse:
    """Remember the exchange and build the response."""
    if answer.turn:
        memory.remember(conversation_id, answer.turn)
    return ChatResponse(
        reply=answer.reply,
        conversation_id=conversation_id,
        approvals=[
            Approval(
                id=item.id,
                action=item.action,
                argument=item.argument,
                content=item.content,
                yes_label=registry.get(item.action).ask.yes_label(item.argument),
            )
            for item in answer.approvals
        ],
    )


@router.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest, _key: str = Depends(require_api_key)) -> ChatResponse:
    if not request.action:
        conversation_id, turns = memory.history(request.conversation_id)
        started = time.monotonic()
        try:
            answer = await agent_chat(request.message, turns)
        except LLMError as exc:
            status, detail = _llm_error(exc)
            _log_reply("failed", started, detail)
            raise HTTPException(status_code=status, detail=detail) from exc
        _log_reply("finished", started)
        return _finish(conversation_id, answer)

    if not request.argument:
        raise HTTPException(status_code=400, detail="argument is required for an action")

    result = await asyncio.to_thread(_run_direct, request.action, request.argument)
    return ChatResponse(reply=f"Completed {request.action}", result=result)


@router.post("/chat/stream")
def chat_stream(
    request: MessageRequest, _key: str = Depends(require_api_key)
) -> StreamingResponse:
    """Like /chat for plain messages, but sends the reply while it is written.

    The body is one JSON object per line: "status", "text" and "reset" events,
    then one "done" (a ChatResponse) or "error". Blank lines can be ignored.
    """

    async def lines() -> AsyncGenerator[str, None]:
        conversation_id, turns = memory.history(request.conversation_id)
        started = time.monotonic()
        try:
            async with aclosing(stream_chat(request.message, turns)) as items:
                async for item in items:
                    if isinstance(item, AgentReply):
                        _log_reply("finished", started)
                        done = _finish(conversation_id, item).model_dump()
                        yield json.dumps({"type": "done", **done}) + "\n"
                    elif item.kind == "thinking":
                        yield "\n"  # shows that the connection is alive
                    else:
                        yield json.dumps({"type": item.kind, "text": item.text}) + "\n"
        except LLMError as exc:
            # The response has already started, so its status is still 200.
            status, detail = _llm_error(exc)
            _log_reply("failed", started, detail)
            yield json.dumps({"type": "error", "status": status, "detail": detail}) + "\n"
        except (GeneratorExit, asyncio.CancelledError):
            # The user pressed Stop or closed the window.
            _log_reply("stopped", started)
            raise

    return _ReplyStream(lines())


@router.post("/approvals/{approval_id}", response_model=ChatResponse)
def decide(
    approval_id: str, decision: ApprovalDecision, _key: str = Depends(require_api_key)
) -> ChatResponse:
    """Run or drop an action the LLM asked for. Each approval works only once."""
    item = approvals.take(approval_id)
    if item is None:
        raise HTTPException(status_code=404, detail="approval not found, already used or expired")
    if not decision.approve:
        activity.record("assistant", item.action, item.argument, "refused")
        outcome, result = registry.get(item.action).ask.refused(item.argument), None
        item.tool_message["content"] = f"The user said no. {outcome.for_model}"
    else:
        try:
            outcome, result = _run_approved(item)
        except HTTPException as exc:
            item.tool_message["content"] = f"The user approved, but it failed: {exc.detail}"
            raise
        item.tool_message["content"] = f"The user approved. {outcome.for_model}"
    return ChatResponse(
        reply=outcome.reply, display_reply=outcome.display or outcome.reply, result=result
    )


@router.get("/activity")
def recent_activity(
    limit: int = Query(100, ge=1, le=500), _key: str = Depends(require_api_key)
) -> list[dict[str, Any]]:
    """What Kora did lately, newest first."""
    return [
        {**entry, "label": registry.label(entry.get("action", ""), entry.get("argument", ""))}
        for entry in activity.recent(limit)
    ]
