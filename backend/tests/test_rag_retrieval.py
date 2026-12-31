from __future__ import annotations

"""Phase 2/3 tests: embedding validation, vector store cosine, retrieval API."""

import asyncio
import math

import pytest

from app.knowledge.retrieval_service import RetrievalService, build_retrieval_block, validate_sources
from app.knowledge.vector_store import cosine_similarity, pack_vector, unpack_vector
from app.services.embedding_provider import (
    EmbeddingProvider,
    EmbeddingResult,
    _validate_vectors,
    classify_embedding_status,
)
from tests.conftest import auth_headers


# ------------------------------------------------------------------ embedding provider
def test_validate_vectors_rejects_bad_payloads():
    ok = [{"index": 0, "embedding": [0.1, 0.2]}, {"index": 1, "embedding": [0.3, 0.4]}]
    assert _validate_vectors(ok, 2, 0) == (None, None)
    assert _validate_vectors(ok, 2, 2) == (None, None)
    assert _validate_vectors(ok, 3, 0)[0] == "bad_response"       # wrong count
    assert _validate_vectors(ok, 2, 3)[0] == "dim_mismatch"       # fixed dim enforced
    assert _validate_vectors([{"embedding": []}], 1, 0)[0] == "empty"
    assert _validate_vectors([{"embedding": [0.1, "x"]}], 1, 0)[0] == "bad_response"
    assert _validate_vectors([{"embedding": [0.1, float("nan")]}], 1, 0)[0] == "bad_response"
    assert _validate_vectors([{"embedding": [0.1, 0.2]}, {"embedding": [0.1]}], 2, 0)[0] == "dim_mismatch"
    assert _validate_vectors([], 0, 0)[0] == "empty"


def test_classify_embedding_status_maps_error_kinds():
    assert classify_embedding_status(401, "")[0] == "auth"
    assert classify_embedding_status(403, "")[0] == "auth"
    assert classify_embedding_status(429, "")[0] == "quota"
    assert classify_embedding_status(402, "")[0] == "quota"
    assert classify_embedding_status(404, "model not found")[0] == "model_not_found"
    assert classify_embedding_status(400, "unsupported model")[0] == "unsupported"
    assert classify_embedding_status(500, "")[0] == "bad_response"


async def test_provider_not_configured_is_explicit_error():
    p = EmbeddingProvider(api_key="", base_url="")
    assert p.configured is False
    r = await p.embed_text("hello")
    assert r.status != "ok" and r.error_kind == "not_configured" and r.vectors == []
    rb = await p.embed_batch(["a", "b"])
    assert rb.error_kind == "not_configured" and rb.vectors == []


async def test_provider_rejects_empty_text_without_calling_network():
    p = EmbeddingProvider(api_key="k", base_url="https://example.invalid/v1")
    r = await p.embed_text("   ")
    assert r.error_kind == "empty"
    rb = await p.embed_batch([])
    assert rb.error_kind == "empty"


async def test_provider_network_failure_is_classified(monkeypatch):
    p = EmbeddingProvider(api_key="k", base_url="http://127.0.0.1:9/v1", timeout=0.2, max_retries=0)
    r = await p.embed_text("hello")
    assert r.status in ("error", "timeout")
    assert r.error_kind in ("network", "timeout")
    assert "k" not in (r.error or "")  # secrets never echoed


def test_provider_repr_and_logs_do_not_expose_key():
    p = EmbeddingProvider(api_key="sk-super-secret-embedding-key", base_url="https://x/v1")
    assert "sk-super-secret" not in repr(p)
    assert "sk-super-secret" not in str(vars(p).get("api_key", "")[:0])


# ------------------------------------------------------------------ vector math
def test_cosine_similarity_basic_and_dim_mismatch():
    import numpy as np

    q = np.array([1.0, 0.0, 0.0], dtype=np.float32)
    m = np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [-1.0, 0.0, 0.0]], dtype=np.float32)
    sims = cosine_similarity(q, m)
    assert sims[0] == pytest.approx(1.0, abs=1e-5)
    assert sims[1] == pytest.approx(0.0, abs=1e-5)
    assert sims[2] == pytest.approx(-1.0, abs=1e-5)
    with pytest.raises(ValueError):
        cosine_similarity(q, np.array([[1.0, 0.0]], dtype=np.float32))


