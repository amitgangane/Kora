"""Pydantic request and response schemas."""

from typing import Any

from pydantic import BaseModel, Field


class MessageRequest(BaseModel):
    message: str = Field(min_length=1)
    # From an earlier response, to continue that conversation.
    conversation_id: str | None = None


class ChatRequest(MessageRequest):
    action: str | None = None
    argument: str | None = None


class Approval(BaseModel):
    """An action waiting for the user's decision at POST /approvals/{id}."""

    id: str
    action: str
    argument: str
    content: str = ""  # longer text to show, such as a note
    yes_label: str = ""  # text for the Yes button


class ApprovalDecision(BaseModel):
    approve: bool


class ChatResponse(BaseModel):
    reply: str
    # Friendlier version of reply for the chat window, after an approval.
    display_reply: str | None = None
    result: Any | None = None
    approvals: list[Approval] = []
    conversation_id: str | None = None
