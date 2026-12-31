from __future__ import annotations

"""Phase 1 tests: parsers, structured chunking, documents API lifecycle."""

import io

import pytest

from app.knowledge.chunking import CHUNK_MAX_CHARS, chunk_document, heading_path_text
from app.knowledge.parsers import NormalizedDocument, ParseError, parse_document
from tests.conftest import auth_headers


def make_docx(paragraphs: list[tuple[str, str]], table_rows: list[list[str]] | None = None) -> bytes:
    """Build a DOCX in memory. paragraphs: [(style_name, text)]."""
    import docx

    document = docx.Document()
    for style, text in paragraphs:
        if style == "__table__":
            continue
        if style:
            try:
                document.add_paragraph(text, style=style)
            except Exception:
                p = document.add_paragraph(text)
                p.style = document.styles["Normal"]
        else:
            document.add_paragraph(text)
    table = document.add_table(rows=len(table_rows), cols=len(table_rows[0]))
    for r, row in enumerate(table_rows):
        for c, val in enumerate(row):
            table.cell(r, c).text = val
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ parsers
def test_parse_txt_strict_utf8_and_empty():
    doc = parse_document("notes.txt", "第一段\n\n第二段\n依然第二段".encode("utf-8"))
    assert doc.title == "notes.txt"
    assert [b.block_type for b in doc.blocks] == ["paragraph", "paragraph"]
    assert "第一段" in doc.blocks[0].text and "依然第二段" in doc.blocks[1].text

    with pytest.raises(ParseError, match="UTF-8"):
        parse_document("gbk.txt", "中文".encode("gbk"))
    with pytest.raises(ParseError):
        parse_document("empty.txt", b"   \n  ")


def test_parse_markdown_keeps_structure_and_heading_path():
    md = (
        "# 计算机网络\n\n"
        "## 第三章 TCP\n\n"
        "TCP 提供可靠传输。\n\n"
        "- 三次握手\n- 四次挥手\n\n"
        "> 可靠传输靠序号和确认。\n\n"
        "```python\nprint('hi')\n```\n\n"
        "| 字段 | 说明 |\n|---|---|\n| seq | 序号 |\n"
    )
    doc = parse_document("net.md", md.encode("utf-8"))
    types = [b.block_type for b in doc.blocks]
    assert types[:4] == ["heading", "heading", "paragraph", "list"]
    assert types[4:8] == ["list", "quote", "code", "table"]
    body = [b for b in doc.blocks if b.block_type not in ("heading",)]
    assert all(b.heading_path == ["计算机网络", "第三章 TCP"] for b in body)
    assert any("TCP 提供可靠传输" in b.text for b in body if b.block_type == "paragraph")
    code = [b for b in doc.blocks if b.block_type == "code"]
    assert code and code[0].text == "print('hi')"
    table_text = " ".join(b.text for b in doc.blocks if b.block_type == "table")
    assert "seq" in table_text and "序号" in table_text


def test_parse_docx_with_headings_and_table():
    raw = make_docx(
        [("Heading 1", "操作系统"), ("Heading 2", "进程与线程"), (None, "进程是资源分配的基本单位。")],
        table_rows=[["概念", "说明"], ["进程", "资源分配"], ["线程", "调度单位"]],
    )
    doc = parse_document("os.docx", raw)
    assert doc.title == "操作系统"
    types = [b.block_type for b in doc.blocks]
    assert "heading" in types and "paragraph" in types and "table" in types
    para = next(b for b in doc.blocks if b.block_type == "paragraph")
    assert para.heading_path == ["操作系统", "进程与线程"]
    table = next(b for b in doc.blocks if b.block_type == "table")
    assert "进程 | 资源分配" in table.text
    assert table.heading_path == ["操作系统", "进程与线程"]


def test_parse_docx_corrupt_raises_parse_error():
    with pytest.raises(ParseError):
        parse_document("broken.docx", b"not a zip")


def test_parse_unsupported_format_is_rejected():
    with pytest.raises(ParseError, match="仅支持"):
        parse_document("paper.pdf", b"%PDF-1.7 ...")
    with pytest.raises(ParseError):
        parse_document("slides.pptx", b"PK")


