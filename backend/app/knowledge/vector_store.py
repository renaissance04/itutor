from __future__ import annotations

"""Vector storage abstraction + SQLite implementation.

Phase 1 stores vectors as little-endian float32 BLOBs in ``embeddings`` and
computes cosine similarity with numpy. The ``VectorStore`` protocol keeps the
door open for pgvector (phase 3) without touching callers.
"""

from dataclasses import dataclass
from typing import Protocol

import numpy as np
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge import Document, DocumentChunk, Embedding


@dataclass
class VectorHit:
    chunk_id: str
    document_id: str
    user_id: str
    scope_type: str
    course_id: str | None
    knowledge_point_id: str | None
    score: float
    embedding_model: str
    embedding_dimensions: int
    content: str
    heading_path: str | None
    chunk_type: str
    source_position: dict | None
    paragraph_index: int
    content_hash: str
    filename: str


def pack_vector(vec: list[float]) -> bytes:
    return np.asarray(vec, dtype="<f4").tobytes()


def unpack_vector(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype="<f4")


def cosine_similarity(query: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    """Cosine similarity of one query vector against rows of matrix.

    Returns zeros for zero-norm rows; raises ValueError on dimension mismatch.
    """
    if matrix.size == 0:
        return np.zeros((0,), dtype=np.float32)
    if matrix.ndim != 2 or matrix.shape[1] != query.shape[0]:
        raise ValueError(
            f"向量维度不一致：query={query.shape[0]}, stored={matrix.shape[1] if matrix.ndim == 2 else matrix.shape}"
        )
    q = query.astype(np.float32)
    m = matrix.astype(np.float32)
    q_norm = float(np.linalg.norm(q))
    if q_norm == 0.0:
        return np.zeros((m.shape[0],), dtype=np.float32)
    m_norm = np.linalg.norm(m, axis=1)
    dots = m @ q
    denom = m_norm * q_norm
    with np.errstate(divide="ignore", invalid="ignore"):
        sims = np.where(denom > 0, dots / denom, 0.0)
    return sims.astype(np.float32)


@dataclass
class VectorFilter:
    user_id: str
    course_id: str | None = None
    knowledge_point_id: str | None = None
    chapter_id: str | None = None
    document_id: str | None = None
    model: str | None = None
    # scope_type restriction (personal / course / knowledge_point); None = no restriction
    scope_type: str | None = None


@dataclass
class VectorScope:
    """One candidate range inside the unified retrieval scope.

    Each range is resolved with its own SQL predicate set (user_id is always
    the first isolation key) and then merged by ``RetrievalService``.
    """

    key: str  # knowledge_point / course / personal
    scope_type: str
    course_id: str | None = None
    knowledge_point_id: str | None = None
    chapter_id: str | None = None
    include_unlinked_scope: bool = True
    include_unlinked_kp: bool = False


class VectorStore(Protocol):
    async def search(self, query_vector: list[float], filt: VectorFilter, top_k: int) -> list[VectorHit]:
        ...


class SqliteVectorStore:
    """Metadata-filtered cosine search over the embeddings table.

    Filtering happens in SQL *before* any vector math: only the current user's
    chunks from ``ready`` documents can ever enter the candidate set.
    Scope semantics:
      * ``user_id`` is always applied (first isolation key);
      * ``course_id`` / ``document_id`` restrict the range;
      * ``knowledge_point_id`` / ``chapter_id`` match chunks explicitly linked to
        that scope OR chunks without any link (document-level material is
        visible to every knowledge point of the course).
    """

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def search(self, query_vector: list[float], filt: VectorFilter, top_k: int) -> list[VectorHit]:
        if top_k <= 0:
            return []
        stmt = (
            select(Embedding, DocumentChunk, Document)
            .join(DocumentChunk, Embedding.chunk_id == DocumentChunk.id)
            .join(Document, DocumentChunk.document_id == Document.id)
            .where(
                Embedding.user_id == filt.user_id,
                DocumentChunk.user_id == filt.user_id,
                Document.user_id == filt.user_id,
                DocumentChunk.is_deleted.is_(False),
                Document.is_deleted.is_(False),
                Document.status == "ready",
            )
        )
        if filt.course_id:
            stmt = stmt.where(DocumentChunk.course_id == filt.course_id)
        if filt.document_id:
            stmt = stmt.where(DocumentChunk.document_id == filt.document_id)
        if filt.model:
            stmt = stmt.where(Embedding.model == filt.model)
        if filt.scope_type:
            stmt = stmt.where(DocumentChunk.scope_type == filt.scope_type)
        if filt.knowledge_point_id:
            kp = filt.knowledge_point_id
            if filt.scope_type == "knowledge_point":
                stmt = stmt.where(DocumentChunk.knowledge_point_id == kp)
            else:
                # document/knowledge-point inheritance: chunks linked to the kp
                # or material with no knowledge point (visible to every kp of
                # that scope inside the same course).
                stmt = stmt.where(
                    (DocumentChunk.knowledge_point_id == kp)
                    | (DocumentChunk.knowledge_point_id.is_(None) & (DocumentChunk.scope_type != "knowledge_point"))
                )
        if filt.chapter_id:
            from app.models.course import KnowledgePoint

            kp_ids = select(KnowledgePoint.id).where(KnowledgePoint.chapter_id == filt.chapter_id)
            stmt = stmt.where(
                DocumentChunk.knowledge_point_id.in_(kp_ids)
                | (
                    DocumentChunk.knowledge_point_id.is_(None)
                    & (DocumentChunk.scope_type != "knowledge_point")
                )
            )
        rows = (await self.db.execute(stmt)).all()
        if not rows:
            return []

        q = np.asarray(query_vector, dtype=np.float32)
        candidates: list = []
        vectors: list[np.ndarray] = []
        for emb, chunk, doc in rows:
            if emb.dimensions != q.shape[0]:
                # a stale embedding from another model/dimension is never compared
                continue
            try:
                vec = unpack_vector(emb.embedding)
            except Exception:
                continue
            if vec.shape[0] != q.shape[0]:
                continue
            candidates.append((emb, chunk, doc))
            vectors.append(vec)
        if not candidates:
            return []
        matrix = np.vstack(vectors)
        sims = cosine_similarity(q, matrix)
        order = np.argsort(-sims)[:top_k]
        hits: list[VectorHit] = []
        for idx in order:
            score = float(sims[int(idx)])
            emb, chunk, doc = candidates[int(idx)]
            hits.append(
                VectorHit(
                    chunk_id=chunk.id,
                    document_id=doc.id,
                    user_id=doc.user_id,
                    scope_type=chunk.scope_type,
                    course_id=chunk.course_id,
                    knowledge_point_id=chunk.knowledge_point_id,
                    score=round(score, 4),
                    embedding_model=emb.model,
                    embedding_dimensions=emb.dimensions,
                    content=chunk.content,
                    heading_path=chunk.heading_path,
                    chunk_type=chunk.chunk_type,
                    source_position=chunk.source_position,
                    paragraph_index=chunk.paragraph_index,
                    content_hash=chunk.content_hash,
                    filename=doc.filename,
                )
            )
        return hits
