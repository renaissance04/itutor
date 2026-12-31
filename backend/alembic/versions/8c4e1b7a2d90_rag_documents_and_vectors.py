"""rag 2.0 documents, chunks and embeddings

Revision ID: 8c4e1b7a2d90
Revises: 3a9d2e4f6b21
Create Date: 2026-12-31 12:00:00.000000

Notes:
- Adds the three RAG 2.0 tables (see docs/RAG2_DESIGN.md §3):
  * documents: personal uploaded documents, unique (user_id, course_id, sha256)
  * document_chunks: structured chunks (heading_path / chunk_type / source_position)
  * embeddings: one float32 BLOB vector per chunk (SQLite; pgvector later)
- Idempotent: skips tables/indexes that already exist (dev SQLite is created by
  ``Base.metadata.create_all`` before migrations are stamped).
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '8c4e1b7a2d90'
down_revision: Union[str, None] = '3a9d2e4f6b21'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def _has_index(table: str, index: str) -> bool:
    return index in {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def _create_index(table: str, index: str, columns: list[str], **kwargs) -> None:
    if not _has_index(table, index):
        op.create_index(index, table, columns, **kwargs)


def upgrade() -> None:
    if not _has_table("documents"):
        op.create_table(
            "documents",
            sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
            sa.Column(
                "course_id",
                sa.String(length=36),
                sa.ForeignKey("courses.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "knowledge_point_id",
                sa.String(length=36),
                sa.ForeignKey("knowledge_points.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("filename", sa.String(length=255), nullable=False),
            sa.Column("file_type", sa.String(length=16), nullable=False),
            sa.Column("file_size", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("storage_path", sa.String(length=500), nullable=True),
            sa.Column("sha256", sa.String(length=64), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="uploaded"),
            sa.Column("parse_status", sa.String(length=24), nullable=False, server_default="pending"),
            sa.Column("embedding_status", sa.String(length=24), nullable=False, server_default="pending"),
            sa.Column("chunk_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("embedding_model", sa.String(length=128), nullable=True),
            sa.Column("embedding_dimensions", sa.Integer(), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "course_id", "sha256", name="uq_document_owner_course_hash"),
        )
    if not _has_table("document_chunks"):
        op.create_table(
            "document_chunks",
            sa.Column("document_id", sa.String(length=36), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
            sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("course_id", sa.String(length=36), nullable=False),
            sa.Column("knowledge_point_id", sa.String(length=36), nullable=True),
            sa.Column("chunk_index", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("content", sa.Text(), nullable=False),
            sa.Column("heading_path", sa.String(length=500), nullable=True),
            sa.Column("chunk_type", sa.String(length=24), nullable=False, server_default="paragraph"),
            sa.Column("char_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("content_hash", sa.String(length=64), nullable=False),
            sa.Column("source_position", sa.JSON(), nullable=True),
            sa.Column("paragraph_index", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("page", sa.Integer(), nullable=True),
            sa.Column("page_range", sa.String(length=32), nullable=True),
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("document_id", "chunk_index", name="uq_document_chunk_index"),
        )
    if not _has_table("embeddings"):
        op.create_table(
            "embeddings",
            sa.Column("chunk_id", sa.String(length=36), sa.ForeignKey("document_chunks.id", ondelete="CASCADE"), nullable=False),
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("document_id", sa.String(length=36), nullable=False),
            sa.Column("model", sa.String(length=128), nullable=False),
            sa.Column("dimensions", sa.Integer(), nullable=False),
            sa.Column("embedding", sa.LargeBinary(), nullable=False),
            sa.Column("content_hash", sa.String(length=64), nullable=False),
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("chunk_id", name="uq_embedding_chunk"),
        )

    _create_index("documents", "ix_documents_user_id", ["user_id"])
    _create_index("documents", "ix_documents_course_id", ["course_id"])
    _create_index("documents", "ix_documents_knowledge_point_id", ["knowledge_point_id"])
    _create_index("documents", "ix_documents_status", ["status"])
    _create_index("documents", "ix_documents_user_course", ["user_id", "course_id"])
    _create_index("documents", "ix_documents_user_status", ["user_id", "status"])

    _create_index("document_chunks", "ix_document_chunks_document_id", ["document_id"])
    _create_index("document_chunks", "ix_document_chunks_user_id", ["user_id"])
    _create_index("document_chunks", "ix_document_chunks_course_id", ["course_id"])
    _create_index("document_chunks", "ix_document_chunks_knowledge_point_id", ["knowledge_point_id"])
    _create_index("document_chunks", "ix_chunks_user_course", ["user_id", "course_id"])
    _create_index("document_chunks", "ix_chunks_user_document", ["user_id", "document_id"])
    _create_index("document_chunks", "ix_chunks_document_kp", ["document_id", "knowledge_point_id"])

    _create_index("embeddings", "ix_embeddings_chunk_id", ["chunk_id"])
    _create_index("embeddings", "ix_embeddings_user_id", ["user_id"])
    _create_index("embeddings", "ix_embeddings_document_id", ["document_id"])
    _create_index("embeddings", "ix_embeddings_user_model", ["user_id", "model"])


def downgrade() -> None:
    for table in ("embeddings", "document_chunks", "documents"):
        if _has_table(table):
            op.drop_table(table)