# ------------------------------------------------------------------ chunking
def test_structured_chunk_merges_paragraphs_under_same_heading():
    md = "# 标题A\n\n段落一。\n\n段落二。\n\n## 标题B\n\n段落三。\n"
    doc = parse_document("a.md", md.encode("utf-8"))
    chunks = chunk_document(doc, max_chars=CHUNK_MAX_CHARS)
    assert len(chunks) == 2
    assert chunks[0].heading_path == ["标题A"]
    assert "段落一" in chunks[0].content and "段落二" in chunks[0].content
    assert chunks[1].heading_path == ["标题A", "标题B"]
    assert "段落三" in chunks[1].content
    assert all(c.embed_text.startswith(heading_path_text(c.heading_path, plain=True)) for c in chunks)
    assert [c.chunk_index for c in chunks] == [0, 1]
    assert all(c.content_hash and c.char_count == len(c.content) for c in chunks)


def test_code_and_table_blocks_are_preserved_and_not_merged():
    md = "说明文字。\n\n```python\ndef add(a, b):\n    return a + b\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
    doc = parse_document("c.md", md.encode("utf-8"))
    chunks = chunk_document(doc, max_chars=CHUNK_MAX_CHARS)
    assert [c.chunk_type for c in chunks] == ["paragraph", "code", "table"]
    assert chunks[1].content == "def add(a, b):\n    return a + b"
    assert chunks[2].content == "a | b\n1 | 2"
    assert "说明文字" in chunks[0].content


def test_overlong_paragraph_is_split_with_overlap_and_lossless_union():
    long_para = "甲" * 900 + "。" + "乙" * 900
    doc = NormalizedDocument(
        document_id="d1",
        filename="long.txt",
        file_type="txt",
        title="long",
        content=long_para,
        blocks=[],
    )
    # build via parser so position/paragraph_index are populated
    text = long_para
    doc = parse_document("long.txt", text.encode("utf-8"))
    chunks = chunk_document(doc, max_chars=CHUNK_MAX_CHARS, overlap=80)
    assert len(chunks) >= 2
    assert all(len(c.content) <= CHUNK_MAX_CHARS for c in chunks)
    assert all(c.chunk_type == "paragraph" for c in chunks)
    # every original character is covered by the union of chunks
    covered: set[int] = set()
    cursor = 0
    for c in chunks:
        pos = text.find(c.content, max(0, cursor - 80))
        assert pos != -1, "chunk must be an exact substring of the source"
        covered.update(range(pos, pos + len(c.content)))
        cursor = pos + len(c.content)
    assert covered == set(range(len(text)))
    assert any("part_total" in c.source_position for c in chunks)


def test_overlong_code_block_splits_by_lines_without_breaking_lines():
    lines = [f"line_{i} = {i}" for i in range(400)]
    md = "```\n" + "\n".join(lines) + "\n```"
    doc = parse_document("big.md", md.encode("utf-8"))
    chunks = chunk_document(doc, max_chars=300)
    assert len(chunks) > 1
    for c in chunks:
        for line in c.content.splitlines():
            assert line in lines
            assert len(line) <= 300


def test_overlong_table_repeats_header_row():
    rows = ["| id | name |", "|---|---|"] + [f"| {i} | 名称{i} |" for i in range(100)]
    md = "\n".join(rows)
    doc = parse_document("t.md", md.encode("utf-8"))
    chunks = chunk_document(doc, max_chars=200)
    assert len(chunks) > 1
    for c in chunks:
        assert c.chunk_type == "table"
        assert c.content.splitlines()[0] == "id | name"
        assert "---" not in c.content
        assert len(c.content) <= 200


def test_duplicate_blocks_within_document_are_deduplicated():
    # identical blocks are emitted once; the independent paragraph still follows them
    md = "# 标题\n\n重复段落。\n\n重复段落。\n\n独立段落。\n"
    doc = parse_document("dup.md", md.encode("utf-8"))
    chunks = chunk_document(doc, max_chars=CHUNK_MAX_CHARS)
    hashes = [c.content_hash for c in chunks]
    assert len(hashes) == len(set(hashes))
    assert chunks[0].content == "重复段落。\n独立段落。"

    # an identical over-long block is not split twice
    big = "重复段落。" * 200
    md2 = "# 标题\n\n" + big + "\n\n" + big + "\n"
    doc2 = parse_document("dup2.md", md2.encode("utf-8"))
    chunks2 = chunk_document(doc2, max_chars=CHUNK_MAX_CHARS)
    assert sum(len(c.content) for c in chunks2) == len(big)
    assert len({c.content_hash for c in chunks2}) == len(chunks2)


