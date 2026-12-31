from __future__ import annotations

"""Vector retrieval service (RAG 2.0 phase 3).

Pipeline: query embedding → SQL metadata filtering (user_id first key) →
cosine Top-K → min-score threshold → de-dup → RetrievedChunk list.

Hard rules (docs/RAG2_DESIGN.md §6/§7):

* retrieval NEVER falls back to keyword search when embedding fails; callers
  receive an explicit ``RetrievalOutcome.error`` and must say "未检索到资料";
* an empty result is a legitimate outcome — nothing is fabricated;
* only chunks of the current user's ``ready`` documents are ever candidates.
"""

import logging
from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from sqlalchemy import select

from app.core.config import settings
from app.knowledge.chunking import make_snippet
from app.knowledge.scope import (
    SCOPE_COURSE,
    SCOPE_KNOWLEDGE_POINT,
    SCOPE_LABELS,
    SCOPE_PERSONAL,
    SCOPE_PRIORITY,
)
from app.knowledge.vector_store import SqliteVectorStore, VectorFilter, VectorHit
from app.models.course import Course, KnowledgePoint
from app.services.embedding_provider import EmbeddingProvider, EmbeddingResult

logger = logging.getLogger(__name__)


@dataclass
class RetrievedChunk:
    chunk_id: str
    document_id: str
    source: str  # filename
    heading_path: str
    chunk_type: str
    snippet: str
    content: str
    score: float
    position: dict | None = None
    knowledge_point_id: str | None = None
    # personal / course / knowledge_point (see app.knowledge.scope)
    scope_type: str = SCOPE_COURSE
    course_id: str | None = None
    course_title: str | None = None
    knowledge_point_title: str | None = None
    scope_label: str = ""
    # embedding model used for this chunk (must match the query model)
    embedding_model: str = ""

    def to_citation(self) -> dict:
        return {
            "chunk_id": self.chunk_id,
            "document_id": self.document_id,
            "source": self.source,
            "heading_path": self.heading_path,
            "snippet": self.snippet,
            "score": self.score,
            "position": self.position,
            "scope_type": self.scope_type,
            "scope_label": self.scope_label or SCOPE_LABELS.get(self.scope_type, self.scope_type),
            "course_id": self.course_id,
            "course_title": self.course_title,
            "knowledge_point_title": self.knowledge_point_title,
        }


@dataclass
class RetrievalOutcome:
    query: str
    results: list[RetrievedChunk] = field(default_factory=list)
    ok: bool = True
    scopes: list[str] = field(default_factory=list)
    scope_counts: dict[str, int] = field(default_factory=dict)
    error_kind: str | None = None  # embedding_not_configured / embedding_failed / ...
    error_message: str | None = None
    message: str | None = None
    top_k: int = 0
    min_score: float = 0.0

    @property
    def citations(self) -> list[dict]:
        return [r.to_citation() for r in self.results]


class Reranker:
    """Hook for future rerank stages (phase 2+). Phase 1: identity."""

    async def rerank(self, query: str, chunks: list[RetrievedChunk], top_k: int) -> list[RetrievedChunk]:
        return chunks[:top_k]


