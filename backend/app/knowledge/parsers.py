from __future__ import annotations

"""Document parsers that turn TXT / Markdown / DOCX into one NormalizedDocument.

Every parser emits the same block-based structure so chunking and embedding
never need to know the original file format. Parsing failures raise
``ParseError`` instead of silently producing empty text.
"""

import io
import re
import zipfile
from dataclasses import dataclass, field


class ParseError(Exception):
    """The file could not be parsed (bad encoding, corrupt DOCX, empty text...)."""


@dataclass
class Block:
    block_type: str  # heading / paragraph / code / list / quote / table
    text: str
    heading_level: int | None = None
    heading_path: list[str] = field(default_factory=list)
    paragraph_index: int = 0
    position: dict = field(default_factory=dict)


@dataclass
class NormalizedDocument:
    document_id: str
    filename: str
    file_type: str
    title: str
    content: str
    blocks: list[Block]
    metadata: dict = field(default_factory=dict)


_WS_RE = re.compile(r"[ \t]+")
_CODE_FENCE_RE = re.compile(r"^```")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_LIST_RE = re.compile(r"^\s*([-*+]|\d+[.)])\s+")


def _clean_inline(text: str) -> str:
    return _WS_RE.sub(" ", text).strip()


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------
def _parse_markdown(document_id: str, filename: str, text: str) -> NormalizedDocument:
    try:
        from markdown_it import MarkdownIt
    except Exception:  # pragma: no cover - fallback parser when dependency missing
        return _parse_markdown_naive(document_id, filename, text)

    md = MarkdownIt("commonmark").enable("table")
    tokens = md.parse(text)
    blocks: list[Block] = []
    heading_stack: list[tuple[int, str]] = []
    heading_path: list[str] = []
    paragraph_index = 0
    doc_title = ""

    def current_path() -> list[str]:
        return [h for _, h in heading_stack]

    def plain_text(inline_token) -> str:
        parts: list[str] = []
        if inline_token.children:
            for c in inline_token.children:
                if c.type in ("text", "code_inline"):
                    parts.append(c.content)
                elif c.type in ("softbreak", "hardbreak"):
                    parts.append(" ")
        else:
            parts.append(inline_token.content or "")
        return _clean_inline("".join(parts))

    def collect_inline(idx: int) -> str:
        # inline children usually wrap content; fall back to raw content
        for c in tokens[idx].children or []:
            if c.type == "text":
                return c.content
        return tokens[idx].content or ""

    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        if tok.type == "heading_open":
            level = int(tok.tag[1:]) if tok.tag.startswith("h") else 1
            heading_text = _clean_inline(collect_inline(i + 1)) if i + 1 < n else ""
            if heading_text:
                while heading_stack and heading_stack[-1][0] >= level:
                    heading_stack.pop()
                heading_stack.append((level, heading_text))
                heading_path = current_path()
                if not doc_title and level == 1:
                    doc_title = heading_text
                blocks.append(
                    Block(
                        block_type="heading",
                        text=heading_text,
                        heading_level=level,
                        heading_path=list(heading_path),
                        paragraph_index=paragraph_index,
                        position={"block_index": len(blocks)},
                    )
                )
                paragraph_index += 1
            i += 1
            continue

        if tok.type == "table_open":
            # the whole markdown table (header + body) becomes ONE table block,
            # one row per line, cells joined with " | "
            depth = 1
            rows: list[list[str]] = []
            cur_row: list[str] = []
            j = i + 1
            while j < n:
                t = tokens[j]
                if t.type == "table_open":
                    depth += 1
                elif t.type == "table_close":
                    depth -= 1
                    if depth == 0:
                        break
                elif t.type == "tr_open":
                    cur_row = []
                elif t.type == "tr_close":
                    if cur_row:
                        rows.append(cur_row)
                    cur_row = []
                elif t.type == "inline":
                    cur_row.append(_clean_inline(plain_text(t)))
                j += 1
            content = "\n".join(" | ".join(c for c in r if c) for r in rows if any(c for c in r))
            if content:
                blocks.append(
                    Block(
                        block_type="table",
                        text=content,
                        heading_path=list(current_path()),
                        paragraph_index=paragraph_index,
                        position={"block_index": len(blocks)},
                    )
                )
                paragraph_index += 1
            i = j + 1
            continue

        if tok.type in ("paragraph_open", "list_item_open", "blockquote_open"):
            # gather all text until the matching close tag (keep list/quote structure)
            close = {
                "paragraph_open": "paragraph_close",
                "list_item_open": "list_item_close",
                "blockquote_open": "blockquote_close",
            }[tok.type]
            depth = 1
            content_parts: list[str] = []
            j = i + 1
            while j < n and depth > 0:
                t = tokens[j]
                if t.type == tok.type:
                    depth += 1
                elif t.type == close:
                    depth -= 1
                    if depth == 0:
                        break
                if t.type == "inline":
                    content_parts.append(_clean_inline(plain_text(t)))
                elif t.type in ("fence", "code_block"):
                    content_parts.append(t.content.rstrip("\n"))
                j += 1
            content = "\n".join(p for p in content_parts if p)
            if content:
                btype = {
                    "list_item_open": "list",
                    "blockquote_open": "quote",
                }.get(tok.type, "paragraph")
                blocks.append(
                    Block(
                        block_type=btype,
                        text=content,
                        heading_path=list(current_path()),
                        paragraph_index=paragraph_index,
                        position={"block_index": len(blocks)},
                    )
                )
                paragraph_index += 1
            i = j + 1
            continue

        if tok.type in ("fence", "code_block"):
            code = tok.content.rstrip("\n")
            if code.strip():
                blocks.append(
                    Block(
                        block_type="code",
                        text=code,
                        heading_path=list(current_path()),
                        paragraph_index=paragraph_index,
                        position={"block_index": len(blocks)},
                    )
                )
                paragraph_index += 1
            i += 1
            continue

        i += 1

    if not blocks and text.strip():
        # markdown-itin parsed nothing usable (e.g. only whitespace) -> treat as plain text
        return _parse_txt(document_id, filename, text, file_type="md", title=filename)

    if not doc_title:
        doc_title = filename
    content = "\n\n".join(b.text for b in blocks)
    return NormalizedDocument(
        document_id=document_id,
        filename=filename,
        file_type="md",
        title=doc_title,
        content=content,
        blocks=blocks,
        metadata={"file_type": "md", "block_count": len(blocks)},
    )


