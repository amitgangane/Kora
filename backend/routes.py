"""HTTP route definitions."""

import json
import time
from collections.abc import Callable, Generator
from pathlib import PurePosixPath
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from openai import APIError, APITimeoutError

from backend import activity, approvals, memory
from backend.agent import AgentReply, LLMUnavailableError, chat as agent_chat, stream_chat
from backend.applog import log
from backend.auth import require_api_key
from backend.models import (
    Approval,
    ApprovalDecision,
    ChatRequest,
    ChatResponse,
    MessageRequest,
)
from backend.tools import create_note, open_app, read_file, run_shell

router = APIRouter()


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def _perform(action: str, argument: str) -> Any:
    """Actions a client can name directly in /chat."""
    if action == "open_app":
        return open_app(argument)
    if action == "read_file":
        return read_file(argument)
    if action == "shell":
        return run_shell(argument)
    raise ValueError(f"unknown action: {action}")


def _log_failures(source: str, action: str, argument: str, run: Callable[[], Any]) -> Any:
    """Call run(), and turn its errors into a log entry and HTTP 400."""
    try:
        return run()
    except (OSError, ValueError, RuntimeError) as exc:
        # OSError covers FileNotFoundError and PermissionError.
        activity.record(source, action, argument, "failed", str(exc))
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _run_direct(action: str, argument: str) -> Any:
    result = _log_failures("api", action, argument, lambda: _perform(action, argument))
    if action == "shell" and result["returncode"] != 0:
        activity.record("api", action, argument, "failed", result["stderr"].strip())
    else:
        activity.record("api", action, argument, "done")
    return result


def _run_approved(item: approvals.PendingAction) -> tuple[str, Any]:
    """Run an approved action. Returns (reply, result)."""
    if item.action == "create_note":
        title = PurePosixPath(item.argument).stem
        path = _log_failures(
            "assistant", item.action, item.argument, lambda: create_note(title, item.content)
        )
        activity.record("assistant", item.action, path, "done")
        item.tool_message["content"] = f"The user approved. The note was saved as {path}."
        return f"Saved as {path}.", {"path": path}

    result = _log_failures(
        "assistant", item.action, item.argument, lambda: open_app(item.argument)
    )
    activity.record("assistant", item.action, item.argument, "done")
    item.tool_message["content"] = f"The user approved. {item.argument} was opened."
    return f"Opening {item.argument}.", result


class _ReplyStream(StreamingResponse):
    """Streams lines, and stops the model as soon as the client disconnects."""

    def __init__(self, lines: Generator[str, None, None]) -> None:
        super().__init__(
            lines, media_type="application/x-ndjson", headers={"Cache-Control": "no-store"}
        )
        self._lines = lines

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            # Starlette leaves the generator open after a disconnect, and the
            # model would keep writing a reply that nobody reads.
            self._lines.close()


def _llm_error(exc: Exception) -> tuple[int, str]:
    """HTTP status and message for a failed LLM request."""
    if isinstance(exc, LLMUnavailableError):
        return 503, str(exc)
    if isinstance(exc, APITimeoutError):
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
            Approval(id=item.id, action=item.action, argument=item.argument, content=item.content)
            for item in answer.approvals
        ],
    )


@router.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest, _key: str = Depends(require_api_key)) -> ChatResponse:
    if not request.action:
        conversation_id, turns = memory.history(request.conversation_id)
        started = time.monotonic()
        try:
            answer = agent_chat(request.message, turns)
        except (LLMUnavailableError, APIError) as exc:
            status, detail = _llm_error(exc)
            _log_reply("failed", started, detail)
            raise HTTPException(status_code=status, detail=detail) from exc
        _log_reply("finished", started)
        return _finish(conversation_id, answer)

    if not request.argument:
        raise HTTPException(status_code=400, detail="argument is required for an action")

    result = _run_direct(request.action, request.argument)
    return ChatResponse(reply=f"Completed {request.action}", result=result)


@router.post("/chat/stream")
def chat_stream(
    request: MessageRequest, _key: str = Depends(require_api_key)
) -> StreamingResponse:
    """Like /chat for plain messages, but sends the reply while it is written.

    The body is one JSON object per line: "status", "text" and "reset" events,
    then one "done" (a ChatResponse) or "error". Blank lines can be ignored.
    """

    def lines() -> Generator[str, None, None]:
        conversation_id, turns = memory.history(request.conversation_id)
        started = time.monotonic()
        try:
            for item in stream_chat(request.message, turns):
                if isinstance(item, AgentReply):
                    _log_reply("finished", started)
                    done = _finish(conversation_id, item).model_dump()
                    yield json.dumps({"type": "done", **done}) + "\n"
                elif item.kind == "thinking":
                    # Sending something is how a closed connection is noticed.
                    yield "\n"
                else:
                    yield json.dumps({"type": item.kind, "text": item.text}) + "\n"
        except (LLMUnavailableError, APIError) as exc:
            # The response has already started, so its status is still 200.
            status, detail = _llm_error(exc)
            _log_reply("failed", started, detail)
            yield json.dumps({"type": "error", "status": status, "detail": detail}) + "\n"
        except GeneratorExit:  # the user pressed Stop or closed the window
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
        if item.action == "create_note":
            item.tool_message["content"] = "The user said no. The note was not saved."
            return ChatResponse(reply="OK, I didn't save the note.")
        item.tool_message["content"] = f"The user said no. {item.argument} was not opened."
        return ChatResponse(reply=f"OK, I won't open {item.argument}.")
    try:
        reply, result = _run_approved(item)
    except HTTPException as exc:
        item.tool_message["content"] = f"The user approved, but it failed: {exc.detail}"
        raise
    return ChatResponse(reply=reply, result=result)


@router.get("/activity")
def recent_activity(
    limit: int = Query(100, ge=1, le=500), _key: str = Depends(require_api_key)
) -> list[dict[str, Any]]:
    """What Kora did lately, newest first."""
    return activity.recent(limit)
