from __future__ import annotations

"""Structured chunking of a NormalizedDocument.

Rules (see docs/RAG2_DESIGN.md §4.3):

* chunks never span heading paths; consecutive blocks under the same heading
  path are merged until ``CHUNK_MAX_CHARS``;
* code / table / list / quote blocks are kept whole and not merged with prose;
* an over-long block is split a second time: code/table by line, prose at
  sentence boundaries with a small overlap used only inside that block;
* every chunk carries heading_path, chunk_type, source_position,
  paragraph_index and a content_hash; duplicate contents inside one document
  are dropped.
"""

import hashlib
import re
from dataclasses import dataclass, field

from app.knowledge.parsers import Block, NormalizedDocument

CHUNK_MAX_CHARS = 1200
OVERLONG_OVERLAP = 80
SNIPPET_MAX_CHARS = 500

_SENTENCE_ENDS = "。！？；.!?;"
_PRESERVE_BLOCK_TYPES = {"code", "table", "list", "quote"}
_TABLE_SEPARATOR_RE = re.compile(r"^\s*[\|\s:\-]+$")


@dataclass
class ChunkDraft:
    chunk_index: int
    content: str  # body text without the injected heading prefix
    heading_path: list[str] = field(default_factory=list)
    chunk_type: str = "paragraph"
    paragraph_index: int = 0
    source_position: dict = field(default_factory=dict)
    char_count: int = 0
    content_hash: str = ""
    embed_text: str = ""  # text actually sent to the embedding model


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def heading_path_text(heading_path: list[str], *, plain: bool = False) -> str:
    """Render a heading path. ``plain=True`` for embedding text (no markdown)."""
    if not heading_path:
        return ""
    return " > ".join(h for h in heading_path if h)


def build_embed_text(heading_path: list[str], content: str) -> str:
    """Text sent to the embedding model: heading path + body (no markup)."""
    prefix = heading_path_text(heading_path, plain=True)
    return f"{prefix}\n{content}" if prefix else content


def _split_prose(text: str, max_chars: int, overlap: int) -> list[str]:
    """Second-level split of an over-long prose block.

    Pieces other than the last are cut at the last sentence end in the second
    half of the window (falling back to the hard limit when no sentence end
    exists); consecutive pieces overlap by at most ``overlap`` chars.
    """
    pieces: list[str] = []
    start = 0
    n = len(text)
    while start < n:
        end = min(n, start + max_chars)
        if end < n:
            window = text[start:end]
            cut = max(window.rfind(ch) for ch in _SENTENCE_ENDS)
            if cut >= max_chars // 2:
                end = start + cut + 1
        piece = text[start:end].strip()
        if piece:
            pieces.append(piece)
        if end >= n:
            break
        start = max(end - overlap, start + 1)
    return pieces


def _split_table(text: str, max_chars: int) -> list[str]:
    """Split an over-long table by rows, repeating the header row(s)."""
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return []
    header: list[str] = []
    body_start = 0
    # header = first row + optional separator row (markdown pipe tables)
    if len(lines) >= 2 and "|" in lines[0] and _TABLE_SEPARATOR_RE.match(lines[1]):
        header = lines[:2]
        body_start = 2
    elif len(lines) >= 2 and "|" in lines[0] and "|" in lines[1]:
        header = [lines[0]]
        body_start = 1
    header_text = "\n".join(header)
    pieces: list[str] = []
    current: list[str] = []
    current_len = len(header_text)

    def flush() -> None:
        nonlocal current, current_len
        if current:
            pieces.append("\n".join(header + current) if header else "\n".join(current))
        current = []
        current_len = len(header_text)

    for line in lines[body_start:]:
        if current and current_len + 1 + len(line) > max_chars:
            flush()
        current.append(line)
        current_len += 1 + len(line)
    flush()
    if not pieces:
        # table without a recognizable header -> fall back to prose split
        return _split_prose(text, max_chars, 0)
    return [p for p in pieces if p.strip()]


def _split_preserved(block: Block, max_chars: int) -> list[str]:
    text = block.text.strip()
    if len(text) <= max_chars:
        return [text] if text else []
    if block.block_type == "table":
        return _split_table(text, max_chars)
    if block.block_type == "code":
        # preserve indentation, never cut inside a line
        lines = text.splitlines()
        pieces: list[str] = []
        current: list[str] = []
        current_len = 0
        for line in lines:
            if len(line) > max_chars:
                if current:
                    pieces.append("\n".join(current))
                    current, current_len = [], 0
                pieces.extend(_split_prose(line, max_chars, 0))
                continue
            if current and current_len + 1 + len(line) > max_chars:
                pieces.append("\n".join(current))
                current, current_len = [], 0
            current.append(line)
            current_len += 1 + len(line)
        if current:
            pieces.append("\n".join(current))
        return [p for p in pieces if p.strip()]
    # list / quote
    return _split_prose(text, max_chars, 0)