# ------------------------------------------------------------------ documents API
def _course_payload(title: str = "文档测试课") -> dict:
    import time

    return {"title": f"{title}-{time.time_ns() % 10**9}", "description": "for document tests"}


async def _create_course(client, headers, title="文档测试课") -> str:
    res = await client.post("/api/courses", json=_course_payload(title), headers=headers)
    assert res.status_code == 201, res.text
    return res.json()["id"]


async def test_document_upload_list_detail_delete_flow(client):
    headers = await auth_headers(client, "doc_flow_user")
    course_id = await _create_course(client, headers)
    md = "# 快速排序\n\n快速排序是一种分治算法，平均时间复杂度 O(n log n)。\n\n## 分区\n\n选择基准元素并分区。\n"
    up = await client.post(
        "/api/documents/upload",
        files={"file": ("sort.md", md.encode("utf-8"), "text/markdown")},
        data={"course_id": course_id},
        headers=headers,
    )
    assert up.status_code == 200, up.text
    doc = up.json()
    assert doc["status"] == "ready"
    assert doc["chunk_count"] >= 1
    assert doc["embedding_model"] == "mock-embedding"
    assert doc["embedding_dimensions"] == 64
    doc_id = doc["id"]

    listed = await client.get("/api/documents", params={"course_id": course_id}, headers=headers)
    assert listed.status_code == 200
    assert [d["id"] for d in listed.json()] == [doc_id]

    detail = await client.get(
        f"/api/documents/{doc_id}", params={"include_chunks": "true"}, headers=headers
    )
    assert detail.status_code == 200
    body = detail.json()
    assert len(body["chunks"]) == doc["chunk_count"]
    assert body["chunks"][0]["heading_path"] in ("快速排序", "快速排序 > 分区")

    # same content uploaded again is idempotent (no duplicate row)
    again = await client.post(
        "/api/documents/upload",
        files={"file": ("sort-copy.md", md.encode("utf-8"), "text/markdown")},
        data={"course_id": course_id},
        headers=headers,
    )
    assert again.status_code == 200
    assert again.json()["id"] == doc_id

    deleted = await client.delete(f"/api/documents/{doc_id}", headers=headers)
    assert deleted.status_code == 200
    listed2 = await client.get("/api/documents", params={"course_id": course_id}, headers=headers)
    assert listed2.json() == []
    missing = await client.get(f"/api/documents/{doc_id}", headers=headers)
    assert missing.status_code == 404

    # delete must not leave orphan chunk/embedding rows behind
    from sqlalchemy import select

    from app.core.database import SessionLocal
    from app.models.knowledge import DocumentChunk, Embedding

    async with SessionLocal() as db:
        chunks = (await db.execute(select(DocumentChunk).where(DocumentChunk.document_id == doc_id))).scalars().all()
        embs = (await db.execute(select(Embedding).where(Embedding.document_id == doc_id))).scalars().all()
    assert chunks == []
    assert embs == []


async def test_pdf_upload_is_rejected_with_explicit_error(client):
    headers = await auth_headers(client, "doc_pdf_user")
    course_id = await _create_course(client, headers)
    res = await client.post(
        "/api/documents/upload",
        files={"file": ("paper.pdf", b"%PDF-1.7 fake", "application/pdf")},
        data={"course_id": course_id},
        headers=headers,
    )
    assert res.status_code == 422
    assert res.json()["code"] == "validation_error"
    assert "仅支持" in res.json()["detail"]


async def test_upload_requires_embedding_configured(client, mock_embedding):
    headers = await auth_headers(client, "doc_no_emb_user")
    course_id = await _create_course(client, headers)
    mock_embedding.configured = False
    try:
        res = await client.post(
            "/api/documents/upload",
            files={"file": ("a.txt", "内容".encode("utf-8"), "text/plain")},
            data={"course_id": course_id},
            headers=headers,
        )
    finally:
        mock_embedding.configured = True
    assert res.status_code == 402
    assert res.json()["code"] == "embedding_not_configured"


