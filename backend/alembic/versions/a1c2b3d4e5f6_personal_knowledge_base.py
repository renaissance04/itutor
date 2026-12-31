"""personal knowledge base: document scope_type + nullable course_id

Revision ID: a1c2b3d4e5f6
Revises: 8c4e1b7a2d90
Create Date: 2026-12-31 12:00:00.000000

Notes:
- Extends the existing RAG 2.0 tables instead of creating new ones:
  * documents.scope_type      ('personal' / 'course' / 'knowledge_point', default 'course')
  * documents.course_id       becomes nullable (NULL = 个人通用知识库, not owned by any course)
  * document_chunks.scope_type denormalised copy for SQL filtering in the vector store
  * document_chunks.course_id  becomes nullable to mirror personal documents
- Backfill for existing rows:
  * scope_type = 'knowledge_point' when knowledge_point_id IS NOT NULL
  * scope_type = 'course' otherwise (legacy rows always had a course_id)
- Idempotent: skips columns/indexes that already exist (dev SQLite may have been
  created by ``Base.metadata.create_all`` before the migration runs).
- SQLite cannot ALTER COLUMN: recreate tables in batch mode; the documents table
  has no inbound FK from document_chunks (chunks join by document_id value), so
  the rebuild is safe.
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'a1c2b3d4e5f6'
down_revision: Union[str, None] = '8c4e1b7a2d90'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def _has_index(table: str, index: str) -> bool:
    return index in {i["name"] for i in sa.inspect(op.get_bind()).get_indexes(table)}


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("documents"):
        return

    doc_cols = _columns("documents")
    if "scope_type" not in doc_cols:
        op.add_column(
            "documents",
            sa.Column("scope_type", sa.String(length=24), nullable=False, server_default="course"),
        )

    doc_course = next(c for c in insp.get_columns("documents") if c["name"] == "course_id")
    if not doc_course["nullable"]:
        # SQLite: batch mode rebuilds the table (create new + copy + drop + rename)
        with op.batch_alter_table("documents", recreate="always") as batch:
            batch.alter_column(
                "course_id",
                existing_type=sa.String(length=36),
                nullable=True,
            )

    if not _has_index("documents", "ix_documents_user_scope"):
        op.create_index("ix_documents_user_scope", "documents", ["user_id", "scope_type"])

    # ---- backfill scope_type for legacy rows -------------------------------
    op.execute(
        "UPDATE documents SET scope_type = 'knowledge_point' "
        "WHERE knowledge_point_id IS NOT NULL AND scope_type = 'course'"
    )

    # ---- document_chunks (denormalised mirror) ----------------------------
    if insp.has_table("document_chunks"):
        chunk_cols = _columns("document_chunks")
        if "scope_type" not in chunk_cols:
            op.add_column(
                "document_chunks",
                sa.Column("scope_type", sa.String(length=24), nullable=False, server_default="course"),
            )
        chunk_course = next(
            c for c in insp.get_columns("document_chunks") if c["name"] == "course_id"
        )
        if not chunk_course["nullable"]:
            with op.batch_alter_table("document_chunks", recreate="always") as batch:
                batch.alter_column(
                    "course_id",
                    existing_type=sa.String(length=36),
                    nullable=True,
                )
        op.execute(
            "UPDATE document_chunks SET scope_type = "
            "(SELECT COALESCE(documents.scope_type, 'course') FROM documents "
            " WHERE documents.id = document_chunks.document_id) "
            "WHERE scope_type = 'course'"
        )


def downgrade() -> None:
    insp = sa.inspect(op.get_bind())
    if not insp.has_table("documents"):
        return

    if "scope_type" in _columns("document_chunks"):
        with op.batch_alter_table("document_chunks", recreate="always") as batch:
            batch.alter_column(
                "course_id", existing_type=sa.String(length=36), nullable=False
            )
            batch.drop_column("scope_type")

    if _has_index("documents", "ix_documents_user_scope"):
        op.drop_index("ix_documents_user_scope", table_name="documents")
    if "scope_type" in _columns("documents"):
        with op.batch_alter_table("documents", recreate="always") as batch:
            batch.alter_column(
                "course_id", existing_type=sa.String(length=36), nullable=False
            )
            batch.drop_column("scope_type")
