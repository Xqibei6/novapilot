from __future__ import annotations

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, Field

RetrievalMode = Literal["hybrid", "vector", "bm25"]


class KBCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=60, pattern=r"^[\w\u4e00-\u9fa5\- ]+$")
    description: str = Field(default="", max_length=500)


class KBUpdateRequest(BaseModel):
    description: str = Field(..., max_length=500)


class DocumentOut(BaseModel):
    id: str
    kb_id: str
    filename: str
    file_size: int
    chunk_count: int
    chunk_size: int
    chunk_overlap: int
    status: str
    error_message: str | None = None
    created_at: datetime


class KBOut(BaseModel):
    id: str
    name: str
    description: str
    embedding_model: str
    document_count: int = 0
    total_chunks: int = 0
    created_at: datetime
    updated_at: datetime


class KBSearchRequest(BaseModel):
    mode: RetrievalMode = "hybrid"
    kb_name: str | None = Field(default=None, description="留空则跨全部知识库检索")
    query: str = Field(..., min_length=1, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=20)
    use_rerank: bool = Field(default=True)


class KBSearchHit(BaseModel):
    kb_name: str
    doc_id: str
    filename: str
    chunk_index: int
    content: str
    score: float
    retrieval_method: str