async def test_embedding_failure_marks_failed_and_persists_no_chunks(client, mock_embedding, monkeypatch):
    headers = await auth_headers(client, "doc_emb_fail_user")
    course_id = await _create_course(client, headers)
    mock_embedding.fail_kind = "quota"
    res = await client.post(
        "/api/documents/upload",
        files={"file": ("f.txt", "这段内容在向量化时会失败。".encode("utf-8"), "text/plain")},
        data={"course_id": course_id},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    doc = res.json()
    assert doc["status"] == "failed"
    assert doc["embedding_status"] == "failed"
    assert doc["chunk_count"] == 0
    assert "Embedding" in (doc["error_message"] or "") or "mock" in (doc["error_message"] or "")

    # no chunks / embeddings were persisted for the failed document
    from sqlalchemy import select

    from app.core.database import SessionLocal
    from app.models.knowledge import DocumentChunk, Embedding

    async with SessionLocal() as db:
        chunks = (await db.execute(select(DocumentChunk).where(DocumentChunk.document_id == doc["id"]))).scalars().all()
        embs = (await db.execute(select(Embedding).where(Embedding.document_id == doc["id"]))).scalars().all()
        assert chunks == [] and embs == []

    # fixing the provider and calling reindex recovers the document in place
    mock_embedding.fail_kind = None
    rx = await client.post(f"/api/documents/{doc['id']}/reindex", headers=headers)
    assert rx.status_code == 200, rx.text
    assert rx.json()["status"] == "ready"
    assert rx.json()["chunk_count"] >= 1


async def test_invalid_utf8_txt_fails_with_explicit_parse_error(client):
    headers = await auth_headers(client, "doc_gbk_user")
    course_id = await _create_course(client, headers)
    res = await client.post(
        "/api/documents/upload",
        files={"file": ("gbk.txt", "中文内容".encode("gbk"), "text/plain")},
        data={"course_id": course_id},
        headers=headers,
    )
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "failed"
    assert body["parse_status"] == "failed"
    assert "UTF-8" in body["error_message"]
    assert body["chunk_count"] == 0


async def test_documents_are_isolated_between_users(client):
    headers_a = await auth_headers(client, "doc_iso_user_a")
    headers_b = await auth_headers(client, "doc_iso_user_b")
    course_id = await _create_course(client, headers_a)
    patched = await client.patch(f"/api/courses/{course_id}", json={"published": False}, headers=headers_a)
    assert patched.status_code == 200, patched.text
    res = await client.post(
        "/api/documents/upload",
        files={"file": ("a.txt", "A 的私人笔记".encode("utf-8"), "text/plain")},
        data={"course_id": course_id},
        headers=headers_a,
    )
    assert res.status_code == 200
    doc_id = res.json()["id"]

    # B cannot see A's draft course's documents (course not visible -> 403)
    listed = await client.get("/api/documents", params={"course_id": course_id}, headers=headers_b)
    assert listed.status_code == 403
    # ... and cannot read/delete/reindex A's document by id (404, no confirmation)
    assert (await client.get(f"/api/documents/{doc_id}", headers=headers_b)).status_code == 404
    assert (await client.delete(f"/api/documents/{doc_id}", headers=headers_b)).status_code == 404
    assert (await client.post(f"/api/documents/{doc_id}/reindex", headers=headers_b)).status_code == 404


async def test_personal_documents_stay_private_on_published_course(client):
    headers_a = await auth_headers(client, "doc_pub_user_a")
    headers_b = await auth_headers(client, "doc_pub_user_b")
    course_id = await _create_course(client, headers_a)  # default published=True
    up = await client.post(
        "/api/documents/upload",
        files={"file": ("a.txt", "甲的个人资料".encode("utf-8"), "text/plain")},
        data={"course_id": course_id},
        headers=headers_a,
    )
    assert up.status_code == 200
    listed_b = await client.get("/api/documents", params={"course_id": course_id}, headers=headers_b)
    assert listed_b.status_code == 200
    assert listed_b.json() == []  # A's upload never shows up for B
    assert (await client.get(f"/api/documents/{up.json()['id']}", headers=headers_b)).status_code == 404
