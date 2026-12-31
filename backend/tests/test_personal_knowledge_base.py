from __future__ import annotations

"""Personal knowledge base tests: scope_type (personal / course / knowledge_point)."""

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.knowledge import Document, DocumentChunk, Embedding
from tests.conftest import auth_headers, get_first_course_and_kp

KB_TEXT = "蓝鲸调度协议通过三级缓存协调任务调度，缓存层级分为本地缓冲、共享缓冲与全局队列。"


async def _create_course(client, headers, title: str = "知识库测试课程") -> str:
    res = await client.post("/api/courses", json={"title": title}, headers=headers)
    assert res.status_code == 201, res.text
    return res.json()["id"]


async def _upload(
    client,
    headers,
    filename: str,
    content: str,
    *,
    course_id: str | None = None,
    knowledge_point_id: str | None = None,
    scope_type: str | None = None,
):
    data: dict[str, str] = {}
    if course_id:
        data["course_id"] = course_id
    if knowledge_point_id:
        data["knowledge_point_id"] = knowledge_point_id
    if scope_type:
        data["scope_type"] = scope_type
    return await client.post(
        "/api/documents/upload",
        files={"file": (filename, content.encode("utf-8"), "text/plain")},
        data=data or None,
        headers=headers,
    )


async def _upload_ok(client, headers, filename: str, content: str, **kw) -> dict:
    res = await _upload(client, headers, filename, content, **kw)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "ready", body
    return body


async def _search(client, headers, query: str, **kw):
    res = await client.post("/api/retrieval/search", json={"query": query, "top_k": 10, **kw}, headers=headers)
    return res


