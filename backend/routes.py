"""HTTP route definitions."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from openai import APIError, APITimeoutError

from backend import approvals
from backend.agent import LLMUnavailableError, chat as agent_chat
from backend.auth import require_api_key
from backend.models import Approval, ApprovalDecision, ChatRequest, ChatResponse
from backend.tools import open_app, read_file, run_shell

router = APIRouter()


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def _run_action(action: str, argument: str) -> Any:
    """Run one action and turn its errors into HTTP 400."""
    try:
        if action == "open_app":
            return open_app(argument)
        if action == "read_file":
            return read_file(argument)
        if action == "shell":
            return run_shell(argument)
    except (OSError, ValueError, RuntimeError) as exc:
        # OSError covers FileNotFoundError and PermissionError.
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    raise HTTPException(status_code=400, detail=f"unknown action: {action}")


@router.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest, _key: str = Depends(require_api_key)) -> ChatResponse:
    if not request.action:
        try:
            answer = agent_chat(request.message)
        except LLMUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except APITimeoutError as exc:
            raise HTTPException(status_code=504, detail="LLM provider timed out") from exc
        except APIError as exc:
            raise HTTPException(status_code=502, detail=f"LLM provider error: {exc}") from exc
        return ChatResponse(
            reply=answer.reply,
            approvals=[
                Approval(id=item.id, action=item.action, argument=item.argument)
                for item in answer.approvals
            ],
        )

    if not request.argument:
        raise HTTPException(status_code=400, detail="argument is required for an action")

    result = _run_action(request.action, request.argument)
    return ChatResponse(reply=f"Completed {request.action}", result=result)


@router.post("/approvals/{approval_id}", response_model=ChatResponse)
def decide(
    approval_id: str, decision: ApprovalDecision, _key: str = Depends(require_api_key)
) -> ChatResponse:
    """Run or drop an action the LLM asked for. Each approval works only once."""
    item = approvals.take(approval_id)
    if item is None:
        raise HTTPException(status_code=404, detail="approval not found, already used or expired")
    if not decision.approve:
        return ChatResponse(reply=f"OK, I won't open {item.argument}.")
    result = _run_action(item.action, item.argument)
    return ChatResponse(reply=f"Opening {item.argument}.", result=result)
