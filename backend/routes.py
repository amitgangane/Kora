"""HTTP route definitions."""

import json
from collections.abc import Generator
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from openai import APIError, APITimeoutError

from backend import activity, approvals, memory
from backend.agent import AgentReply, LLMUnavailableError, chat as agent_chat, stream_chat
from backend.auth import require_api_key
from backend.models import (
    Approval,
    ApprovalDecision,
    ChatRequest,
    ChatResponse,
    MessageRequest,
)
from backend.tools import open_app, read_file, run_shell

router = APIRouter()


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def _perform(action: str, argument: str) -> Any:
    if action == "open_app":
        return open_app(argument)
    if action == "read_file":
        return read_file(argument)
    if action == "shell":
        return run_shell(argument)
    raise ValueError(f"unknown action: {action}")


def _run_action(source: str, action: str, argument: str) -> Any:
    """Run and log one action, and turn its errors into HTTP 400."""
    try:
        result = _perform(action, argument)
    except (OSError, ValueError, RuntimeError) as exc:
        # OSError covers FileNotFoundError and PermissionError.
        activity.record(source, action, argument, "failed", str(exc))
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if action == "shell" and result["returncode"] != 0:
        activity.record(source, action, argument, "failed", result["stderr"].strip())
    else:
        activity.record(source, action, argument, "done")
    return result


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


def _finish(conversation_id: str, answer: AgentReply) -> ChatResponse:
    """Remember the exchange and build the response."""
    if answer.turn:
        memory.remember(conversation_id, answer.turn)
    return ChatResponse(
        reply=answer.reply,
        conversation_id=conversation_id,
        approvals=[
            Approval(id=item.id, action=item.action, argument=item.argument)
            for item in answer.approvals
        ],
    )


@router.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest, _key: str = Depends(require_api_key)) -> ChatResponse:
    if not request.action:
        conversation_id, turns = memory.history(request.conversation_id)
        try:
            answer = agent_chat(request.message, turns)
        except (LLMUnavailableError, APIError) as exc:
            status, detail = _llm_error(exc)
            raise HTTPException(status_code=status, detail=detail) from exc
        return _finish(conversation_id, answer)

    if not request.argument:
        raise HTTPException(status_code=400, detail="argument is required for an action")

    result = _run_action("api", request.action, request.argument)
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
        try:
            for item in stream_chat(request.message, turns):
                if isinstance(item, AgentReply):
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
            yield json.dumps({"type": "error", "status": status, "detail": detail}) + "\n"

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
        item.tool_message["content"] = f"The user said no. {item.argument} was not opened."
        return ChatResponse(reply=f"OK, I won't open {item.argument}.")
    try:
        result = _run_action("assistant", item.action, item.argument)
    except HTTPException as exc:
        item.tool_message["content"] = f"The user approved, but it failed: {exc.detail}"
        raise
    item.tool_message["content"] = f"The user approved. {item.argument} was opened."
    return ChatResponse(reply=f"Opening {item.argument}.", result=result)


@router.get("/activity")
def recent_activity(
    limit: int = Query(100, ge=1, le=500), _key: str = Depends(require_api_key)
) -> list[dict[str, Any]]:
    """What Kora did lately, newest first."""
    return activity.recent(limit)
