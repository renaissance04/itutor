from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.core.config import settings
from app.core.errors import ForbiddenError, NotFoundError, ValidationError
from app.knowledge.retriever import Chunk, build_chunks_from_text, extract_text
from app.knowledge.service import CourseKnowledgeService
from app.models.course import Course
from app.models.user import User
from app.repositories.courses import CourseRepository

router = APIRouter(prefix="/knowledge", tags=["knowledge (deprecated: use /api/documents & /api/retrieval)"], deprecated=True)
# Legacy in-memory demo endpoints kept for backward compatibility only.
# RAG 2.0 lives in app/api/routes_documents.py and app/knowledge/retrieval_service.py.

ALLOWED_EXT = (".pdf", ".md", ".txt", ".docx")

# In-memory document store for the demo/Phase-6 seed (chunks per course).
# NOTE: this store is process-local, not persistent and NOT surfaced to AI
# tutoring. It is kept for offline inspection only; access is restricted to
# the uploader so one account can never read another account's materials.
# Chunks are stored per (course_id, owner_id) to prevent cross-user leakage.
_documents: dict[tuple[str, str], list[Chunk]] = {}


def _course_visible_to(course: Course | None, user: User) -> bool:
    """Same visibility rule as the courses API: published courses are visible
    to everyone; drafts only to their owner. Return False when unknown."""
    if course is None:
        return False
    if course.published:
        return True
    return course.owner_teacher_id == user.id


@router.post("/upload")
async def upload_material(
    file: UploadFile = File(...),
    course_id: str = Form(...),
    knowledge_point_id: str | None = Form(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    name = (file.filename or "").lower()
    if not name.endswith(ALLOWED_EXT):
        raise ValidationError("仅支持 PDF / Markdown / TXT / DOCX 文件")
    raw = await file.read()
    if len(raw) > settings.upload_max_mb * 1024 * 1024:
        raise ValidationError(f"文件大小不能超过 {settings.upload_max_mb}MB")
    course = await CourseRepository(db).get_plain(course_id)
    if course is None or not _course_visible_to(course, user):
        raise ForbiddenError("只能为自己的课程上传资料")
    text = extract_text(name, raw)
    if not text.strip():
        raise ValidationError("无法从文件中提取文本")
    service = CourseKnowledgeService()
    chunks = build_chunks_from_text(
        service.retriever,
        source=f"upload:{file.filename}",
        text=text,
        course_id=course_id,
        knowledge_point_id=knowledge_point_id,
    )
    _documents.setdefault((course_id, user.id), []).extend(chunks)
    return {"filename": file.filename, "chunks": len(chunks)}


@router.get("/search")
async def search(
    q: str,
    course_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Owner-scoped lexical retrieval over in-memory uploads (not RAG).

    Only the caller's own uploads for this course are ever searched, so a
    logged-in account can never read another account's uploaded material.
    """
    course = await CourseRepository(db).get_plain(course_id)
    if not _course_visible_to(course, user):
        raise ForbiddenError("无权访问该课程的资料")
    service = CourseKnowledgeService()
    chunks: list[Chunk] = list(_documents.get((course_id, user.id), []))
    results = service.retriever.retrieve(q, chunks, top_k=5, course_id=course_id)
    return {
        "query": q,
        "results": [
            {"content": c.content, "source": c.source, "score": c.score} for c in results
        ],
    }


def clear_documents() -> None:
    _documents.clear()
