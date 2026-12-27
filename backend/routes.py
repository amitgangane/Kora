"""HTTP route definitions."""

import subprocess

from fastapi import APIRouter, Depends, HTTPException

from backend.agent import chat as agent_chat
from backend.auth import require_api_key
from backend.models import ChatRequest, ChatResponse
from backend.tools import open_app, read_file, run_shell

router = APIRouter()


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.post("/chat", response_model=ChatResponse)
def chat(request: ChatRequest, _key: str = Depends(require_api_key)) -> ChatResponse:
    if not request.action:
        return ChatResponse(reply=agent_chat(request.message))

    if not request.argument:
        raise HTTPException(status_code=400, detail="argument is required for an action")

    try:
        if request.action == "open_app":
            result = open_app(request.argument)
        elif request.action == "read_file":
            result = read_file(request.argument)
        elif request.action == "shell":
            result = run_shell(request.argument)
        else:
            raise HTTPException(status_code=400, detail=f"unknown action: {request.action}")
    except (FileNotFoundError, ValueError, RuntimeError, PermissionError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(status_code=504, detail=f"command timed out: {exc.cmd}") from exc

    return ChatResponse(reply=f"Completed {request.action}", result=result)