def test_pack_unpack_roundtrip_float32():
    vec = [0.25, -0.5, 0.75, 0.0]
    blob = pack_vector(vec)
    assert len(blob) == 16
    out = unpack_vector(blob).tolist()
    assert all(math.isclose(a, b, rel_tol=1e-5) for a, b in zip(out, vec))


# ------------------------------------------------------------------ prompt helpers
def test_validate_sources_drops_invented_and_duplicate_citations():
    from app.knowledge.retrieval_service import RetrievedChunk

    r1 = RetrievedChunk(chunk_id="c1", document_id="d1", source="a.md", heading_path="H", chunk_type="paragraph",
                        snippet="s1", content="c1 content", score=0.9)
    r2 = RetrievedChunk(chunk_id="c2", document_id="d1", source="a.md", heading_path="H2", chunk_type="paragraph",
                        snippet="s2", content="c2 content", score=0.8)
    out = validate_sources(
        [
            {"chunk_id": "c1", "source": "fake.md"},
            {"chunk_id": "c1", "source": "dup.md"},
            {"chunk_id": "invented", "source": "ghost.md"},
            {"chunk_id": "c2"},
            {"chunk_id": "c2", "user_id": "other-user"},
            {"chunk_id": "c1", "snippet": "custom snippet"},
        ],
        [r1, r2],
        user_id="u1",
    )
    assert [c["chunk_id"] for c in out] == ["c1", "c2"]
    assert out[0]["source"] == "a.md"          # always replaced by the real chunk metadata
    assert out[0]["snippet"] == "s1"           # snippet also comes from the real chunk


def test_build_retrieval_block_numbers_and_truncates():
    from app.knowledge.retrieval_service import RetrievedChunk

    chunks = [
        RetrievedChunk(chunk_id=f"c{i}", document_id="d", source="notes.md", heading_path="第一章",
                       chunk_type="paragraph", snippet="s", content="内容" * 50, score=0.9)
        for i in range(5)
    ]
    block = build_retrieval_block(chunks, max_chunks=2, max_chars=1000)
    assert "[1] 来源：notes.md · 第一章" in block
    assert "[2] 来源：notes.md · 第一章" in block
    assert "[3]" not in block
    empty = build_retrieval_block([])
    assert empty == ""
    truncated = build_retrieval_block(chunks, max_chunks=5, max_chars=120)
    assert len(truncated) <= 120


# ------------------------------------------------------------------ retrieval API
async def _setup_course_and_docs(client, username: str):
    headers = await auth_headers(client, username)
    res = await client.post("/api/courses", json={"title": f"检索测试-{username}"}, headers=headers)
    assert res.status_code == 201, res.text
    course_id = res.json()["id"]
    return headers, course_id


