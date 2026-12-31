from __future__ import annotations

"""Phase 4 tests: retrieval inside the AI tutor loop (citations, no-hallucination)."""

import pytest

from tests.conftest import auth_headers, get_first_course_and_kp


async def _upload(client, headers, course_id, filename: str, content: str, kp_id: str | None = None):
    data = {"course_id": course_id}
    if kp_id:
        data["knowledge_point_id"] = kp_id
    res = await client.post(
        "/api/documents/upload",
        files={"file": (filename, content.encode("utf-8"), "text/markdown")},
        data=data,
        headers=headers,
    )
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "ready", res.text
    return res.json()


async def _start_session(client, headers, course_id: str, kp_id: str) -> str:
    res = await client.post("/api/sessions", json={"course_id": course_id, "knowledge_point_id": kp_id}, headers=headers)
    assert res.status_code == 201, res.text
    sid = res.json()["id"]
    start = await client.post(f"/api/sessions/{sid}/start", headers=headers)
    assert start.status_code == 200, start.text
    return sid


def _last_assistant(messages: list[dict]) -> dict:
    return next(m for m in reversed(messages) if m["role"] == "assistant" and m["message_type"] in ("feedback", "explanation", "hint"))


@pytest.mark.asyncio
async def test_tutor_reply_carries_real_citations_from_user_documents(client):
    headers = await auth_headers(client, "rag_tutor_cite")
    course_id, kp_id = await get_first_course_and_kp()
    doc = await _upload(
        client, headers, course_id, "python_note.md",
        "# 函数参数传递\n\nPython 中函数参数传递的对象引用。列表是可变对象，append 会修改原列表。",
        kp_id=kp_id,
    )
    sid = await _start_session(client, headers, course_id, kp_id)

    res = await client.post(
        f"/api/sessions/{sid}/answer",
        json={"content": "函数里修改的是局部变量，所以外面的列表不会变。"},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    reply = res.json()["reply"]
    meta = reply["meta"]
    assert meta["retrieval"]["ok"] is True
    cites = meta["citations"]
    assert len(cites) >= 1
    # citation fields are complete and point at the uploaded document
    c = cites[0]
    for key in ("chunk_id", "document_id", "source", "heading_path", "snippet", "score"):
        assert key in c
    assert c["document_id"] == doc["id"]
    assert c["source"] == "python_note.md"
    assert "函数参数传递" in (c["heading_path"] or "")
    assert 0 < c["score"] <= 1



@pytest.mark.asyncio
async def test_tutor_without_documents_has_empty_citations_and_explicit_note(client):
    headers = await auth_headers(client, "rag_tutor_nodoc")
    course_id, kp_id = await get_first_course_and_kp()
    sid = await _start_session(client, headers, course_id, kp_id)
    res = await client.post(
        f"/api/sessions/{sid}/answer",
        json={"content": "应该还是 [1, 2, 3]，因为修改的是局部变量。"},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    meta = res.json()["reply"]["meta"]
    assert meta["citations"] == []
    assert meta["retrieval"]["ok"] is True
    assert "未检索到" in (meta["retrieval"]["message"] or "")


@pytest.mark.asyncio
async def test_tutor_retrieval_failure_is_explicit_and_does_not_fabricate(client, mock_embedding):
    headers = await auth_headers(client, "rag_tutor_fail")
    course_id, kp_id = await get_first_course_and_kp()
    await _upload(client, headers, course_id, "note.md", "# 函数参数传递\n\n列表是可变对象。", kp_id=kp_id)
    sid = await _start_session(client, headers, course_id, kp_id)
    mock_embedding.fail_kind = "timeout"
    try:
        res = await client.post(
            f"/api/sessions/{sid}/answer",
            json={"content": "应该还是 [1, 2, 3]，因为修改的是局部变量。"},
            headers=headers,
        )
    finally:
        mock_embedding.fail_kind = None
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["reply"] is not None  # teaching continues, not blocked
    meta = body["reply"]["meta"]
    assert meta["retrieval"]["ok"] is False
    assert meta["retrieval"]["error_kind"] == "timeout"
    assert meta["citations"] == []  # never invented


@pytest.mark.asyncio
async def test_tutor_never_cites_other_users_documents(client):
    headers_owner = await auth_headers(client, "rag_tutor_owner")
    headers_other = await auth_headers(client, "rag_tutor_other")
    course_id, kp_id = await get_first_course_and_kp()
    doc = await _upload(
        client, headers_owner, course_id, "owner_note.md",
        "# 函数参数传递\n\n这是 owner 上传的独家笔记：列表是可变对象。", kp_id=kp_id,
    )
    sid = await _start_session(client, headers_other, course_id, kp_id)
    res = await client.post(
        f"/api/sessions/{sid}/answer",
        json={"content": "函数里修改的是局部变量。"},
        headers=headers_other,
    )
    assert res.status_code == 200, res.text
    meta = res.json()["reply"]["meta"]
    assert meta["citations"] == []
    assert all(c["document_id"] != doc["id"] for c in meta["citations"])


@pytest.mark.asyncio
async def test_hint_and_regenerate_also_attach_citations(client):
    headers = await auth_headers(client, "rag_tutor_hint")
    course_id, kp_id = await get_first_course_and_kp()
    await _upload(client, headers, course_id, "note.md", "# 函数参数传递\n\n列表是可变对象，append 修改原列表。", kp_id=kp_id)
    sid = await _start_session(client, headers, course_id, kp_id)

    hint = await client.post(f"/api/sessions/{sid}/hint", json={"level": 1}, headers=headers)
    assert hint.status_code == 200, hint.text
    hmeta = hint.json()["meta"]
    assert "citations" in hmeta and "retrieval" in hmeta

    regen = await client.post(f"/api/sessions/{sid}/regenerate", headers=headers)
    assert regen.status_code == 200, regen.text
    rmeta = regen.json()["meta"]
    assert "citations" in rmeta and "retrieval" in rmeta


@pytest.mark.asyncio
async def test_retrieval_block_is_injected_into_tutor_prompt(client, _mock_llm, monkeypatch):
    """The actual prompt sent to the LLM carries the numbered retrieval block."""
    headers = await auth_headers(client, "rag_tutor_prompt")
    course_id, kp_id = await get_first_course_and_kp()
    await _upload(client, headers, course_id, "note.md", "# 函数参数传递\n\n列表是可变对象，append 修改原列表。", kp_id=kp_id)

    captured: list = []
    from tests.conftest import MockProvider

    orig_chat = MockProvider.chat

    async def spy_chat(self, messages, **kwargs):
        captured.append(messages)
        return await orig_chat(self, messages, **kwargs)

    # _mock_llm patches ModelProvider with a closure over the default MockProvider
    # instance; patch chat on that instance instead of the class.
    monkeypatch.setattr(_mock_llm, "chat", spy_chat.__get__(_mock_llm, MockProvider))

    sid = await _start_session(client, headers, course_id, kp_id)
    res = await client.post(
        f"/api/sessions/{sid}/answer",
        json={"content": "函数里修改的是局部变量。"},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    joined = "\n".join(m.get("content", "") for msgs in captured for m in msgs)
    assert "检索到的学习资料（本轮）" in joined
    assert "note.md" in joined
    assert "列表是可变对象" in joined
