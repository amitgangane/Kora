"""Pydantic request and response schemas."""

from typing import Any

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    action: str | None = None
    argument: str | None = None


class ChatResponse(BaseModel):
    reply: str
    result: Any | None = None