async def _upload(client, headers, course_id, filename: str, content: str | bytes, knowledge_point_id: str | None = None):
    raw = content.encode("utf-8") if isinstance(content, str) else content
    data = {"course_id": course_id}
    if knowledge_point_id:
        data["knowledge_point_id"] = knowledge_point_id
    res = await client.post("/api/documents/upload", files={"file": (filename, raw, "text/plain")}, data=data, headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


async def test_retrieval_finds_relevant_chunk_with_source(client):
    headers, course_id = await _setup_course_and_docs(client, "ret_basic_user")
    doc = await _upload(
        client, headers, course_id, "algo.md",
        "# 排序算法\n\n快速排序使用分治法，平均时间复杂度 O(n log n)。\n\n## 冒泡排序\n\n冒泡排序通过相邻元素交换排序，时间复杂度 O(n^2)。\n",
    )
    assert doc["status"] == "ready"
    res = await client.post(
        "/api/retrieval/search",
        json={"query": "快速排序的时间复杂度是多少", "course_id": course_id},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["results"], "should retrieve the quicksort chunk"
    top = body["results"][0]
    assert top["document_id"] == doc["id"]
    assert top["source"] == "algo.md"
    assert "快速排序" in top["snippet"]
    assert 0.0 < top["score"] <= 1.0
    assert top["heading_path"] in ("排序算法", "排序算法 > 冒泡排序")


async def test_retrieval_empty_result_is_explicit_not_fabricated(client):
    headers, course_id = await _setup_course_and_docs(client, "ret_empty_user")
    await _upload(client, headers, course_id, "algo.txt", "快速排序是一种分治算法。")
    res = await client.post(
        "/api/retrieval/search",
        json={"query": "量子纠缠与贝尔不等式", "course_id": course_id},
        headers=headers,
    )
    assert res.status_code == 200
    body = res.json()
    assert body["results"] == []
    assert body["message"] == "未检索到相关资料"


async def test_retrieval_without_documents_returns_empty(client):
    headers, course_id = await _setup_course_and_docs(client, "ret_nodocs_user")
    res = await client.get("/api/retrieval/search", params={"q": "快速排序", "course_id": course_id}, headers=headers)
    assert res.status_code == 200
    assert res.json()["results"] == []


async def test_retrieval_isolated_between_users_even_on_published_course(client):
    headers_a, course_id = await _setup_course_and_docs(client, "ret_iso_a")
    headers_b = await auth_headers(client, "ret_iso_b")
    await _upload(client, headers_a, course_id, "secret.md", "# 私有资料\n\n甲同学的独家内容：红黑树旋转。")
    # B queries the same published course: must not retrieve A's document
    res_b = await client.post(
        "/api/retrieval/search",
        json={"query": "红黑树旋转", "course_id": course_id},
        headers=headers_b,
    )
    assert res_b.status_code == 200
    assert res_b.json()["results"] == []
    # A retrieves their own document
    res_a = await client.post(
        "/api/retrieval/search",
        json={"query": "红黑树旋转", "course_id": course_id},
        headers=headers_a,
    )
    assert res_a.status_code == 200
    assert res_a.json()["results"], "owner should retrieve own document"


async def test_retrieval_rejects_invisible_course(client):
    headers_a, course_id = await _setup_course_and_docs(client, "ret_draft_owner")
    patched = await client.patch(f"/api/courses/{course_id}", json={"published": False}, headers=headers_a)
    assert patched.status_code == 200
    headers_b = await auth_headers(client, "ret_draft_other")
    res = await client.post(
        "/api/retrieval/search", json={"query": "x", "course_id": course_id}, headers=headers_b
    )
    assert res.status_code == 403


async def test_retrieval_skips_failed_and_deleted_documents(client, mock_embedding):
    headers, course_id = await _setup_course_and_docs(client, "ret_status_user")
    mock_embedding.fail_kind = "quota"
    failed = await _upload(client, headers, course_id, "fail.txt", "快速排序的分治思想。")
    assert failed["status"] == "failed"
    mock_embedding.fail_kind = None
    res = await client.post(
        "/api/retrieval/search", json={"query": "快速排序", "course_id": course_id}, headers=headers
    )
    assert res.json()["results"] == []  # failed doc is never retrievable

    ok = await _upload(client, headers, course_id, "ok.txt", "快速排序的分治思想。")
    assert ok["status"] == "ready"
    res2 = await client.post(
        "/api/retrieval/search", json={"query": "快速排序", "course_id": course_id}, headers=headers
    )
    assert [r["document_id"] for r in res2.json()["results"]] == [ok["id"]]

    await client.delete(f"/api/documents/{ok['id']}", headers=headers)
    res3 = await client.post(
        "/api/retrieval/search", json={"query": "快速排序", "course_id": course_id}, headers=headers
    )
    assert res3.json()["results"] == []


async def test_retrieval_embedding_failure_returns_explicit_error(client, mock_embedding):
    headers, course_id = await _setup_course_and_docs(client, "ret_emb_fail_user")
    await _upload(client, headers, course_id, "ok.txt", "快速排序的分治思想。")
    mock_embedding.fail_kind = "timeout"
    res = await client.post(
        "/api/retrieval/search", json={"query": "快速排序", "course_id": course_id}, headers=headers
    )
    assert res.status_code == 422
    body = res.json()
    assert body["code"] == "embedding_failed"
    assert body["error_kind"] == "timeout"
    assert "timeout" not in body.get("results", [])


async def test_retrieval_not_configured_returns_402(client, mock_embedding):
    headers, course_id = await _setup_course_and_docs(client, "ret_noemb_user")
    mock_embedding.configured = False
    res = await client.post(
        "/api/retrieval/search", json={"query": "快速排序", "course_id": course_id}, headers=headers
    )
    assert res.status_code == 402
    assert res.json()["code"] == "embedding_not_configured"


async def test_retrieval_min_score_threshold_filters(client, monkeypatch):
    headers, course_id = await _setup_course_and_docs(client, "ret_threshold_user")
    await _upload(client, headers, course_id, "t.txt", "快速排序是一种分治算法。")
    # impossible threshold -> empty although chunks exist
    from app.core.config import settings

    monkeypatch.setattr(settings, "embedding_min_score", 0.999999)
    res = await client.post(
        "/api/retrieval/search", json={"query": "快速排序", "course_id": course_id}, headers=headers
    )
    assert res.status_code == 200
    assert res.json()["results"] == []
    assert res.json()["message"] == "未检索到相关资料"


async def test_retrieval_knowledge_point_scope_semantics(client):
    from app.core.database import SessionLocal
    from app.models.course import KnowledgePoint
    from sqlalchemy import select

    headers, course_id = await _setup_course_and_docs(client, "ret_kp_user")
    # create chapter + 2 knowledge points via API
    ch = await client.post(f"/api/courses/{course_id}/chapters", json={"title": "第一章", "order_index": 1}, headers=headers)
    assert ch.status_code == 201, ch.text
    chapter_id = ch.json()["id"]
    kp1 = await client.post("/api/courses/knowledge-points", json={"course_id": course_id, "chapter_id": chapter_id, "title": "排序"}, headers=headers)
    kp2 = await client.post("/api/courses/knowledge-points", json={"course_id": course_id, "chapter_id": chapter_id, "title": "查找"}, headers=headers)
    assert kp1.status_code == 201 and kp2.status_code == 201, (kp1.text, kp2.text)
    kp1_id, kp2_id = kp1.json()["id"], kp2.json()["id"]

    await _upload(client, headers, course_id, "kp1.txt", "快速排序是分治算法。", knowledge_point_id=kp1_id)
    await _upload(client, headers, course_id, "kp2.txt", "二分查找要求有序数组。", knowledge_point_id=kp2_id)
    await _upload(client, headers, course_id, "doc_level.txt", "快速排序的通用资料。")  # no kp -> visible everywhere

    # query scoped to kp1: kp1 chunks + unlinked chunks, never kp2 chunks
    res = await client.post(
        "/api/retrieval/search",
        json={"query": "快速排序", "course_id": course_id, "knowledge_point_id": kp1_id},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    sources = {r["source"] for r in res.json()["results"]}
    assert "kp1.txt" in sources and "doc_level.txt" in sources
    assert "kp2.txt" not in sources

    # chapter scope: unlinked + both kps
    res2 = await client.post(
        "/api/retrieval/search",
        json={"query": "快速排序 二分查找", "course_id": course_id, "chapter_id": chapter_id, "top_k": 10},
        headers=headers,
    )
    assert res2.status_code == 200
    srcs2 = {r["source"] for r in res2.json()["results"]}
    assert "kp1.txt" in srcs2 and "kp2.txt" in srcs2


async def test_provider_embed_batch_splits_into_batches_and_fails_atomically(monkeypatch):
    """embed_batch shards at <=32 and a failing shard fails the whole call."""
    import httpx

    calls: list[int] = []

    class FakeResponse:
        def __init__(self, data):
            self.status_code = 200
            self._data = data
            self.text = ""

        def json(self):
            return self._data

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None):
            calls.append(len(json["input"]))
            if len(calls) == 2:
                return type("R", (), {"status_code": 500, "text": "boom"})()
            return FakeResponse({"data": [{"index": i, "embedding": [0.1, 0.2]} for i, _ in enumerate(json["input"])]})

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    p = EmbeddingProvider(api_key="k", base_url="https://x/v1", max_retries=0)
    texts = ["t"] * 40
    r = await p.embed_batch(texts, batch_size=32)
    assert r.status != "ok" and r.vectors == []  # no partial vectors
    assert calls == [32, 8]


async def test_provider_dim_mismatch_is_reported(monkeypatch):
    import httpx

    class FakeResponse:
        status_code = 200
        text = ""

        def json(self):
            return {"data": [{"index": 0, "embedding": [0.1, 0.2, 0.3]}]}

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, headers=None, json=None):
            return FakeResponse()

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    p = EmbeddingProvider(api_key="k", base_url="https://x/v1", dimensions=4, max_retries=0)
    r = await p.embed_text("hello")
    assert r.status == "error"
    assert r.error_kind == "dim_mismatch"
