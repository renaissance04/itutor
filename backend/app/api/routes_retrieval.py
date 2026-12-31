from __future__ import annotations

"""Retrieval debug / preview endpoint (shares RetrievalService with AI tutor)."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.core.errors import EmbeddingFailedError, EmbeddingNotConfiguredError, ForbiddenError, NotFoundError
from app.knowledge.document_service import course_visible_to
from app.knowledge.retrieval_service import RetrievalService
from app.models.user import User
from app.repositories.courses import CourseRepository
from app.schemas.knowledge import RetrievalSearchIn, RetrievalSearchOut, RetrievedChunkOut

router = APIRouter(prefix="/retrieval", tags=["retrieval"])


async def _run_search(
    *,
    user: User,
    db: AsyncSession,
    query: str,
    course_id: str | None,
    knowledge_point_id: str | None,
    chapter_id: str | None,
    document_id: str | None,
    top_k: int | None,
    min_score: float | None = None,
    include_personal: bool = False,
) -> RetrievalSearchOut:
    if course_id:
        course = await CourseRepository(db).get_plain(course_id)
        if course is None:
            raise NotFoundError("课程不存在")
        if not course_visible_to(course, user):
            raise ForbiddenError("无权检索该课程的资料")
    if document_id and not course_id:
        # document-scoped search: the document must belong to the caller
        from app.knowledge.document_service import DocumentService

        await DocumentService(db).get_owned(user.id, document_id)
    service = RetrievalService(db)
    outcome = await service.search(
        user_id=user.id,
        query=query,
        course_id=course_id,
        knowledge_point_id=knowledge_point_id,
        chapter_id=chapter_id,
        document_id=document_id,
        top_k=top_k,
        min_score=min_score,
        include_personal=include_personal,
    )
    if not outcome.ok:
        if outcome.error_kind == "embedding_not_configured":
            raise EmbeddingNotConfiguredError(outcome.error_message or "向量检索服务尚未配置")
        raise EmbeddingFailedError(outcome.error_message or "Embedding 调用失败", error_kind=outcome.error_kind or "error")
    return RetrievalSearchOut(
        query=outcome.query,
        results=[
            RetrievedChunkOut(
                chunk_id=r.chunk_id,
                document_id=r.document_id,
                source=r.source,
                heading_path=r.heading_path,
                chunk_type=r.chunk_type,
                snippet=r.snippet,
                score=r.score,
                position=r.position,
                scope_type=r.scope_type,
                scope_label=r.scope_label,
                course_id=r.course_id,
                course_title=r.course_title,
                knowledge_point_title=r.knowledge_point_title,
            )
            for r in outcome.results
        ],
        top_k=outcome.top_k,
        min_score=outcome.min_score,
        message=outcome.message,
        scopes=outcome.scopes,
        scope_counts=outcome.scope_counts,
    )


@router.post("/search", response_model=RetrievalSearchOut)
async def search_retrieval(
    payload: RetrievalSearchIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await _run_search(
        user=user,
        db=db,
        query=payload.query,
        course_id=payload.course_id,
        knowledge_point_id=payload.knowledge_point_id,
        chapter_id=payload.chapter_id,
        document_id=payload.document_id,
        top_k=payload.top_k,
        min_score=payload.min_score,
        include_personal=payload.include_personal,
    )


@router.get("/search", response_model=RetrievalSearchOut)
async def search_retrieval_get(
    q: str = Query(min_length=1, max_length=2000),
    course_id: str | None = Query(default=None),
    knowledge_point_id: str | None = Query(default=None),
    chapter_id: str | None = Query(default=None),
    document_id: str | None = Query(default=None),
    top_k: int | None = Query(default=None, ge=1, le=20),
    min_score: float | None = Query(default=None, ge=0.0, le=1.0),
    include_personal: bool = Query(default=False),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await _run_search(
        user=user,
        db=db,
        query=q,
        course_id=course_id,
        knowledge_point_id=knowledge_point_id,
        chapter_id=chapter_id,
        document_id=document_id,
        top_k=top_k,
        min_score=min_score,
        include_personal=include_personal,
    )
