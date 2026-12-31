from __future__ import annotations

"""Document lifecycle: upload → parse → chunk → embed → ready.

State machine (see docs/RAG2_DESIGN.md §4.5)::

    uploaded → parsing → parsed → indexing → ready
                   ↘ any failure → failed (error_message kept)

Rules:

* ``user_id`` is the first isolation key for every read/write/delete;
* only ``status='ready'`` documents are retrievable — an upload is NOT an
  index success;
* every failure (parse, embedding, dimension mismatch, empty vectors) leaves
  the document in ``failed`` with an explicit message; no fake vectors and no
  partial embedding rows are ever written.
"""

import hashlib
import logging
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import (
    ConflictError,
    EmbeddingFailedError,
    EmbeddingNotConfiguredError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from app.knowledge.chunking import ChunkDraft, chunk_document
from app.knowledge.parsers import ParseError, SUPPORTED_EXTENSIONS, NormalizedDocument, parse_document
from app.knowledge.scope import SCOPE_COURSE, SCOPE_KNOWLEDGE_POINT, SCOPE_PERSONAL, is_valid_scope
from app.models.course import Course, KnowledgePoint
from app.models.knowledge import Document, DocumentChunk, Embedding
from app.models.user import User
from app.repositories.courses import CourseRepository
from app.knowledge.vector_store import pack_vector
from app.services.embedding_provider import EmbeddingProvider

logger = logging.getLogger(__name__)

STATUS_UPLOADED = "uploaded"
STATUS_PARSING = "parsing"
STATUS_PARSED = "parsed"
STATUS_INDEXING = "indexing"
STATUS_READY = "ready"
STATUS_FAILED = "failed"

PENDING_STATUSES = (STATUS_UPLOADED, STATUS_PARSING, STATUS_PARSED, STATUS_INDEXING)
REINDEX_SCOPES = ("all", "parse", "embedding")


def _storage_root() -> Path:
    root = Path(settings.upload_dir)
    if not root.is_absolute():
        root = Path.cwd() / root
    return root


def _safe_name(filename: str) -> str:
    name = Path(filename or "upload").name
    return name[:200] or "upload"


def _file_type(filename: str) -> str:
    low = (filename or "").lower()
    if low.endswith(".txt"):
        return "txt"
    if low.endswith(".md") or low.endswith(".markdown"):
        return "md"
    if low.endswith(".docx"):
        return "docx"
    # keep the extension so the rejection message can name it
    return Path(low).suffix.lstrip(".")[:16] or "unknown"


def course_visible_to(course: Course | None, user: User) -> bool:
    """Same visibility rule as the courses API: published courses are visible
    to everyone; drafts only to their owner."""
    if course is None:
        return False
    if course.published:
        return True
    return course.owner_teacher_id == user.id


class DocumentService:
    def __init__(
        self,
        db: AsyncSession,
        *,
        embedding_provider: EmbeddingProvider | None = None,
    ) -> None:
        self.db = db
        self._embedding_provider = embedding_provider

    # ------------------------------------------------------------------ helpers
    def _provider(self) -> EmbeddingProvider:
        return self._embedding_provider or EmbeddingProvider()

    async def _owned_document(self, user_id: str, document_id: str) -> Document:
        res = await self.db.execute(
            select(Document).where(
                Document.id == document_id,
                Document.user_id == user_id,
                Document.is_deleted.is_(False),
            )
        )
        doc = res.scalar_one_or_none()
        if doc is None:
            # 404 (not 403) so other users' ids are not confirmed to exist
            raise NotFoundError("文档不存在")
        return doc

    # ------------------------------------------------------------------ upload
    async def upload(
        self,
        user: User,
        *,
        filename: str,
        raw: bytes,
        course_id: str | None = None,
        knowledge_point_id: str | None = None,
        scope_type: str | None = None,
    ) -> Document:
        """Register + parse + chunk + embed a document synchronously.

        Scope rules (personal knowledge base):
        * no ``course_id`` -> ``personal`` (个人通用知识库, not tied to any course);
        * ``course_id`` only -> ``course`` (课程知识库);
        * ``course_id`` + ``knowledge_point_id`` -> ``knowledge_point`` (知识点资料).

        Raises for pre-flight rejections (format, size, visibility, scope
        mismatch, embedding not configured). Parse/embedding failures keep the
        document row with ``status='failed'`` and its error, so the user can retry.
        """
        safe_name = _safe_name(filename)
        file_type = _file_type(safe_name)
        if not safe_name.lower().endswith(SUPPORTED_EXTENSIONS):
            raise ValidationError("仅支持 TXT / Markdown / DOCX 三种文件格式（阶段一不支持 PDF）")
        max_bytes = settings.upload_max_mb * 1024 * 1024
        if len(raw) == 0:
            raise ValidationError("文件为空，无法上传")
        if len(raw) > max_bytes:
            raise ValidationError(f"文件大小不能超过 {settings.upload_max_mb}MB")

        course_id = (course_id or "").strip() or None
        knowledge_point_id = (knowledge_point_id or "").strip() or None
        scope_type = (scope_type or "").strip() or None

        # ---- resolve and validate the scope -------------------------------
        if knowledge_point_id and not course_id:
            raise ValidationError("关联知识点时必须同时选择所属课程")
        if not course_id:
            if scope_type and scope_type != SCOPE_PERSONAL:
                raise ValidationError("未选择课程时资料只能进入个人通用知识库")
            resolved_scope = SCOPE_PERSONAL
        else:
            if scope_type == SCOPE_PERSONAL:
                raise ValidationError("个人通用知识库资料不能关联课程；如需放入课程请使用课程知识库作用域")
            resolved_scope = SCOPE_KNOWLEDGE_POINT if knowledge_point_id else SCOPE_COURSE

        if course_id:
            course = await CourseRepository(self.db).get_plain(course_id)
            if course is None:
                raise NotFoundError("课程不存在")
            if not course_visible_to(course, user):
                raise ForbiddenError("只能向自己可见的课程上传资料")

        if knowledge_point_id:
            kp = await CourseRepository(self.db).get_knowledge_point(knowledge_point_id)
            if kp is None or kp.course_id != course_id:
                raise ValidationError("知识点不存在或不属于该课程")

        if not self._provider().configured:
            # explicit error instead of silently skipping vectorization
            raise EmbeddingNotConfiguredError()

        sha256 = hashlib.sha256(raw).hexdigest()
        existing = await self._find_by_hash(user.id, course_id, sha256)
        if existing is not None:
            if existing.status != STATUS_FAILED:
                return existing  # idempotent: same content already uploaded
            # failed previous attempt with identical content -> retry in place
            existing.filename = safe_name
            existing.file_size = len(raw)
            existing.file_type = file_type
            existing.knowledge_point_id = knowledge_point_id
            existing.scope_type = resolved_scope
            await self.db.flush()
            return await self.process(existing, raw=raw)

        doc = Document(
            user_id=user.id,
            scope_type=resolved_scope,
            course_id=course_id,
            knowledge_point_id=knowledge_point_id,
            filename=safe_name,
            file_type=file_type,
            file_size=len(raw),
            sha256=sha256,
            status=STATUS_UPLOADED,
            parse_status="pending",
            embedding_status="pending",
        )
        self.db.add(doc)
        await self.db.flush()
        return await self.process(doc, raw=raw)

    async def _find_by_hash(self, user_id: str, course_id: str | None, sha256: str) -> Document | None:
        course_clause = (
            Document.course_id.is_(None) if course_id is None else Document.course_id == course_id
        )
        res = await self.db.execute(
            select(Document).where(
                Document.user_id == user_id,
                course_clause,
                Document.sha256 == sha256,
                Document.is_deleted.is_(False),
            )
        )
        return res.scalar_one_or_none()

    # ------------------------------------------------------------------ process
    async def process(self, doc: Document, *, raw: bytes | None = None) -> Document:
        """Parse → chunk → embed → persist. Commits at the end."""
        raw_bytes = raw
        if raw_bytes is None:
            raw_bytes = self._read_stored(doc)
        if raw_bytes is None:
            return await self._fail(doc, parse_status="failed", message="原始文件不存在，无法处理，请重新上传")

        # 1) parse
        doc.status = STATUS_PARSING
        doc.parse_status = "parsing"
        doc.error_message = None
        await self.db.flush()
        try:
            normalized: NormalizedDocument = parse_document(doc.filename, raw_bytes, document_id=doc.id)
        except ParseError as exc:
            return await self._fail(doc, parse_status="failed", message=str(exc), raw=raw)
        except Exception as exc:  # unexpected parser bug — still explicit
            logger.exception("document parse crashed: %s", doc.id)
            return await self._fail(doc, parse_status="failed", message=f"文档解析失败：{type(exc).__name__}", raw=raw)

        doc.parse_status = "parsed"
        doc.status = STATUS_PARSED
        await self.db.flush()

        # 2) chunk
        drafts = chunk_document(normalized, max_chars=settings.chunk_max_chars)
        drafts = [d for d in drafts if d.content.strip()]
        if not drafts:
            return await self._fail(doc, parse_status="failed", message="文档没有可检索的文本内容", raw=raw)

        # 3) embed (all-or-nothing: nothing is persisted on failure)
        provider = self._provider()
        doc.status = STATUS_INDEXING
        doc.embedding_status = "indexing"
        await self.db.flush()
        result = await provider.embed_batch([d.embed_text or d.content for d in drafts])
        if not result.ok:
            return await self._fail(
                doc,
                parse_status=doc.parse_status,
                embedding_status="failed",
                message=result.error_message or "文档向量化失败",
                raw=raw,
            )

        expected_dim = int(settings.embedding_dimensions or 0)
        if expected_dim and result.dim != expected_dim:
            return await self._fail(
                doc,
                parse_status=doc.parse_status,
                embedding_status="failed",
                message=f"Embedding 维度不符（期望 {expected_dim}，实际 {result.dim}）",
                raw=raw,
            )
        if len(result.vectors) != len(drafts) or any(len(v) != result.dim for v in result.vectors):
            return await self._fail(
                doc,
                parse_status=doc.parse_status,
                embedding_status="failed",
                message="Embedding 返回数量或维度与分块不一致",
                raw=raw,
            )

        # 4) persist: drop old chunks/embeddings (FK CASCADE removes embeddings)
        await self._delete_chunks(doc.id)
        for draft in drafts:
            chunk = self._chunk_from_draft(doc, draft)
            self.db.add(chunk)
            await self.db.flush()
            self.db.add(
                Embedding(
                    chunk_id=chunk.id,
                    user_id=doc.user_id,
                    document_id=doc.id,
                    model=result.model or provider.model,
                    dimensions=result.dim,
                    embedding=pack_vector(result.vectors[draft.chunk_index]),
                    content_hash=draft.content_hash,
                )
            )
        self._store_file(doc, raw_bytes)
        doc.chunk_count = len(drafts)
        doc.embedding_model = result.model or provider.model
        doc.embedding_dimensions = result.dim
        doc.parse_status = "parsed"
        doc.embedding_status = "done"
        doc.status = STATUS_READY
        doc.error_message = None
        await self.db.flush()
        await self.db.commit()
        logger.info(
            "document indexed: id=%s chunks=%d dim=%d model=%s",
            doc.id, len(drafts), result.dim, doc.embedding_model,
        )
        return doc

    def _read_stored(self, doc: Document) -> bytes | None:
        if not doc.storage_path:
            return None
        path = Path(doc.storage_path)
        if not path.is_absolute():
            path = _storage_root() / doc.user_id / doc.id / path.name
        if not path.exists():
            return None
        return path.read_bytes()

    def _store_file(self, doc: Document, raw: bytes) -> None:
        try:
            root = _storage_root() / doc.user_id / doc.id
            root.mkdir(parents=True, exist_ok=True)
            dest = root / f"{doc.sha256[:16]}_{doc.file_type}"
            dest.write_bytes(raw)
            doc.storage_path = str(dest)
        except Exception:  # storage is a convenience; the DB copy is authoritative
            logger.warning("could not persist original file for document %s", doc.id)

    def _chunk_from_draft(self, doc: Document, draft: ChunkDraft) -> DocumentChunk:
        return DocumentChunk(
            document_id=doc.id,
            user_id=doc.user_id,
            scope_type=doc.scope_type,
            course_id=doc.course_id,
            knowledge_point_id=doc.knowledge_point_id,
            chunk_index=draft.chunk_index,
            content=draft.content,
            heading_path=(" > ".join(draft.heading_path))[:500] if draft.heading_path else None,
            chunk_type=draft.chunk_type,
            char_count=draft.char_count,
            content_hash=draft.content_hash,
            source_position=draft.source_position,
            paragraph_index=draft.paragraph_index,
        )

    async def _delete_chunks(self, document_id: str) -> None:
        # Embeddings are a BaseModel (soft-delete mapped): delete them explicitly,
        # otherwise orphan rows stay behind after chunks are hard-deleted.
        res_e = await self.db.execute(select(Embedding).where(Embedding.document_id == document_id))
        for emb in res_e.scalars().all():
            await self.db.delete(emb)
        res = await self.db.execute(select(DocumentChunk).where(DocumentChunk.document_id == document_id))
        for chunk in res.scalars().all():
            await self.db.delete(chunk)
        await self.db.flush()

    async def _fail(
        self,
        doc: Document,
        *,
        parse_status: str | None = None,
        embedding_status: str | None = None,
        message: str,
        raw: bytes | None = None,
    ) -> Document:
        if raw is not None:
            # keep the original bytes so the user can retry (reindex) later
            self._store_file(doc, raw)
        # failed documents are never retrievable: remove any partial index rows
        await self._delete_chunks(doc.id)
        doc.chunk_count = 0
        doc.status = STATUS_FAILED
        if parse_status is not None:
            doc.parse_status = parse_status
        if embedding_status is not None:
            doc.embedding_status = embedding_status
        if doc.parse_status == "failed":
            doc.embedding_status = "skipped"
        elif doc.embedding_status not in ("failed", "done"):
            doc.embedding_status = "failed"
        doc.error_message = (message or "处理失败")[:500]
        await self.db.flush()
        await self.db.commit()
        logger.warning("document failed: id=%s message=%s", doc.id, doc.error_message)
        return doc

    # ------------------------------------------------------------------ read
    async def list_documents(
        self,
        user_id: str,
        course_id: str | None = None,
        *,
        scope: str | None = None,
    ) -> list[Document]:
        stmt = select(Document).where(Document.user_id == user_id, Document.is_deleted.is_(False))
        if course_id:
            stmt = stmt.where(Document.course_id == course_id)
        if scope == SCOPE_PERSONAL:
            stmt = stmt.where(Document.scope_type == SCOPE_PERSONAL)
        elif scope == SCOPE_COURSE:
            stmt = stmt.where(Document.scope_type == SCOPE_COURSE)
        elif scope == SCOPE_KNOWLEDGE_POINT:
            stmt = stmt.where(Document.scope_type == SCOPE_KNOWLEDGE_POINT)
        stmt = stmt.order_by(Document.created_at.desc())
        res = await self.db.execute(stmt)
        return list(res.scalars().all())

    async def knowledge_base_summary(self, user_id: str) -> dict:
        """Aggregate the user's personal knowledge base for the dashboard."""
        base = select(Document).where(Document.user_id == user_id, Document.is_deleted.is_(False))
        docs = list((await self.db.execute(base)).scalars().all())
        counts = {"personal": 0, SCOPE_COURSE: 0, SCOPE_KNOWLEDGE_POINT: 0}
        status_counts: dict[str, int] = {}
        chunks_total = 0
        for d in docs:
            scope = d.scope_type or SCOPE_COURSE
            counts[scope] = counts.get(scope, 0) + 1
            status_counts[d.status] = status_counts.get(d.status, 0) + 1
            chunks_total += int(d.chunk_count or 0)
        ready = status_counts.get(STATUS_READY, 0)
        failed = status_counts.get(STATUS_FAILED, 0)
        processing = sum(status_counts.get(s, 0) for s in PENDING_STATUSES)
        return {
            "document_count": len(docs),
            "chunk_count": chunks_total,
            "ready_count": ready,
            "processing_count": processing,
            "failed_count": failed,
            "status_counts": status_counts,
            "scope_counts": counts,
            "recent": docs[:5],
        }

    async def get_detail(self, user: User, document_id: str, *, include_chunks: bool = False) -> tuple[Document, list[DocumentChunk]]:
        doc = await self._owned_document(user.id, document_id)
        chunks: list[DocumentChunk] = []
        if include_chunks:
            res = await self.db.execute(
                select(DocumentChunk)
                .where(DocumentChunk.document_id == doc.id, DocumentChunk.user_id == user.id)
                .order_by(DocumentChunk.chunk_index.asc())
            )
            chunks = list(res.scalars().all())
        return doc, chunks

    async def get_owned(self, user_id: str, document_id: str) -> Document:
        return await self._owned_document(user_id, document_id)

    # ------------------------------------------------------------------ delete
    async def delete(self, user: User, document_id: str) -> None:
        doc = await self._owned_document(user.id, document_id)
        await self._delete_chunks(doc.id)
        if doc.storage_path:
            try:
                path = Path(doc.storage_path)
                if path.exists():
                    path.unlink()
            except Exception:
                logger.warning("could not delete stored file for document %s", doc.id)
        doc.is_deleted = True
        doc.chunk_count = 0
        doc.status = "deleted"
        await self.db.flush()
        await self.db.commit()

    # ------------------------------------------------------------------ reindex
    async def reindex(self, user: User, document_id: str, *, scope: str = "all") -> Document:
        return await self.reindex_for_user(user.id, document_id, scope=scope)

    async def reindex_for_user(self, user_id: str, document_id: str, *, scope: str = "all") -> Document:
        if scope not in REINDEX_SCOPES:
            raise ValidationError("scope 仅支持 all / parse / embedding")
        doc = await self._owned_document(user_id, document_id)
        if not self._provider().configured:
            raise EmbeddingNotConfiguredError()
        if scope == "embedding":
            if doc.parse_status != "parsed" or doc.status != STATUS_READY:
                raise ConflictError("文档尚未成功解析，无法仅重建向量；请使用 scope=all 重新索引")
            res = await self.db.execute(
                select(DocumentChunk)
                .where(DocumentChunk.document_id == doc.id)
                .order_by(DocumentChunk.chunk_index.asc())
            )
            chunks = list(res.scalars().all())
            if not chunks:
                raise ConflictError("文档没有分块，无法重建向量")
            provider = self._provider()
            texts = [build_embed_text_from_str(c.heading_path, c.content) for c in chunks]
            result = await provider.embed_batch(texts)
            if not result.ok:
                raise EmbeddingFailedError(result.error_message or "Embedding 调用失败", error_kind=result.error_kind or "error")
            expected_dim = int(settings.embedding_dimensions or 0)
            if (expected_dim and result.dim != expected_dim) or len(result.vectors) != len(chunks):
                raise EmbeddingFailedError("Embedding 返回维度或数量与分块不一致", error_kind="dim_mismatch")
            res_e = await self.db.execute(select(Embedding).where(Embedding.document_id == doc.id))
            for e in res_e.scalars().all():
                await self.db.delete(e)
            await self.db.flush()
            for chunk, vec in zip(chunks, result.vectors):
                self.db.add(
                    Embedding(
                        chunk_id=chunk.id,
                        user_id=doc.user_id,
                        document_id=doc.id,
                        model=result.model or provider.model,
                        dimensions=result.dim,
                        embedding=pack_vector(vec),
                        content_hash=chunk.content_hash,
                    )
                )
            doc.embedding_model = result.model or provider.model
            doc.embedding_dimensions = result.dim
            doc.embedding_status = "done"
            doc.status = STATUS_READY
            doc.error_message = None
            await self.db.flush()
            await self.db.commit()
            return doc

        raw = self._read_stored(doc)
        if raw is None:
            # Original bytes are gone (e.g. upload dir cleaned): ask for re-upload
            raise ConflictError("原始文件已不存在，请删除后重新上传")
        doc.status = STATUS_UPLOADED
        doc.embedding_model = None
        doc.embedding_dimensions = None
        doc.embedding_status = "pending"
        doc.parse_status = "pending"
        return await self.process(doc, raw=raw)

    async def reindex_all(self, user_id: str) -> list[str]:
        """Reindex every ready/failed document of the current user (model switch)."""
        if not self._provider().configured:
            raise EmbeddingNotConfiguredError()
        res = await self.db.execute(
            select(Document).where(Document.user_id == user_id, Document.is_deleted.is_(False))
        )
        docs = list(res.scalars().all())
        queued: list[str] = []
        for doc in docs:
            if self._read_stored(doc) is None:
                continue
            if doc.status == STATUS_READY or doc.status == STATUS_FAILED:
                queued.append(doc.id)
        return queued

    async def status_counts(self, user_id: str, course_id: str | None = None) -> dict[str, int]:
        stmt = (
            select(Document.status, func.count(Document.id))
            .where(Document.user_id == user_id, Document.is_deleted.is_(False))
            .group_by(Document.status)
        )
        if course_id:
            stmt = stmt.where(Document.course_id == course_id)
        res = await self.db.execute(stmt)
        return {row[0]: int(row[1]) for row in res.all()}


def build_embed_text_from_str(heading_path: str | None, content: str) -> str:
    if heading_path:
        return f"{heading_path}\n{content}"
    return content
