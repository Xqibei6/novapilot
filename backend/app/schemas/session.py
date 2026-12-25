from __future__ import annotations

from datetime import datetime
from pydantic import BaseModel, Field

from app.schemas.chat import MessageOut


class SessionCreateRequest(BaseModel):
    title: str = Field(default="新对话", max_length=120)
    system_prompt: str | None = None


class SessionRenameRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)


class AttachmentOut(BaseModel):
    id: str
    filename: str
    file_size: int
    char_count: int
    file_type: str
    preview_text: str
    created_at: datetime


class SessionSummaryOut(BaseModel):
    id: str
    title: str
    message_count: int = 0
    attachment_count: int = 0
    created_at: datetime
    updated_at: datetime


class SessionDetailOut(BaseModel):
    id: str
    title: str
    system_prompt: str
    messages: list[MessageOut] = Field(default_factory=list)
    attachments: list[AttachmentOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