def _parse_markdown_naive(document_id: str, filename: str, text: str) -> NormalizedDocument:
    """Fallback used only when markdown-it is unavailable."""
    blocks: list[Block] = []
    heading_stack: list[tuple[int, str]] = []
    para_idx = 0
    in_code = False
    code_buf: list[str] = []
    for raw_line in text.splitlines():
        if raw_line.strip().startswith("```"):
            if in_code:
                blocks.append(
                    Block(
                        block_type="code",
                        text="\n".join(code_buf),
                        heading_path=[h for _, h in heading_stack],
                        paragraph_index=para_idx,
                        position={"block_index": len(blocks)},
                    )
                )
                para_idx += 1
                code_buf = []
                in_code = False
            else:
                in_code = True
            continue
        if in_code:
            code_buf.append(raw_line)
            continue
        m = _HEADING_RE.match(raw_line.strip())
        if m:
            level = len(m.group(1))
            title = _clean_inline(m.group(2))
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, title))
            blocks.append(
                Block(
                    block_type="heading",
                    text=title,
                    heading_level=level,
                    heading_path=[h for _, h in heading_stack],
                    paragraph_index=para_idx,
                    position={"block_index": len(blocks)},
                )
            )
            para_idx += 1
        elif raw_line.strip():
            blocks.append(
                Block(
                    block_type="list" if _LIST_RE.match(raw_line) else "paragraph",
                    text=raw_line.strip(),
                    heading_path=[h for _, h in heading_stack],
                    paragraph_index=para_idx,
                    position={"block_index": len(blocks)},
                )
            )
            para_idx += 1
    if in_code and code_buf:
        blocks.append(Block(block_type="code", text="\n".join(code_buf), heading_path=[], paragraph_index=para_idx))
        para_idx += 1
    if not blocks:
        raise ParseError("文档内容为空或无法解析")
    title = next((b.text for b in blocks if b.block_type == "heading"), filename)
    return NormalizedDocument(
        document_id=document_id,
        filename=filename,
        file_type="md",
        title=title,
        content="\n\n".join(b.text for b in blocks),
        blocks=blocks,
        metadata={"file_type": "md", "block_count": len(blocks)},
    )


# ---------------------------------------------------------------------------
# TXT
# ---------------------------------------------------------------------------
def _parse_txt(document_id: str, filename: str, text: str, *, file_type: str = "txt", title: str | None = None) -> NormalizedDocument:
    if not text.strip():
        raise ParseError("文档内容为空")
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if not paragraphs:
        paragraphs = [text.strip()]
    blocks: list[Block] = []
    for idx, para in enumerate(paragraphs):
        text_clean = "\n".join(_clean_inline(line) for line in para.splitlines() if line.strip())
        if not text_clean:
            continue
        blocks.append(
            Block(
                block_type="paragraph",
                text=text_clean,
                heading_path=[],
                paragraph_index=len(blocks),
                position={"block_index": len(blocks), "paragraph_index": len(blocks)},
            )
        )
    if not blocks:
        raise ParseError("文档内容为空")
    return NormalizedDocument(
        document_id=document_id,
        filename=filename,
        file_type=file_type,
        title=title or filename,
        content="\n\n".join(b.text for b in blocks),
        blocks=blocks,
        metadata={"file_type": file_type, "block_count": len(blocks)},
    )


