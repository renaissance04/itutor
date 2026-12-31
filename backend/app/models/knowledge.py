from __future__ import annotations

from sqlalchemy import (
    JSON,
    LargeBinary,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import BaseModel


class Document(BaseModel):
    """An uploaded learning document owned by exactly one user.

    Ownership is always checked through ``user_id`` (never through
    ``course_id`` alone): a published course does not make its users' uploads
    public.
    """

    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("user_id", "course_id", "sha256", name="uq_document_owner_course_hash"),
        Index("ix_documents_user_course", "user_id", "course_id"),
        Index("ix_documents_user_status", "user_id", "status"),
        Index("ix_documents_user_scope", "user_id", "scope_type"),
    )

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    # personal / course / knowledge_point (see app.knowledge.scope)
    scope_type: Mapped[str] = mapped_column(
        String(24), default="course", server_default="course", nullable=False
    )
    # NULL for personal general knowledge-base documents (not owned by any course)
    course_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("courses.id", ondelete="CASCADE"), nullable=True, index=True
    )
    knowledge_point_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("knowledge_points.id", ondelete="SET NULL"), nullable=True, index=True
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    file_type: Mapped[str] = mapped_column(String(16), nullable=False)  # txt / md / docx
    file_size: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    storage_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    # see DocumentService.STATUS_* : uploaded / parsing / parsed / indexing / ready / failed
    status: Mapped[str] = mapped_column(String(24), default="uploaded", nullable=False, index=True)
    parse_status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    embedding_status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    embedding_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    embedding_dimensions: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    chunks = relationship(
        "DocumentChunk",
        back_populates="document",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class DocumentChunk(BaseModel):
    """A structured chunk of a document (heading path preserved)."""

    __tablename__ = "document_chunks"
    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="uq_document_chunk_index"),
        Index("ix_chunks_user_course", "user_id", "course_id"),
        Index("ix_chunks_user_document", "user_id", "document_id"),
        Index("ix_chunks_document_kp", "document_id", "knowledge_point_id"),
    )

    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    scope_type: Mapped[str] = mapped_column(
        String(24), default="course", server_default="course", nullable=False
    )
    course_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    knowledge_point_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True, index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    heading_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    chunk_type: Mapped[str] = mapped_column(String(24), default="paragraph", nullable=False)
    char_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source_position: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    paragraph_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # reserved for future PDF support (always NULL in phase 1)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_range: Mapped[str | None] = mapped_column(String(32), nullable=True)

    document = relationship("Document", back_populates="chunks")


class Embedding(BaseModel):
    """A vector for one document chunk (one row per chunk, replaced on reindex)."""

    __tablename__ = "embeddings"
    __table_args__ = (
        UniqueConstraint("chunk_id", name="uq_embedding_chunk"),
        Index("ix_embeddings_user_model", "user_id", "model"),
    )

    chunk_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("document_chunks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    document_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    dimensions: Mapped[int] = mapped_column(Integer, nullable=False)
    # little-endian float32 array bytes (see app/knowledge/vector_store.py)
    embedding: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
