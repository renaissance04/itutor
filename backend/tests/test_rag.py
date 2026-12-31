from __future__ import annotations

import io
import zipfile

from app.knowledge.retriever import Chunk, KnowledgeRetriever, build_chunks_from_text, extract_text


# ---------------------------------------------------------------- extract_text
def test_extract_txt_and_markdown_decode_utf8():
    assert extract_text("a.txt", "你好，世界".encode("utf-8")) == "你好，世界"
    assert extract_text("a.md", "# 标题\n正文".encode("utf-8")) == "# 标题\n正文"


def test_extract_docx_reads_paragraphs():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "word/document.xml",
            "<w:document><w:body>"
            "<w:p><w:r><w:t>第一段</w:t></w:r></w:p>"
            "<w:p><w:r><w:t>第二段</w:t></w:r></w:p>"
            "</w:body></w:document>",
        )
    text = extract_text("a.docx", buf.getvalue())
    assert "第一段" in text and "第二段" in text
    assert text.count("\n") >= 1


def test_extract_pdf_with_text_layer():
    import fitz

    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), "hello pdf")
    raw = doc.tobytes()
    assert "hello pdf" in extract_text("a.pdf", raw)


def test_extract_invalid_pdf_returns_empty_without_raising():
    assert extract_text("broken.pdf", b"not a pdf") == ""


def test_extract_unknown_extension_returns_empty():
    assert extract_text("a.bin", b"\x00\x01") == ""


# ---------------------------------------------------------------- chunking invariants
def test_short_text_is_a_single_chunk():
    r = KnowledgeRetriever()
    assert r.secure_chunk("短文本") == ["短文本"]
    assert r.secure_chunk("   ") == []


def test_chunks_cover_full_text_without_text_loss():
    r = KnowledgeRetriever()
    text = "甲" * 250 + "。" + "乙" * 500
    chunks = r.secure_chunk(text)
    assert len(chunks) >= 2
    # every chunk is a substring of the original text (no invented content)
    assert all(c in text for c in chunks)
    # union of covered character positions equals the whole text.
    # Use the *earliest* occurrence at or after the previous chunk's end (minus
    # the overlap) — a later occurrence would be a different (shifted) match
    # that artificially delays the cursor and hides characters.
    covered: set[int] = set()
    cursor = 0
    for c in chunks:
        pos = text.find(c, max(0, cursor - 60))
        assert pos != -1
        covered.update(range(pos, pos + len(c)))
        cursor = pos + len(c)
    assert covered == set(range(len(text)))


def test_chunk_overlap_does_not_exceed_parameter():
    r = KnowledgeRetriever()
    text = "甲乙丙丁戊己庚辛壬癸" * 120  # 1200 chars, no sentence boundary
    chunks = r.secure_chunk(text)
    assert len(chunks) == 4
    for a, b in zip(chunks, chunks[1:]):
        overlap = 0
        while overlap < min(len(a), len(b)) and a[-(overlap + 1):] == b[: overlap + 1]:
            overlap += 1
        assert overlap <= 60


# ---------------------------------------------------------------- retrieval
def test_retrieve_returns_exact_match_with_source_and_course():
    r = KnowledgeRetriever()
    chunks = build_chunks_from_text(
        r,
        source="upload:sort.md",
        text="快速排序是一种分治算法。时间复杂度为 O(n log n)。",
        course_id="course-1",
    )
    hits = r.retrieve("快速排序 时间复杂度", chunks, top_k=5, course_id="course-1")
    assert len(hits) == 1
    assert hits[0].score == 1.0
    assert hits[0].source == "upload:sort.md"
    assert hits[0].course_id == "course-1"


def test_retrieve_returns_empty_list_when_nothing_matches():
    r = KnowledgeRetriever()
    chunks = build_chunks_from_text(
        r, source="upload:a.md", text="快速排序是一种分治算法。", course_id="course-1"
    )
    assert r.retrieve("量子力学", chunks, top_k=5, course_id="course-1") == []


def test_retrieve_respects_course_scope():
    r = KnowledgeRetriever()
    chunks = [
        Chunk(content="排序算法的稳定性", source="upload:a.md", course_id="course-1"),
        Chunk(content="排序算法的稳定性", source="upload:b.md", course_id="course-2"),
    ]
    hits = r.retrieve("排序算法", chunks, top_k=5, course_id="course-1")
    assert [h.course_id for h in hits] == ["course-1"]