class RetrievalService:
    def __init__(
        self,
        db: AsyncSession,
        *,
        embedding_provider: EmbeddingProvider | None = None,
        reranker: Reranker | None = None,
    ) -> None:
        self.db = db
        self._embedding_provider = embedding_provider
        self.reranker = reranker

    def _provider(self) -> EmbeddingProvider:
        return self._embedding_provider or EmbeddingProvider()

    async def search(
        self,
        *,
        user_id: str,
        query: str,
        course_id: str | None = None,
        knowledge_point_id: str | None = None,
        chapter_id: str | None = None,
        document_id: str | None = None,
        top_k: int | None = None,
        min_score: float | None = None,
        include_personal: bool = False,
        scope_prefix: bool = True,
    ) -> RetrievalOutcome:
        """Unified retrieval across candidate scopes.

        Explicit filters (``document_id`` / ``chapter_id``) keep their exact
        meaning. For an AI Tutor turn (``course_id`` / ``knowledge_point_id``)
        the candidate ranges are resolved in priority order inside this single
        service call:

        1. 当前知识点资料 (knowledge_point scope chunks linked to the kp;
           course-scope material without a knowledge point is inherited);
        2. 当前课程资料 (course-scope chunks of the course; other knowledge-point
           chunks of that course still participate by score);
        3. 个人通用知识库 (``scope_type='personal'`` chunks of the owner, when
           ``include_personal`` is set).

        Every range is executed with its own SQL predicate set, then merged,
        threshold-filtered and de-duplicated by ``(content_hash, scope_type)``
        so the same text in a knowledge-point document and in a personal
        document stays distinguishable, while exact duplicates inside one
        scope collapse. ``top_k`` is applied after merging.
        """
        q = (query or "").strip()
        k = max(1, min(int(top_k or settings.embedding_top_k or 6), 50))
        threshold = float(settings.embedding_min_score if min_score is None else min_score)
        outcome = RetrievalOutcome(query=q, top_k=k, min_score=threshold)
        if not q:
            outcome.message = "未检索到相关资料"
            return outcome

        provider = self._provider()
        if not provider.configured:
            outcome.ok = False
            outcome.error_kind = "embedding_not_configured"
            outcome.error_message = "向量检索服务尚未配置"
            return outcome

        emb: EmbeddingResult = await provider.embed_text(q)
        if not emb.ok:
            outcome.ok = False
            outcome.error_kind = emb.error_kind or "embedding_failed"
            outcome.error_message = emb.error_message or "查询向量化失败"
            return outcome

        store = SqliteVectorStore(self.db)

        # ---- build candidate filter sets ----------------------------------
        filters: list[VectorFilter] = []
        if document_id or chapter_id:
            filters.append(
                VectorFilter(
                    user_id=user_id,
                    course_id=course_id,
                    knowledge_point_id=knowledge_point_id,
                    chapter_id=chapter_id,
                    document_id=document_id,
                    model=emb.model,
                )
            )
        elif course_id and knowledge_point_id:
            # 1) 当前知识点资料：链接到该知识点的知识点资料 + 该课程无知识点的课程资料
            #    （知识点继承规则：知识点资料按所属知识点参与，课程级无知识点资料对该课程
            #    所有知识点可见；同课程其他知识点的资料不参与该知识点的检索，避免越界）
            filters.append(
                VectorFilter(
                    user_id=user_id,
                    course_id=course_id,
                    knowledge_point_id=knowledge_point_id,
                    scope_type=SCOPE_KNOWLEDGE_POINT,
                    model=emb.model,
                )
            )
            filters.append(
                VectorFilter(
                    user_id=user_id,
                    course_id=course_id,
                    knowledge_point_id=knowledge_point_id,
                    scope_type=SCOPE_COURSE,
                    model=emb.model,
                )
            )
            if include_personal:
                # 2) 个人通用知识库（不依赖任何课程，个人资料跨课程可用）
                filters.append(
                    VectorFilter(user_id=user_id, scope_type=SCOPE_PERSONAL, model=emb.model)
                )
        elif course_id:
            filters.append(
                VectorFilter(user_id=user_id, course_id=course_id, model=emb.model)
            )
            if include_personal:
                filters.append(
                    VectorFilter(user_id=user_id, scope_type=SCOPE_PERSONAL, model=emb.model)
                )
        elif knowledge_point_id:
            # knowledge point without an explicit course: resolve its course
            kp = (
                await self.db.execute(select(KnowledgePoint).where(KnowledgePoint.id == knowledge_point_id))
            ).scalar_one_or_none()
            if kp is not None:
                filters.append(
                    VectorFilter(
                        user_id=user_id,
                        course_id=kp.course_id,
                        knowledge_point_id=knowledge_point_id,
                        scope_type=SCOPE_KNOWLEDGE_POINT,
                        model=emb.model,
                    )
                )
                filters.append(
                    VectorFilter(
                        user_id=user_id,
                        course_id=kp.course_id,
                        knowledge_point_id=knowledge_point_id,
                        scope_type=SCOPE_COURSE,
                        model=emb.model,
                    )
                )
            if include_personal:
                filters.append(
                    VectorFilter(user_id=user_id, scope_type=SCOPE_PERSONAL, model=emb.model)
                )
        else:
            # global search of the owner's own materials
            filters.append(VectorFilter(user_id=user_id, model=emb.model))

        # ---- execute each candidate range ---------------------------------
        merged: list[VectorHit] = []
        per_filter_cap = max(k * 3, 12)
        for filt in filters:
            hits = await store.search(emb.vectors[0], filt, per_filter_cap)
            merged.extend(hits)

        # ---- threshold + de-dup + priority fill ---------------------------
        # 1) 当前知识点资料 (scope_type=knowledge_point) is always kept first when a
        #    knowledge point context is given — "优先服务指定知识点的学习";
        # 2) remaining chunks (course library / other knowledge points / personal
        #    knowledge base) are ranked by score. Within one scope duplicates by
        #    content hash collapse (same text in two different scopes stays).
        current_kp = knowledge_point_id if (course_id and knowledge_point_id) else None
        filtered: list[RetrievedChunk] = []
        seen_hashes: set[tuple[str, str]] = set()
        seen_chunks: set[str] = set()

        def _eligible(hit: VectorHit) -> bool:
            if hit.score < threshold:
                return False
            key = (hit.content_hash, hit.scope_type)
            if key in seen_hashes:
                return False
            return True

        def _take(hit: VectorHit) -> None:
            seen_hashes.add((hit.content_hash, hit.scope_type))
            seen_chunks.add(hit.chunk_id)
            filtered.append(self._to_retrieved(hit))

        if current_kp:
            priority = [
                h for h in merged
                if h.scope_type == SCOPE_KNOWLEDGE_POINT and h.knowledge_point_id == current_kp
            ]
            priority.sort(key=lambda h: (-h.score, h.chunk_id))
            for hit in priority:
                if len(filtered) >= k:
                    break
                if _eligible(hit):
                    _take(hit)

        rest = [h for h in merged if h.chunk_id not in seen_chunks]
        rest.sort(key=lambda h: (-h.score, SCOPE_PRIORITY.get(h.scope_type, 9), h.chunk_id))
        for hit in rest:
            if len(filtered) >= k:
                break
            if _eligible(hit):
                _take(hit)

        if self.reranker is not None and filtered:
            filtered = await self.reranker.rerank(q, filtered, k)

        # ---- attach scope display metadata (course / kp titles) -----------
        await self._attach_scope_meta(filtered)
        for c in filtered:
            c.scope_label = SCOPE_LABELS.get(c.scope_type, c.scope_type)

        outcome.results = filtered
        outcome.scopes = sorted({c.scope_type for c in filtered}, key=lambda x: SCOPE_PRIORITY.get(x, 9))
        outcome.scope_counts = {s: sum(1 for c in filtered if c.scope_type == s) for s in outcome.scopes}
        if not filtered:
            outcome.message = "未检索到相关资料"
        return outcome

    async def _attach_scope_meta(self, chunks: list[RetrievedChunk]) -> None:
        """Fill course_title / knowledge_point_title for citations (small lookups)."""
        course_ids = {c.course_id for c in chunks if c.course_id}
        kp_ids = {c.knowledge_point_id for c in chunks if c.knowledge_point_id}
        course_map: dict[str, str] = {}
        kp_map: dict[str, str] = {}
        if course_ids:
            rows = await self.db.execute(select(Course.id, Course.title).where(Course.id.in_(course_ids)))
            course_map = {r[0]: r[1] for r in rows.all()}
        if kp_ids:
            rows = await self.db.execute(
                select(KnowledgePoint.id, KnowledgePoint.title).where(KnowledgePoint.id.in_(kp_ids))
            )
            kp_map = {r[0]: r[1] for r in rows.all()}
        for c in chunks:
            c.course_title = course_map.get(c.course_id) if c.course_id else None
            c.knowledge_point_title = kp_map.get(c.knowledge_point_id) if c.knowledge_point_id else None

    @staticmethod
    def _to_retrieved(hit: VectorHit) -> RetrievedChunk:
        heading = hit.heading_path or ""
        return RetrievedChunk(
            chunk_id=hit.chunk_id,
            document_id=hit.document_id,
            source=hit.filename,
            heading_path=heading,
            chunk_type=hit.chunk_type,
            snippet=make_snippet(hit.content),
            content=hit.content,
            score=hit.score,
            position=hit.source_position,
            knowledge_point_id=hit.knowledge_point_id,
            scope_type=hit.scope_type,
            course_id=hit.course_id,
            embedding_model=hit.embedding_model,
        )


