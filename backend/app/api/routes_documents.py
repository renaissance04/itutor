from __future__ import annotations

"""Document management endpoints (RAG 2.0).

Every endpoint is scoped to the authenticated user's ``user_id``: another
account's document id yields 404 (never confirms existence). Only documents in
``status='ready'`` are retrievable.
"""

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.core.config import settings
from app.core.errors import EmbeddingNotConfiguredError, ForbiddenError, NotFoundError, ValidationError
from app.knowledge.document_service import DocumentService, course_visible_to
from app.models.knowledge import Document, DocumentChunk
from app.models.user import User
from app.repositories.courses import CourseRepository
from app.schemas.knowledge import (
    DocumentChunkOut,
    DocumentDetailOut,
    DocumentOut,
    KnowledgeBaseSummaryOut,
    ReindexAllOut,
)
from app.services.embedding_provider import embedding_provider_configured

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/documents", tags=["documents"])


async def enrich_documents(db: AsyncSession, docs: list[Document]) -> dict[str, tuple[str | None, str | None]]:
    """Return {document_id: (course_title, knowledge_point_title)} for display."""
    from app.models.course import Course, KnowledgePoint

    course_ids = {d.course_id for d in docs if d.course_id}
    kp_ids = {d.knowledge_point_id for d in docs if d.knowledge_point_id}
    course_map: dict[str, str] = {}
    kp_map: dict[str, str] = {}
    if course_ids:
        rows = (await db.execute(select(Course.id, Course.title).where(Course.id.in_(course_ids)))).all()
        course_map = {r[0]: r[1] for r in rows}
    if kp_ids:
        rows = (await db.execute(select(KnowledgePoint.id, KnowledgePoint.title).where(KnowledgePoint.id.in_(kp_ids)))).all()
        kp_map = {r[0]: r[1] for r in rows}
    return {
        d.id: (
            course_map.get(d.course_id) if d.course_id else None,
            kp_map.get(d.knowledge_point_id) if d.knowledge_point_id else None,
        )
        for d in docs
    }