async def _session_answer(client, headers, course_id: str, kp_id: str, answer: str) -> dict:
    created = await client.post(
        "/api/sessions",
        json={"course_id": course_id, "knowledge_point_id": kp_id},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    sid = created.json()["id"]
    start = await client.post(f"/api/sessions/{sid}/start", headers=headers)
    assert start.status_code == 200, start.text
    res = await client.post(f"/api/sessions/{sid}/answer", json={"content": answer}, headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


# ------------------------------------------------------------------ scope uploads
@pytest.mark.asyncio
async def test_upload_personal_document_without_course(client):
    headers = await auth_headers(client, "kb_personal_upload")
    res = await _upload(client, headers, "personal_note.txt", "个人通用学习笔记：Python 的列表是可变对象。")
    assert res.status_code == 200, res.text
    doc = res.json()
    assert doc["scope_type"] == "personal"
    assert doc["course_id"] is None
    assert doc["knowledge_point_id"] is None
    assert doc["status"] == "ready"
    assert doc["chunk_count"] >= 1

    async with SessionLocal() as db:
        d = (await db.execute(select(Document).where(Document.id == doc["id"]))).scalar_one()
        assert d.scope_type == "personal" and d.course_id is None
        chunks = list((await db.execute(select(DocumentChunk).where(DocumentChunk.document_id == doc["id"]))).scalars().all())
        assert chunks
        assert all(c.scope_type == "personal" and c.course_id is None for c in chunks)
        embs = list((await db.execute(select(Embedding).where(Embedding.document_id == doc["id"]))).scalars().all())
        assert len(embs) == len(chunks)
        assert all(e.dimensions == 64 for e in embs)

    # same content uploaded twice as personal → idempotent (no duplicate chunks/vectors)
    again = await _upload(client, headers, "personal_note_copy.txt", "个人通用学习笔记：Python 的列表是可变对象。")
    assert again.status_code == 200, again.text
    assert again.json()["id"] == doc["id"]
    listed = await client.get("/api/documents?scope=personal", headers=headers)
    assert listed.status_code == 200
    assert [x["id"] for x in listed.json()] == [doc["id"]]


@pytest.mark.asyncio
async def test_upload_course_and_knowledge_point_documents(client):
    headers = await auth_headers(client, "kb_course_upload")
    course_id = await _create_course(client, headers, "作用域上传测试")
    chap = await client.post(f"/api/courses/{course_id}/chapters", json={"title": "第一章", "order_index": 1}, headers=headers)
    assert chap.status_code == 201, chap.text
    chapter_id = chap.json()["id"]
    kp = await client.post(
        "/api/courses/knowledge-points",
        json={"course_id": course_id, "chapter_id": chapter_id, "title": "三级缓存"},
        headers=headers,
    )
    assert kp.status_code == 201, kp.text
    kp_id = kp.json()["id"]

    course_doc = await _upload_ok(client, headers, "course_note.txt", KB_TEXT, course_id=course_id)
    assert course_doc["scope_type"] == "course"
    assert course_doc["course_id"] == course_id
    assert course_doc["knowledge_point_id"] is None

    kp_doc = await _upload_ok(client, headers, "kp_note.txt", KB_TEXT + "\n知识点补充。", course_id=course_id, knowledge_point_id=kp_id)
    assert kp_doc["scope_type"] == "knowledge_point"
    assert kp_doc["knowledge_point_id"] == kp_id

    # knowledge point without a course is rejected
    bad = await _upload(client, headers, "bad_kp.txt", "x", knowledge_point_id=kp_id)
    assert bad.status_code == 422, bad.text
    # personal scope must not be combined with a course
    bad2 = await _upload(client, headers, "bad_scope.txt", "x", course_id=course_id, scope_type="personal")
    assert bad2.status_code == 422, bad2.text
    # explicit valid scope_type values are accepted
    ok = await _upload(
        client, headers, "explicit_course.txt", "显式课程作用域资料。", course_id=course_id, scope_type="course"
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["scope_type"] == "course"


# ------------------------------------------------------------------ cross-course retrieval
@pytest.mark.asyncio
async def test_personal_document_retrievable_across_courses(client):
    headers = await auth_headers(client, "kb_cross_course")
    course_a = await _create_course(client, headers, "课程A")
    course_b = await _create_course(client, headers, "课程B")
    doc = await _upload_ok(client, headers, "personal.txt", KB_TEXT)

    # personal material is found inside course A and course B when include_personal=True
    for cid in (course_a, course_b):
        res = await _search(client, headers, "蓝鲸调度协议如何协调任务调度", course_id=cid, include_personal=True)
        assert res.status_code == 200, res.text
        body = res.json()
        hits = [r for r in body["results"] if r["document_id"] == doc["id"]]
        assert hits, body
        assert hits[0]["scope_type"] == "personal"
        assert hits[0]["scope_label"] == "个人知识库"
        assert "personal" in body["scopes"]

    # backward compatible: without include_personal the course scope alone does not see personal docs
    res = await _search(client, headers, "蓝鲸调度协议如何协调任务调度", course_id=course_a)
    assert res.status_code == 200
    assert all(r["document_id"] != doc["id"] for r in res.json()["results"])

    # also retrievable in a knowledge-point context with include_personal=True
    chap = await client.post(f"/api/courses/{course_a}/chapters", json={"title": "第一章", "order_index": 1}, headers=headers)
    chapter_id = chap.json()["id"]
    kp = await client.post(
        "/api/courses/knowledge-points",
        json={"course_id": course_a, "chapter_id": chapter_id, "title": "任务调度"},
        headers=headers,
    )
    kp_id = kp.json()["id"]
    res = await _search(
        client, headers, "蓝鲸调度协议如何协调任务调度",
        course_id=course_a, knowledge_point_id=kp_id, include_personal=True,
    )
    assert any(r["document_id"] == doc["id"] and r["scope_type"] == "personal" for r in res.json()["results"])


@pytest.mark.asyncio
async def test_course_document_not_retrievable_in_other_course(client):
    headers = await auth_headers(client, "kb_course_isolation")
    course_a = await _create_course(client, headers, "课程A-隔离")
    course_b = await _create_course(client, headers, "课程B-隔离")
    doc = await _upload_ok(client, headers, "course_a.txt", KB_TEXT, course_id=course_a)

    res_a = await _search(client, headers, "蓝鲸调度协议如何协调任务调度", course_id=course_a)
    assert res_a.status_code == 200
    assert any(r["document_id"] == doc["id"] for r in res_a.json()["results"])
    assert all(r["scope_type"] == "course" for r in res_a.json()["results"] if r["document_id"] == doc["id"])

    # another course must not see it, with or without include_personal
    for include_personal in (False, True):
        res_b = await _search(
            client, headers, "蓝鲸调度协议如何协调任务调度", course_id=course_b, include_personal=include_personal
        )
        assert res_b.status_code == 200
        assert all(r["document_id"] != doc["id"] for r in res_b.json()["results"])
        assert res_b.json()["results"] == []


@pytest.mark.asyncio
async def test_knowledge_point_scope_inheritance_rules(client):
    headers = await auth_headers(client, "kb_kp_inherit")
    course_id = await _create_course(client, headers, "继承规则课程")
    chap = await client.post(f"/api/courses/{course_id}/chapters", json={"title": "第一章", "order_index": 1}, headers=headers)
    chapter_id = chap.json()["id"]
    kp1 = await client.post(
        "/api/courses/knowledge-points",
        json={"course_id": course_id, "chapter_id": chapter_id, "title": "缓存层级"},
        headers=headers,
    )
    kp2 = await client.post(
        "/api/courses/knowledge-points",
        json={"course_id": course_id, "chapter_id": chapter_id, "title": "任务队列"},
        headers=headers,
    )
    kp1_id, kp2_id = kp1.json()["id"], kp2.json()["id"]

    kp_doc = await _upload_ok(client, headers, "kp1.txt", KB_TEXT + " 知识点资料正文。", course_id=course_id, knowledge_point_id=kp1_id)
    course_doc = await _upload_ok(client, headers, "course.txt", KB_TEXT + " 课程资料正文。", course_id=course_id)
    personal_doc = await _upload_ok(client, headers, "personal.txt", KB_TEXT + " 个人资料正文。")

    q = "蓝鲸调度协议如何协调任务调度"

    # kp1 context: kp1 doc + course-level doc (inheritance), never kp2 / personal (unless requested)
    res = await _search(client, headers, q, course_id=course_id, knowledge_point_id=kp1_id)
    assert res.status_code == 200
    ids = {r["document_id"] for r in res.json()["results"]}
    assert kp_doc["id"] in ids and course_doc["id"] in ids
    assert personal_doc["id"] not in ids
    scope_by_doc = {r["document_id"]: r["scope_type"] for r in res.json()["results"]}
    assert scope_by_doc[kp_doc["id"]] == "knowledge_point"
    assert scope_by_doc[course_doc["id"]] == "course"
    # knowledge-point material is prioritised at the top of the result list
    assert res.json()["results"][0]["document_id"] == kp_doc["id"]

    # kp1 + include_personal: personal material becomes available too
    res_p = await _search(client, headers, q, course_id=course_id, knowledge_point_id=kp1_id, include_personal=True)
    ids_p = {r["document_id"] for r in res_p.json()["results"]}
    assert {kp_doc["id"], course_doc["id"], personal_doc["id"]} <= ids_p
    assert res_p.json()["scope_counts"].get("knowledge_point") == 1
    assert res_p.json()["scope_counts"].get("personal") == 1

    # kp2 context: only course-level material (kp1 material stays in kp1)
    res2 = await _search(client, headers, q, course_id=course_id, knowledge_point_id=kp2_id)
    ids2 = {r["document_id"] for r in res2.json()["results"]}
    assert course_doc["id"] in ids2
    assert kp_doc["id"] not in ids2
    assert personal_doc["id"] not in ids2

    # chapter context: kp1 material + course material
    res_ch = await _search(client, headers, q, course_id=course_id, chapter_id=chapter_id)
    ids_ch = {r["document_id"] for r in res_ch.json()["results"]}
    assert kp_doc["id"] in ids_ch and course_doc["id"] in ids_ch
    assert personal_doc["id"] not in ids_ch

    # course context: course + kp material (all inside the course boundary)
    res_c = await _search(client, headers, q, course_id=course_id, top_k=20)
    ids_c = {r["document_id"] for r in res_c.json()["results"]}
    assert {kp_doc["id"], course_doc["id"]} <= ids_c
    assert personal_doc["id"] not in ids_c


# ------------------------------------------------------------------ permission isolation
@pytest.mark.asyncio
async def test_user_b_cannot_read_user_a_personal_knowledge_base(client):
    headers_a = await auth_headers(client, "kb_owner_a")
    headers_b = await auth_headers(client, "kb_other_b")
    course_a = await _create_course(client, headers_a, "A的课程")
    personal_doc = await _upload_ok(client, headers_a, "a_personal.txt", KB_TEXT + " A的个人独家笔记。")
    await _upload_ok(client, headers_a, "a_course.txt", KB_TEXT + " A的课程资料。", course_id=course_a)

    # B lists nothing
    listed = await client.get("/api/documents", headers=headers_b)
    assert listed.status_code == 200 and listed.json() == []
    listed_scope = await client.get("/api/documents?scope=personal", headers=headers_b)
    assert listed_scope.status_code == 200 and listed_scope.json() == []

    # B cannot read / delete / reindex A's personal document (404, existence not confirmed)
    for method, path in [
        ("get", f"/api/documents/{personal_doc['id']}"),
        ("get", f"/api/documents/{personal_doc['id']}?include_chunks=true"),
        ("delete", f"/api/documents/{personal_doc['id']}"),
        ("post", f"/api/documents/{personal_doc['id']}/reindex"),
    ]:
        res = await getattr(client, method)(path, headers=headers_b)
        assert res.status_code == 404, (method, path, res.status_code, res.text)

    # B cannot retrieve A's material by forging document_id / course_id / include_personal
    attempts = [
        {"query": "蓝鲸调度协议", "document_id": personal_doc["id"]},
        {"query": "蓝鲸调度协议", "course_id": course_a},
        {"query": "蓝鲸调度协议", "course_id": course_a, "include_personal": True},
        {"query": "蓝鲸调度协议", "include_personal": True},
        {"query": "蓝鲸调度协议", "document_id": personal_doc["id"], "course_id": course_a},
    ]
    for payload in attempts:
        res = await client.post("/api/retrieval/search", json=payload, headers=headers_b)
        if res.status_code == 200:
            assert all(r["document_id"] != personal_doc["id"] for r in res.json()["results"]), payload
        else:
            assert res.status_code in (403, 404), (payload, res.status_code)

    # B's own personal doc never leaks into A's search
    b_doc = await _upload_ok(client, headers_b, "b_personal.txt", KB_TEXT + " B的个人独家笔记。")
    res_a = await _search(client, headers_a, "蓝鲸调度协议", include_personal=True, top_k=20)
    assert res_a.status_code == 200
    assert all(r["document_id"] != b_doc["id"] for r in res_a.json()["results"])


# ------------------------------------------------------------------ course deletion
@pytest.mark.asyncio
async def test_delete_course_does_not_delete_personal_documents(client):
    headers = await auth_headers(client, "kb_delete_course")
    course_id = await _create_course(client, headers, "即将删除的课程")
    personal_doc = await _upload_ok(client, headers, "personal.txt", KB_TEXT + " 个人笔记。")
    course_doc = await _upload_ok(client, headers, "course.txt", KB_TEXT + " 课程笔记。", course_id=course_id)

    deleted = await client.delete(f"/api/courses/{course_id}", headers=headers)
    assert deleted.status_code == 200, deleted.text

    # personal document is untouched and still retrievable
    docs = await client.get("/api/documents?scope=personal", headers=headers)
    assert docs.status_code == 200
    assert [d["id"] for d in docs.json()] == [personal_doc["id"]]
    assert docs.json()[0]["status"] == "ready"
    res = await _search(client, headers, "蓝鲸调度协议如何协调任务调度", include_personal=True)
    assert res.status_code == 200
    assert any(r["document_id"] == personal_doc["id"] for r in res.json()["results"])

    # course document row is NOT silently destroyed either (user's material is kept)
    async with SessionLocal() as db:
        p = (await db.execute(select(Document).where(Document.id == personal_doc["id"]))).scalar_one()
        c = (await db.execute(select(Document).where(Document.id == course_doc["id"]))).scalar_one()
        assert p.is_deleted is False and p.status == "ready" and p.scope_type == "personal"
        assert c.is_deleted is False and c.status == "ready"
        p_chunks = (await db.execute(select(DocumentChunk).where(DocumentChunk.document_id == personal_doc["id"]))).scalars().all()
        p_embs = (await db.execute(select(Embedding).where(Embedding.document_id == personal_doc["id"]))).scalars().all()
        assert p_chunks and len(p_chunks) == len(p_embs)


@pytest.mark.asyncio
async def test_delete_personal_document_removes_chunks_and_embeddings(client):
    headers = await auth_headers(client, "kb_delete_doc")
    doc = await _upload_ok(client, headers, "to_delete.txt", KB_TEXT + " 待删除资料。")
    async with SessionLocal() as db:
        chunks = (await db.execute(select(DocumentChunk).where(DocumentChunk.document_id == doc["id"]))).scalars().all()
        embs = (await db.execute(select(Embedding).where(Embedding.document_id == doc["id"]))).scalars().all()
        assert chunks and len(embs) == len(chunks)

    res = await client.delete(f"/api/documents/{doc['id']}", headers=headers)
    assert res.status_code == 200, res.text

    async with SessionLocal() as db:
        chunks = (await db.execute(select(DocumentChunk).where(DocumentChunk.document_id == doc["id"]))).scalars().all()
        embs = (await db.execute(select(Embedding).where(Embedding.document_id == doc["id"]))).scalars().all()
        d = (await db.execute(select(Document).where(Document.id == doc["id"]))).scalar_one()
        assert chunks == [] and embs == []
        assert d.is_deleted is True and d.status == "deleted"

    listed = await client.get("/api/documents", headers=headers)
    assert all(x["id"] != doc["id"] for x in listed.json())


# ------------------------------------------------------------------ AI Tutor integration
@pytest.mark.asyncio
async def test_ai_tutor_retrieves_personal_knowledge_base(client):
    headers = await auth_headers(client, "kb_tutor_personal")
    course_id, kp_id = await get_first_course_and_kp()
    personal = await _upload_ok(
        client,
        headers,
        "my_personal_note.md",
        "# 我的个人笔记\n\n函数参数传递机制：Python 中函数参数传递是对象引用传递，列表是可变对象，append 会修改原列表。",
    )
    body = await _session_answer(
        client, headers, course_id, kp_id,
        "函数参数传递是对象引用传递，列表是可变对象，所以函数内 append 会修改外面的列表。",
    )
    meta = body["reply"]["meta"]
    assert meta["retrieval"]["ok"] is True
    assert "personal" in meta["retrieval"]["scopes"]
    cites = meta["citations"]
    assert cites, meta
    mine = [c for c in cites if c["document_id"] == personal["id"]]
    assert mine, cites
    assert mine[0]["scope_type"] == "personal"
    assert mine[0]["scope_label"] == "个人知识库"
    assert mine[0]["source"] == "my_personal_note.md"
    assert mine[0]["chunk_id"]


@pytest.mark.asyncio
async def test_ai_tutor_citations_distinguish_scope_types(client):
    headers = await auth_headers(client, "kb_tutor_scopes")
    course_id, kp_id = await get_first_course_and_kp()
    # kp material bound to the session's knowledge point
    kp_doc = await _upload_ok(
        client, headers, "kp_note.md",
        "# 蓝鲸调度\n\n蓝鲸调度协议通过三级缓存协调任务调度，知识点资料。三级缓存包括本地缓冲、共享缓冲与全局队列。",
        course_id=course_id, knowledge_point_id=kp_id,
    )
    course_doc = await _upload_ok(
        client, headers, "course_note.md",
        "# 蓝鲸调度\n\n蓝鲸调度协议通过三级缓存协调任务调度，课程资料。三级缓存包括本地缓冲、共享缓冲与全局队列。",
        course_id=course_id,
    )
    personal_doc = await _upload_ok(
        client, headers, "personal_note.md",
        "# 蓝鲸调度\n\n蓝鲸调度协议通过三级缓存协调任务调度，个人资料。三级缓存包括本地缓冲、共享缓冲与全局队列。",
    )
    body = await _session_answer(
        client, headers, course_id, kp_id,
        "蓝鲸调度协议通过三级缓存协调任务调度，三级缓存包括本地缓冲、共享缓冲与全局队列。",
    )
    meta = body["reply"]["meta"]
    assert meta["retrieval"]["ok"] is True
    cites = meta["citations"]
    by_doc = {c["document_id"]: c for c in cites}
    assert {kp_doc["id"], course_doc["id"], personal_doc["id"]} <= set(by_doc), cites
    assert by_doc[kp_doc["id"]]["scope_type"] == "knowledge_point"
    assert by_doc[kp_doc["id"]]["scope_label"] == "知识点资料"
    assert by_doc[kp_doc["id"]]["knowledge_point_title"]
    assert by_doc[course_doc["id"]]["scope_type"] == "course"
    assert by_doc[course_doc["id"]]["scope_label"] == "课程知识库"
    assert by_doc[course_doc["id"]]["course_title"]
    assert by_doc[personal_doc["id"]]["scope_type"] == "personal"
    assert by_doc[personal_doc["id"]]["scope_label"] == "个人知识库"
    assert by_doc[personal_doc["id"]].get("course_title") is None
    # counts mirror the citations
    counts = meta["retrieval"]["scope_counts"]
    assert counts.get("knowledge_point", 0) >= 1
    assert counts.get("course", 0) >= 1
    assert counts.get("personal", 0) >= 1
    # hint / regenerate also carry scope metadata
    sid = body["session"]["id"]
    hint = await client.post(f"/api/sessions/{sid}/hint", json={"level": 1}, headers=headers)
    assert hint.status_code == 200, hint.text
    hmeta = hint.json()["meta"]
    assert "retrieval" in hmeta and "citations" in hmeta
    for c in hmeta.get("citations") or []:
        assert c.get("scope_type") in ("personal", "course", "knowledge_point")


# ------------------------------------------------------------------ management API
@pytest.mark.asyncio
async def test_knowledge_base_summary_and_scope_filter(client):
    headers = await auth_headers(client, "kb_summary")
    course_id = await _create_course(client, headers, "统计测试课程")
    chap = await client.post(f"/api/courses/{course_id}/chapters", json={"title": "第一章", "order_index": 1}, headers=headers)
    chapter_id = chap.json()["id"]
    kp = await client.post(
        "/api/courses/knowledge-points",
        json={"course_id": course_id, "chapter_id": chapter_id, "title": "缓存"},
        headers=headers,
    )
    kp_id = kp.json()["id"]

    p_doc = await _upload_ok(client, headers, "p.txt", KB_TEXT + " 个人。")
    c_doc = await _upload_ok(client, headers, "c.txt", KB_TEXT + " 课程。", course_id=course_id)
    k_doc = await _upload_ok(client, headers, "k.txt", KB_TEXT + " 知识点。", course_id=course_id, knowledge_point_id=kp_id)

    summary = await client.get("/api/documents/summary", headers=headers)
    assert summary.status_code == 200, summary.text
    s = summary.json()
    assert s["document_count"] == 3
    assert s["ready_count"] == 3
    assert s["processing_count"] == 0
    assert s["failed_count"] == 0
    assert s["chunk_count"] == p_doc["chunk_count"] + c_doc["chunk_count"] + k_doc["chunk_count"]
    assert s["scope_counts"]["personal"] == 1
    assert s["scope_counts"]["course"] == 1
    assert s["scope_counts"]["knowledge_point"] == 1
    assert len(s["recent"]) == 3

    only_personal = await client.get("/api/documents?scope=personal", headers=headers)
    assert [x["id"] for x in only_personal.json()] == [p_doc["id"]]
    only_kp = await client.get("/api/documents?scope=knowledge_point", headers=headers)
    assert [x["id"] for x in only_kp.json()] == [k_doc["id"]]
    bad_scope = await client.get("/api/documents?scope=unknown", headers=headers)
    assert bad_scope.status_code == 422

    # reindex keeps scope_type and chunk/embedding counts
    re = await client.post(f"/api/documents/{p_doc['id']}/reindex", headers=headers)
    assert re.status_code == 200, re.text
    assert re.json()["scope_type"] == "personal"
    assert re.json()["status"] == "ready"


@pytest.mark.asyncio
async def test_request_level_min_score_overrides_threshold(client):
    headers = await auth_headers(client, "kb_min_score")
    await _upload_ok(client, headers, "note.txt", KB_TEXT)
    normal = await _search(client, headers, "蓝鲸调度协议")
    assert normal.status_code == 200
    assert normal.json()["results"]
    strict = await _search(client, headers, "蓝鲸调度协议", min_score=0.999999)
    assert strict.status_code == 200
    assert strict.json()["results"] == []
    assert strict.json()["message"] == "未检索到相关资料"
    assert strict.json()["min_score"] == pytest.approx(0.999999, abs=1e-4)