# ---------------------------------------------------------------------------
# Prompt helpers (pure functions; shared by TutorService and future LangGraph)
# ---------------------------------------------------------------------------
def build_retrieval_block(
    chunks: list[RetrievedChunk],
    *,
    max_chunks: int | None = None,
    max_chars: int | None = None,
) -> str:
    """Render retrieved chunks as a numbered material block for the prompt.

    Numbering starts at [1] and matches the order of ``outcome.citations`` so
    the model can reference ``[n]`` and the UI can map citations back 1:1.
    """
    max_chunks = max_chunks or settings.retrieval_max_injected or 3
    max_chars = max_chars or settings.retrieval_max_injected_chars or 1500
    if not chunks:
        return ""
    lines: list[str] = []
    used = 0
    for i, chunk in enumerate(chunks[:max_chunks], start=1):
        scope_label = SCOPE_LABELS.get(chunk.scope_type, chunk.scope_type or "资料")
        title = f"{chunk.source}" + (f" · {chunk.heading_path}" if chunk.heading_path else "") + f" · {scope_label}"
        body = chunk.content.strip()
        entry = f"[{i}] 来源：{title}\n{body}"
        if used + len(entry) > max_chars and lines:
            break
        if len(entry) > max_chars:
            entry = entry[:max_chars]
        lines.append(entry)
        used += len(entry)
    return "\n\n".join(lines)