def chunk_document(
    doc: NormalizedDocument,
    *,
    max_chars: int = CHUNK_MAX_CHARS,
    overlap: int = OVERLONG_OVERLAP,
) -> list[ChunkDraft]:
    """Turn a NormalizedDocument into an ordered list of ChunkDraft."""
    drafts: list[ChunkDraft] = []
    seen_hashes: set[str] = set()

    # pending prose buffer for the current (heading path, section)
    pending: list[Block] = []
    pending_len = 0
    pending_type = "paragraph"

    def emit(
        content: str,
        heading_path: list[str],
        chunk_type: str,
        paragraph_index: int,
        block_indexes: list[int],
        part_index: int | None = None,
        part_total: int | None = None,
    ) -> None:
        body = content.strip()
        if not body:
            return
        h = content_hash(body)
        if h in seen_hashes:
            return
        seen_hashes.add(h)
        pos: dict = {"block_indexes": block_indexes}
        if part_index is not None:
            pos["part_index"] = part_index
            pos["part_total"] = part_total
        drafts.append(
            ChunkDraft(
                chunk_index=len(drafts),
                content=body,
                heading_path=list(heading_path),
                chunk_type=chunk_type,
                paragraph_index=paragraph_index,
                source_position=pos,
                char_count=len(body),
                content_hash=h,
                embed_text=build_embed_text(heading_path, body),
            )
        )

    def flush_pending() -> None:
        nonlocal pending, pending_len, pending_type
        if not pending:
            return
        heading_path = list(pending[0].heading_path)
        text = "\n".join(b.text.strip() for b in pending if b.text.strip())
        emit(
            text,
            heading_path,
            pending_type,
            pending[0].paragraph_index,
            [int(b.position.get("block_index", 0)) for b in pending],
        )
        pending = []
        pending_len = 0
        pending_type = "paragraph"

    for block in doc.blocks:
        btype = block.block_type
        text = (block.text or "").strip()
        if not text:
            continue
        block_index = int(block.position.get("block_index", 0)) if block.position else 0

        if btype == "heading":
            flush_pending()
            # headings are carried by the heading_path of the chunks that follow
            continue

        heading_path = list(block.heading_path)
        if btype in _PRESERVE_BLOCK_TYPES:
            flush_pending()
            pieces = _split_preserved(block, max_chars)
            total = len(pieces)
            for i, piece in enumerate(pieces):
                emit(
                    piece,
                    heading_path,
                    btype,
                    block.paragraph_index,
                    [block_index],
                    part_index=i if total > 1 else None,
                    part_total=total if total > 1 else None,
                )
            continue

        # ordinary paragraph: merge consecutive paragraphs within the same
        # heading path until the size limit, then split if a single one is huge
        text_hash = content_hash(text)
        if text_hash in seen_hashes or (pending and pending_type == "paragraph" and content_hash("\n".join(b.text.strip() for b in pending)) == text_hash):
            continue  # duplicate block inside the same document -> keep once
        same_section = pending and pending[0].heading_path == heading_path
        if pending and not same_section:
            flush_pending()
        if len(text) > max_chars:
            flush_pending()
            pieces = _split_prose(text, max_chars, overlap)
            total = len(pieces)
            for i, piece in enumerate(pieces):
                emit(
                    piece,
                    heading_path,
                    "paragraph",
                    block.paragraph_index,
                    [block_index],
                    part_index=i if total > 1 else None,
                    part_total=total if total > 1 else None,
                )
            continue
        if pending and pending_len + 1 + len(text) > max_chars:
            flush_pending()
        pending.append(block)
        pending_len += len(text) + (1 if pending_len else 0)

    flush_pending()
    return drafts


def chunk_from_text(
    text: str,
    *,
    title: str = "",
    filename: str = "",
    file_type: str = "txt",
    document_id: str = "",
    max_chars: int = CHUNK_MAX_CHARS,
    overlap: int = OVERLONG_OVERLAP,
) -> list[ChunkDraft]:
    """Convenience wrapper: parse text as TXT and chunk it."""
    from app.knowledge.parsers import NormalizedDocument as ND
    from app.knowledge.parsers import _parse_txt

    if file_type in ("md", "markdown"):
        from app.knowledge.parsers import _parse_markdown

        doc = _parse_markdown(document_id, filename or title, text)
    else:
        doc = _parse_txt(document_id, filename or title, text, title=title or filename or None)
    return chunk_document(doc, max_chars=max_chars, overlap=overlap)


def merge_chunks(
    left: ChunkDraft | None,
    right: ChunkDraft | None,
    *,
    max_chars: int = CHUNK_MAX_CHARS,
) -> list[ChunkDraft]:
    """Helper kept for future neighbour merging; returns the inputs unchanged when
    they cannot be merged safely (different heading paths / preserved blocks)."""
    if left is None:
        return [right] if right else []
    if right is None:
        return [left]
    if left.heading_path != right.heading_path:
        return [left, right]
    if left.chunk_type != right.chunk_type or left.chunk_type != "paragraph":
        return [left, right]
    combined = left.content + "\n" + right.content
    if len(combined) > max_chars:
        return [left, right]
    return [
        ChunkDraft(
            chunk_index=left.chunk_index,
            content=combined,
            heading_path=list(left.heading_path),
            chunk_type=left.chunk_type,
            paragraph_index=left.paragraph_index,
            source_position={"block_indexes": left.source_position.get("block_indexes", []) + right.source_position.get("block_indexes", [])},
            char_count=len(combined),
            content_hash=content_hash(combined),
            embed_text=build_embed_text(left.heading_path, combined),
        )
    ]


def make_snippet(text: str, *, max_chars: int = SNIPPET_MAX_CHARS) -> str:
    text = text.strip()
    if len(text) <= max_chars:
        return text
    return text[:max_chars].rstrip() + "…"
