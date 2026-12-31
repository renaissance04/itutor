from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class Chunk:
    content: str
    source: str
    course_id: str | None = None
    knowledge_point_id: str | None = None
    score: float = 0.0
    metadata: dict = field(default_factory=dict)


class KnowledgeRetriever:
    """Retrieval interface for course material.

    Phase 1 implementation: keyword/BM25-like lexical retrieval over chunks
    supplied directly (curated knowledge point content). A pgvector-backed
    retriever can be plugged in later behind this same interface.
    """

    def secure_chunk(self, text: str, *, size: int = 400, overlap: int = 60) -> list[str]:
        text = re.sub(r"\n{3,}", "\n\n", text.strip())
        if not text:
            return []
        if len(text) <= size:
            return [text]
        chunks: list[str] = []
        start = 0
        while start < len(text):
            end = min(len(text), start + size)
            chunk = text[start:end]
            # prefer to cut at sentence boundary
            last_break = max(chunk.rfind("。"), chunk.rfind("\n"), chunk.rfind(". "))
            if last_break > size * 0.5 and end < len(text):
                end = start + last_break + 1
                chunk = text[start:end]
            chunks.append(chunk.strip())
            if end >= len(text):
                break
            start = max(end - overlap, start + 1)
        return [c for c in chunks if c]

    def retrieve(
        self,
        query: str,
        chunks: list[Chunk],
        *,
        top_k: int = 4,
        course_id: str | None = None,
    ) -> list[Chunk]:
        """Course-scoped lexical retrieval with a simple relevance score."""
        q_tokens = set(re.findall(r"[a-z_][a-z0-9_]+", query.lower())) | set(
            re.findall(r"[\u4e00-\u9fff]{2,}", query)
        )
        scored: list[Chunk] = []
        for chunk in chunks:
            if course_id and chunk.course_id and chunk.course_id != course_id:
                continue
            c_lower = chunk.content.lower()
            hits = sum(1 for t in q_tokens if t in c_lower)
            if hits == 0:
                continue
            score = hits / max(1, len(q_tokens))
            scored.append(
                Chunk(
                    content=chunk.content,
                    source=chunk.source,
                    course_id=chunk.course_id,
                    knowledge_point_id=chunk.knowledge_point_id,
                    score=round(score, 3),
                    metadata=chunk.metadata,
                )
            )
        scored.sort(key=lambda c: c.score, reverse=True)
        return scored[:top_k]


def build_chunks_from_text(
    retriever: KnowledgeRetriever,
    *,
    source: str,
    text: str,
    course_id: str | None = None,
    knowledge_point_id: str | None = None,
) -> list[Chunk]:
    return [
        Chunk(content=c, source=source, course_id=course_id, knowledge_point_id=knowledge_point_id)
        for c in retriever.secure_chunk(text)
    ]


def extract_text(filename: str, raw: bytes) -> str:
    """Extract plain text from PDF / MARKDOWN / TXT / DOCX uploads."""
    name = filename.lower()
    if name.endswith((".md", ".txt")):
        return raw.decode("utf-8", errors="ignore")
    if name.endswith(".docx"):
        import io
        import zipfile

        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            xml = zf.read("word/document.xml").decode("utf-8", errors="ignore")
        xml = re.sub(r"</w:p>", "\n", xml)
        return re.sub(r"<[^>]+>", "", xml)
    if name.endswith(".pdf"):
        try:
            import fitz  # type: ignore

            doc = fitz.open(stream=raw, filetype="pdf")
            return "\n".join(page.get_text() for page in doc)
        except Exception:
            return ""
    return ""