def validate_sources(
    citations: list[dict],
    retrieved: list[RetrievedChunk],
    *,
    user_id: str | None = None,
) -> list[dict]:
    """Keep only citations backed by this turn's retrieval result.

    A citation must carry a ``chunk_id`` present in ``retrieved`` and the same
    owner (``user_id`` when given). Unknown/invented sources are dropped.
    """
    allowed = {c.chunk_id: c for c in retrieved}
    out: list[dict] = []
    seen: set[str] = set()
    for item in citations or []:
        if not isinstance(item, dict):
            continue
        chunk_id = item.get("chunk_id")
        if not chunk_id or chunk_id in seen or chunk_id not in allowed:
            continue
        ref = allowed[chunk_id]
        if user_id is not None and item.get("user_id") not in (None, user_id):
            continue
        seen.add(chunk_id)
        out.append(
            {
                "chunk_id": ref.chunk_id,
                "document_id": ref.document_id,
                "source": ref.source,
                "heading_path": ref.heading_path,
                "snippet": item.get("snippet") or ref.snippet,
                "score": ref.score,
                "position": ref.position,
                "scope_type": ref.scope_type,
                "scope_label": ref.scope_label or SCOPE_LABELS.get(ref.scope_type, ref.scope_type),
                "course_id": ref.course_id,
                "course_title": ref.course_title,
                "knowledge_point_title": ref.knowledge_point_title,
            }
        )
    return out