def document_out(
    doc: Document,
    *,
    course_title: str | None = None,
    knowledge_point_title: str | None = None,
) -> DocumentOut:
    return DocumentOut(
        id=doc.id,
        filename=doc.filename,
        scope_type=doc.scope_type,
        course_id=doc.course_id,
        course_title=course_title,
        knowledge_point_id=doc.knowledge_point_id,
        knowledge_point_title=knowledge_point_title,
        file_type=doc.file_type,
        file_size=doc.file_size,
        sha256=doc.sha256,
        status=doc.status,
        parse_status=doc.parse_status,
        embedding_status=doc.embedding_status,
        chunk_count=doc.chunk_count,
        embedding_model=doc.embedding_model,
        embedding_dimensions=doc.embedding_dimensions,
        error_message=doc.error_message,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


def chunk_out(c: DocumentChunk) -> DocumentChunkOut:
    return DocumentChunkOut(
        id=c.id,
        chunk_index=c.chunk_index,
        content=c.content,
        heading_path=c.heading_path,
        chunk_type=c.chunk_type,
        char_count=c.char_count,
        paragraph_index=c.paragraph_index,
        source_position=c.source_position,
    )


@router.post("/upload", response_model=DocumentOut)
async def upload_document(
    file: UploadFile = File(...),
    course_id: str | None = Form(default=None),
    knowledge_point_id: str | None = Form(default=None),
    scope_type: str | None = Form(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Upload a TXT / MD / DOCX document and index it synchronously.

    Scope selection (个人知识库):
    * omit ``course_id`` -> 个人通用知识库 (scope_type=personal);
    * ``course_id`` + optionally ``knowledge_point_id`` -> 课程知识库 / 知识点资料.

    Returns the DocumentOut with its final status: ``ready`` on success,
    ``failed`` with ``error_message`` when parsing or vectorization failed
    (the document then never participates in retrieval). PDF is rejected.
    """
    raw = await file.read()
    service = DocumentService(db)
    doc = await service.upload(
        user,
        filename=file.filename or "upload",
        raw=raw,
        course_id=course_id or None,
        knowledge_point_id=knowledge_point_id or None,
        scope_type=scope_type or None,
    )
    meta = await enrich_documents(db, [doc])
    ct, kt = meta.get(doc.id, (None, None))
    return document_out(doc, course_title=ct, knowledge_point_title=kt)


@router.get("/summary", response_model=KnowledgeBaseSummaryOut)
async def knowledge_base_summary(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Dashboard counters for the personal knowledge base."""
    summary = await DocumentService(db).knowledge_base_summary(user.id)
    meta = await enrich_documents(db, summary["recent"])
    return KnowledgeBaseSummaryOut(
        document_count=summary["document_count"],
        chunk_count=summary["chunk_count"],
        ready_count=summary["ready_count"],
        processing_count=summary["processing_count"],
        failed_count=summary["failed_count"],
        status_counts=summary["status_counts"],
        scope_counts=summary["scope_counts"],
        recent=[
            document_out(d, course_title=meta.get(d.id, (None, None))[0], knowledge_point_title=meta.get(d.id, (None, None))[1])
            for d in summary["recent"]
        ],
    )


@router.get("", response_model=list[DocumentOut])
async def list_documents(
    course_id: str | None = Query(default=None),
    scope: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if course_id:
        course = await CourseRepository(db).get_plain(course_id)
        if course is None:
            raise NotFoundError("课程不存在")
        if not course_visible_to(course, user):
            raise ForbiddenError("无权访问该课程的资料")
    if scope is not None and scope not in ("personal", "course", "knowledge_point"):
        raise ValidationError("scope 仅支持 personal / course / knowledge_point")
    docs = await DocumentService(db).list_documents(user.id, course_id, scope=scope)
    meta = await enrich_documents(db, docs)
    return [
        document_out(d, course_title=meta.get(d.id, (None, None))[0], knowledge_point_title=meta.get(d.id, (None, None))[1])
        for d in docs
    ]


@router.get("/status", summary="Embedding service status (no secrets)")
async def embedding_status_view():
    from app.services.embedding_provider import embedding_status

    return embedding_status()


@router.get("/{document_id}", response_model=DocumentDetailOut)
async def get_document(
    document_id: str,
    include_chunks: bool = Query(default=False),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    doc, chunks = await DocumentService(db).get_detail(user, document_id, include_chunks=include_chunks)
    meta = await enrich_documents(db, [doc])
    ct, kt = meta.get(doc.id, (None, None))
    out = DocumentDetailOut(
        **document_out(doc, course_title=ct, knowledge_point_title=kt).model_dump(),
        chunks=[chunk_out(c) for c in chunks],
    )
    return out


@router.delete("/{document_id}")
async def delete_document(
    document_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await DocumentService(db).delete(user, document_id)
    return {"ok": True, "id": document_id}


@router.post("/{document_id}/reindex", response_model=DocumentOut)
async def reindex_document(
    document_id: str,
    scope: str = Query(default="all"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    doc = await DocumentService(db).reindex(user, document_id, scope=scope)
    meta = await enrich_documents(db, [doc])
    ct, kt = meta.get(doc.id, (None, None))
    return document_out(doc, course_title=ct, knowledge_point_title=kt)


@router.post("/reindex-all", response_model=ReindexAllOut)
async def reindex_all_documents(
    background: BackgroundTasks,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Re-index all of the current user's ready/failed documents in the background."""
    if not embedding_provider_configured():
        raise EmbeddingNotConfiguredError()
    from app.core.database import SessionLocal

    service = DocumentService(db)
    queued_ids = await service.reindex_all(user.id)
    user_id = user.id

    async def _run(ids: list[str]) -> None:
        for doc_id in ids:
            async with SessionLocal() as bg_db:
                try:
                    await DocumentService(bg_db).reindex_for_user(user_id, doc_id, scope="all")
                except Exception:
                    logger.warning("background reindex failed for document %s", doc_id)

    if queued_ids:
        background.add_task(_run, queued_ids)
    return ReindexAllOut(queued=len(queued_ids), document_ids=queued_ids)
