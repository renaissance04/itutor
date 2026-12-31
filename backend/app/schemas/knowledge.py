from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class DocumentOut(BaseModel):
    id: str
    filename: str
    scope_type: str = "course"
    course_id: str | None = None
    course_title: str | None = None
    knowledge_point_id: str | None = None
    knowledge_point_title: str | None = None
    file_type: str = ""
    file_size: int = 0
    sha256: str = ""
    status: str  # uploaded / parsing / parsed / indexing / ready / failed
    parse_status: str = ""
    embedding_status: str = ""
    chunk_count: int = 0
    embedding_model: str | None = None
    embedding_dimensions: int | None = None
    error_message: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class DocumentChunkOut(BaseModel):
    id: str
    chunk_index: int
    content: str
    heading_path: str | None = None
    chunk_type: str = "paragraph"
    char_count: int = 0
    paragraph_index: int = 0
    source_position: dict | None = None


class DocumentDetailOut(DocumentOut):
    chunks: list[DocumentChunkOut] = Field(default_factory=list)


class RetrievedChunkOut(BaseModel):
    chunk_id: str
    document_id: str
    source: str
    heading_path: str = ""
    chunk_type: str = "paragraph"
    snippet: str
    score: float
    position: dict | None = None
    scope_type: str = "course"
    scope_label: str = ""
    course_id: str | None = None
    course_title: str | None = None
    knowledge_point_title: str | None = None


class RetrievalSearchIn(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    course_id: str | None = None
    knowledge_point_id: str | None = None
    chapter_id: str | None = None
    document_id: str | None = None
    top_k: int | None = Field(default=None, ge=1, le=20)
    min_score: float | None = Field(default=None, ge=0.0, le=1.0)
    include_personal: bool = False


class RetrievalSearchOut(BaseModel):
    query: str
    results: list[RetrievedChunkOut] = Field(default_factory=list)
    top_k: int = 0
    min_score: float = 0.0
    message: str | None = None
    scopes: list[str] = Field(default_factory=list)
    scope_counts: dict[str, int] = Field(default_factory=dict)


class KnowledgeBaseSummaryOut(BaseModel):
    document_count: int = 0
    chunk_count: int = 0
    ready_count: int = 0
    processing_count: int = 0
    failed_count: int = 0
    status_counts: dict[str, int] = Field(default_factory=dict)
    scope_counts: dict[str, int] = Field(default_factory=dict)
    recent: list[DocumentOut] = Field(default_factory=list)


class ReindexAllOut(BaseModel):
    queued: int
    document_ids: list[str] = Field(default_factory=list)