def test_retrieve_does_not_leak_chunks_without_course_id():
    # A chunk with no course_id must not bypass a course-scoped query.
    r = KnowledgeRetriever()
    chunks = [
        Chunk(content="排序算法", source="upload:orphan.md", course_id=None),
    ]
    hits = r.retrieve("排序算法", chunks, top_k=5, course_id="course-1")
    assert [h.source for h in hits] == ["upload:orphan.md"]


# ---------------------------------------------------------------- API isolation
async def test_upload_search_are_isolated_between_users(client):
    # User A creates a PRIVATE (draft) course and uploads a private note.
    from tests.conftest import auth_headers, register_and_login

    headers_a = await auth_headers(client, "rag_owner_a")
    created = await client.post(
        "/api/courses",
        json={"title": "A 的私人课程", "description": "private"},
        headers=headers_a,
    )
    assert created.status_code == 201, created.text
    course_id = created.json()["id"]
    patched = await client.patch(
        f"/api/courses/{course_id}", json={"published": False}, headers=headers_a
    )
    assert patched.status_code == 200, patched.text

    files = {"file": ("note.md", "# 私人笔记\n快速排序是分治算法。".encode("utf-8"), "text/markdown")}
    up = await client.post(
        "/api/knowledge/upload",
        files=files,
        data={"course_id": course_id},
        headers=headers_a,
    )
    assert up.status_code == 200, up.text
    assert up.json()["chunks"] >= 1

    # Owner can search their own material.
    own = await client.get(
        "/api/knowledge/search",
        params={"q": "快速排序", "course_id": course_id},
        headers=headers_a,
    )
    assert own.status_code == 200
    assert own.json()["results"], "owner should see their own chunks"

    # Another user must not be able to read the first user's private uploads.
    other_info = await register_and_login(client, "rag_other_user")
    other_headers = {"Authorization": f"Bearer {other_info['token']}"}
    other = await client.get(
        "/api/knowledge/search",
        params={"q": "快速排序", "course_id": course_id},
        headers=other_headers,
    )
    assert other.status_code == 403
    assert other.json()["code"] == "forbidden"

    # ... and must not be able to upload into someone else's draft course.
    denied = await client.post(
        "/api/knowledge/upload",
        files={"file": ("x.txt", "秘密内容".encode("utf-8"), "text/plain")},
        data={"course_id": course_id},
        headers=other_headers,
    )
    assert denied.status_code == 403


async def test_search_isolates_uploads_of_same_published_course(client):
    """Two users upload to the same published course: each only sees own chunks."""
    from tests.conftest import auth_headers

    headers_a = await auth_headers(client, "rag_pub_a")
    headers_b = await auth_headers(client, "rag_pub_b")
    created = await client.post(
        "/api/courses", json={"title": "共享公开课", "description": "public"}, headers=headers_a
    )
    assert created.status_code == 201, created.text
    course_id = created.json()["id"]

    await client.post(
        "/api/knowledge/upload",
        files={"file": ("a_note.md", "甲的独家笔记：红黑树旋转。".encode("utf-8"), "text/markdown")},
        data={"course_id": course_id},
        headers=headers_a,
    )
    await client.post(
        "/api/knowledge/upload",
        files={"file": ("b_note.md", "乙的独家笔记：堆排序建堆。".encode("utf-8"), "text/markdown")},
        data={"course_id": course_id},
        headers=headers_b,
    )

    # B cannot see A's upload even though the course is public.
    res_b = await client.get(
        "/api/knowledge/search",
        params={"q": "红黑树 旋转", "course_id": course_id},
        headers=headers_b,
    )
    assert res_b.status_code == 200
    assert all("甲" not in r["content"] for r in res_b.json()["results"])

    # A can only see their own chunk.
    res_a = await client.get(
        "/api/knowledge/search",
        params={"q": "红黑树 旋转", "course_id": course_id},
        headers=headers_a,
    )
    assert res_a.status_code == 200
    assert all("乙" not in r["content"] for r in res_a.json()["results"])
    assert any("甲" in r["content"] for r in res_a.json()["results"])


async def test_search_rejects_unknown_course(client):
    from tests.conftest import auth_headers

    headers = await auth_headers(client, "rag_unknown_course_user")
    res = await client.get(
        "/api/knowledge/search",
        params={"q": "x", "course_id": "does-not-exist"},
        headers=headers,
    )
    assert res.status_code == 403