def decode_utf8(raw: bytes) -> str:
    """Strict UTF-8 decode: never replace characters silently."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ParseError("文件不是有效的 UTF-8 文本，无法解析；请转换为 UTF-8 编码后重新上传") from exc


# ---------------------------------------------------------------------------
# DOCX
# ---------------------------------------------------------------------------
def _parse_docx(document_id: str, filename: str, raw: bytes) -> NormalizedDocument:
    try:
        import docx  # python-docx
        from docx.document import Document as _DocxDocument
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except Exception as exc:  # pragma: no cover
        raise ParseError("缺少 python-docx 依赖，无法解析 DOCX") from exc

    try:
        document = docx.Document(io.BytesIO(raw))
    except Exception as exc:
        # python-docx raises a variety of exceptions for corrupt archives
        raise ParseError("DOCX 文件损坏或格式不正确，无法解析") from exc

    blocks: list[Block] = []
    heading_stack: list[tuple[int, str]] = []
    para_idx = 0

    def style_level(paragraph) -> int | None:
        try:
            name = (paragraph.style.name or "").strip()
        except Exception:
            name = ""
        m = re.match(r"(?:Heading|标题)\s*(\d)", name, re.IGNORECASE)
        if m:
            return max(1, min(6, int(m.group(1))))
        if name.lower() in ("title", "标题"):
            return 1
        return None

    def iter_blocks(doc):
        """Yield paragraphs and tables in document order."""
        body_el = doc.element.body
        for child in body_el.iterchildren():
            tag = child.tag.split("}")[-1] if isinstance(child.tag, str) else ""
            if tag == "p":
                yield Paragraph(child, doc)
            elif tag == "tbl":
                yield Table(child, doc)

    def table_to_text(table) -> str:
        rows: list[str] = []
        for row in table.rows:
            cells: list[str] = []
            for cell in row.cells:
                # cell.paragraphs excludes nested tables; use cell.text
                cells.append(_clean_inline(cell.text.replace("\n", " ")))
            rows.append(" | ".join(cells))
        return "\n".join(rows)

    for block in iter_blocks(document):
        if isinstance(block, Paragraph):
            text = _clean_inline(block.text)
            if not text:
                continue
            level = style_level(block)
            if level is not None:
                while heading_stack and heading_stack[-1][0] >= level:
                    heading_stack.pop()
                heading_stack.append((level, text))
                blocks.append(
                    Block(
                        block_type="heading",
                        text=text,
                        heading_level=level,
                        heading_path=[h for _, h in heading_stack],
                        paragraph_index=para_idx,
                        position={"block_index": len(blocks)},
                    )
                )
            else:
                try:
                    style_name = (block.style.name or "").lower()
                except Exception:
                    style_name = ""
                btype = "list" if "list" in style_name or "列表" in style_name else "paragraph"
                blocks.append(
                    Block(
                        block_type=btype,
                        text=text,
                        heading_path=[h for _, h in heading_stack],
                        paragraph_index=para_idx,
                        position={"block_index": len(blocks)},
                    )
                )
            para_idx += 1
        else:  # Table
            text = table_to_text(block)
            if text.strip():
                blocks.append(
                    Block(
                        block_type="table",
                        text=text,
                        heading_path=[h for _, h in heading_stack],
                        paragraph_index=para_idx,
                        position={"block_index": len(blocks)},
                    )
                )
                para_idx += 1

    if not blocks:
        # A DOCX with only images/empty paragraphs is not a valid text document.
        raise ParseError("无法从 DOCX 中提取到文本内容")

    title = filename
    for b in blocks:
        if b.block_type == "heading":
            title = b.text
            break
    return NormalizedDocument(
        document_id=document_id,
        filename=filename,
        file_type="docx",
        title=title,
        content="\n\n".join(b.text for b in blocks),
        blocks=blocks,
        metadata={"file_type": "docx", "block_count": len(blocks)},
    )


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------
def parse_document(filename: str, raw: bytes, *, document_id: str = "") -> NormalizedDocument:
    """Parse raw file bytes into a NormalizedDocument.

    Raises ``ParseError`` for unsupported formats, invalid encoding, corrupt
    files and empty documents. Never returns an empty document.
    """
    name = (filename or "").lower()
    if name.endswith(".txt"):
        return _parse_txt(document_id, filename, decode_utf8(raw))
    if name.endswith(".md") or name.endswith(".markdown"):
        return _parse_markdown(document_id, filename, decode_utf8(raw))
    if name.endswith(".docx"):
        return _parse_docx(document_id, filename, raw)
    raise ParseError("仅支持 TXT / Markdown / DOCX 三种文件格式")


SUPPORTED_EXTENSIONS = (".txt", ".md", ".markdown", ".docx")
