from __future__ import annotations

from datetime import datetime
from typing import Any
from pydantic import BaseModel, Field


class ToolTraceItem(BaseModel):
    call_id: str
    tool_name: str
    args: dict[str, Any] = Field(default_factory=dict)
    output_preview: str = ""
    duration_ms: int = 0
    status: str = "success"  # running | success | error


class ArtifactItem(BaseModel):
    type: str = "image"  # image | code
    url: str | None = None
    title: str = ""
    code: str | None = None


class SourceItem(BaseModel):
    source_type: str  # kb | web | file
    title: str
    snippet: str = ""
    url: str | None = None
    kb_name: str | None = None
    score: float | None = None


class ChatStreamRequest(BaseModel):
    conversation_id: str | None = None
    query: str = Field(..., min_length=1, max_length=12000)
    system_prompt: str | None = None
    history_turns: int = Field(default=8, ge=0, le=30)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_tokens: int | None = Field(default=None, ge=64, le=16384)
    enabled_tools: list[str] | None = None


class MessageOut(BaseModel):
    id: str
    role: str
    content: str
    tool_traces: list[ToolTraceItem] = Field(default_factory=list)
    artifacts: list[ArtifactItem] = Field(default_factory=list)
    sources: list[SourceItem] = Field(default_factory=list)
    created_at: datetime
