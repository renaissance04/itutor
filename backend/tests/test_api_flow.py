from __future__ import annotations

import pytest

from tests.conftest import auth_headers, get_first_course_and_kp


@pytest.mark.asyncio
async def test_register_login_and_me(client):
    res = await client.post(
        "/api/auth/register",
        json={
            "username": "alice",
            "email": "alice@example.com",
            "password": "alice123",
            "display_name": "Alice",
            "role": "student",
        },
    )
    assert res.status_code == 201, res.text
    token = res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    me = await client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["username"] == "alice"

    # duplicate username -> 409
    dup = await client.post(
        "/api/auth/register",
        json={
            "username": "alice",
            "email": "alice2@example.com",
            "password": "alice123",
            "display_name": "Alice2",
        },
    )
    assert dup.status_code == 409

    # login by username or email
    for ident in ("alice", "alice@example.com"):
        login = await client.post("/api/auth/login", json={"identifier": ident, "password": "alice123"})
        assert login.status_code == 200, login.text

    bad = await client.post("/api/auth/login", json={"identifier": "alice", "password": "wrong"})
    assert bad.status_code == 401


@pytest.mark.asyncio
async def test_unauthenticated_access_rejected(client):
    res = await client.get("/api/dashboard")
    assert res.status_code == 401
    res = await client.get("/api/teacher/overview", headers={"Authorization": "Bearer invalid"})
    # teacher module removed in the personal-learning refactor
    assert res.status_code in (401, 404)


@pytest.mark.asyncio
async def test_course_catalog_and_detail(client):
    headers = await auth_headers(client, "catalog_student")
    res = await client.get("/api/courses", headers=headers)
    assert res.status_code == 200
    courses = res.json()
    assert any(c["slug"] == "python-basics" for c in courses)
    course = next(c for c in courses if c["slug"] == "python-basics")
    assert course["knowledge_point_count"] >= 4
    assert len(course["chapters"]) >= 3

    detail = await client.get(f"/api/courses/{course['id']}", headers=headers)
    assert detail.status_code == 200
    body = detail.json()
    kp_titles = [kp["title"] for ch in body["chapters"] for kp in ch["knowledge_points"]]
    assert "函数参数传递机制" in kp_titles
    assert "变量与对象的关系" in kp_titles


@pytest.mark.asyncio
async def test_tutor_session_full_flow(client):
    """Multi-turn Socratic loop: question -> wrong answer -> hint -> correct -> report."""
    headers = await auth_headers(client, "flow_student")
    course_id, kp_id = await get_first_course_and_kp()

    # start session
    res = await client.post(
        "/api/sessions",
        json={"course_id": course_id, "knowledge_point_id": kp_id},
        headers=headers,
    )
    assert res.status_code == 201, res.text
    session = res.json()
    sid = session["id"]
    assert session["knowledge_point_id"] == kp_id

    # welcome + first question
    start = await client.post(f"/api/sessions/{sid}/start", headers=headers)
    assert start.status_code == 200, start.text
    detail = start.json()
    types = [m["message_type"] for m in detail["messages"]]
    assert "welcome" in types
    assert "question" in types

    # turn 1: wrong answer with a common misconception
    r1 = await client.post(
        f"/api/sessions/{sid}/answer",
        json={"content": "应该还是 [1, 2, 3]，因为函数里面修改的是局部变量。"},
        headers=headers,
    )
    assert r1.status_code == 200, r1.text
    t1 = r1.json()
    ev1 = t1["evaluation"]
    assert ev1["verdict"] in {"incorrect", "partial", "off_topic"}
    assert ev1["is_correct"] is False
    assert t1["decision"]["next_action"] == "GIVE_HINT"
    assert t1["decision"]["hint_level"] >= 1
    assert t1["reply"] is not None
    assert t1["question"] is None  # same question, hint only
    assert t1["mastery"]["attempt_count"] == 1

    # turn 2: answer correctly with reasoning -> next question asked
    r2 = await client.post(
        f"/api/sessions/{sid}/answer",
        json={
            "content": "应该输出 [1, 2, 3, 100]。因为 items 和 data 指向同一个列表对象，append 修改的是同一个对象本身，所以外面的 data 也变了。"
        },
        headers=headers,
    )
    assert r2.status_code == 200, r2.text
    t2 = r2.json()
    ev2 = t2["evaluation"]
    assert ev2["verdict"] == "correct"
    assert ev2["is_correct"] is True
    assert t2["decision"]["next_action"] in {"RAISE_DIFFICULTY", "ASK_FOLLOWUP", "KNOWLEDGE_TRANSFER"}
    assert t2["question"] is not None
    assert t2["evaluation"]["hint_count"] >= 1  # hint used on this question
    assert t2["mastery"]["mastery_score"] > t1["mastery"]["mastery_score"]

    # messages persisted and traceable
    msgs = await client.get(f"/api/sessions/{sid}", headers=headers)
    assert msgs.status_code == 200
    body = msgs.json()
    assert body["course_title"] == "Python 编程基础"
    assert body["knowledge_point_title"] == "函数参数传递机制"
    assert len(body["messages"]) >= 6

    evals = await client.get(f"/api/sessions/{sid}/evaluations", headers=headers)
    assert evals.status_code == 200
    assert len(evals.json()) == 2
    assert evals.json()[0]["question_prompt"]

    # finishe session -> report
    fin = await client.post(f"/api/sessions/{sid}/finish", headers=headers)
    assert fin.status_code == 200, fin.text
    payload = fin.json()
    report = payload["report"]
    assert report["questions_answered"] == 2
    assert report["facts_json"]["correct"] == 1
    assert report["rule_inference_json"]["mastery_after"] >= 0
    assert report["ai_analysis_json"]["summary"]
    assert report["ai_suggestions_json"]["items"]
    assert payload["session"]["status"] == "completed"


@pytest.mark.asyncio
async def test_evasive_errors_trigger_explanation_then_retest(client):
    """Repeated wrong answers must escalate hints and eventually explain + retest."""
    headers = await auth_headers(client, "escalate_student")
    course_id, kp_id = await get_first_course_and_kp()
    res = await client.post(
        "/api/sessions", json={"course_id": course_id, "knowledge_point_id": kp_id}, headers=headers
    )
    sid = res.json()["id"]
    await client.post(f"/api/sessions/{sid}/start", headers=headers)

    actions = []
    question = None
    for i in range(4):
        ans = "答案是 42"  # consistently wrong / off-topic
        r = await client.post(f"/api/sessions/{sid}/answer", json={"content": ans}, headers=headers)
        assert r.status_code == 200, r.text
        tick = r.json()
        actions.append(tick["decision"]["next_action"])
        if tick.get("question"):
            question = tick["question"]
    assert "GIVE_HINT" in actions
    assert actions[-1] == "EXPLAIN_CONCEPT", actions
    assert question is not None  # retest question issued after explanation

    # hint endpoint
    hint = await client.post(f"/api/sessions/{sid}/hint", json={}, headers=headers)
    assert hint.status_code == 200, hint.text
    assert hint.json()["hint_level"] >= 1


@pytest.mark.asyncio
async def test_try_is_handled_as_exploration_not_wrong_answer(client):
    """Without an LLM, 'try' must not be scored or answered with a fixed hint script."""
    headers = await auth_headers(client, "try_student")
    course_id, kp_id = await get_first_course_and_kp()
    # the first kp of the seeded course is 变量与对象的关系 (a = [1,2,3] question)
    res = await client.post(
        "/api/sessions", json={"course_id": course_id, "knowledge_point_id": kp_id}, headers=headers
    )
    sid = res.json()["id"]
    start = await client.post(f"/api/sessions/{sid}/start", headers=headers)
    first_q = [m for m in start.json()["messages"] if m["message_type"] == "question"][0]

    replies = []
    for i in range(3):
        r = await client.post(f"/api/sessions/{sid}/answer", json={"content": "try"}, headers=headers)
        assert r.status_code == 200, r.text
        tick = r.json()
        assert tick["evaluation"] is None  # not scored
        assert tick["question"] is None  # still the same question, hint only
        assert tick["reply"]["content"]
        replies.append(tick["reply"]["content"])

    # no evaluation rows were created for non-attempts
    evals = await client.get(f"/api/sessions/{sid}/evaluations", headers=headers)
    assert evals.json() == []

    # replies react to what the student said, differ per level and are not the fixed script
    assert all("try" in x for x in replies)
    assert len(set(replies)) == 3
    assert all("按照这个思路再想想" not in x for x in replies)

    # mastery untouched
    m = await client.get(f"/api/mastery/{kp_id}", headers=headers)
    assert m.status_code == 200
    assert (m.json().get("attempt_count") or 0) == 0

    # the question is still answerable afterwards -> scored normally
    assert "[1, 2, 3]" in first_q["content"]
    r = await client.post(
        f"/api/sessions/{sid}/answer",
        json={"content": "输出 [1, 2, 3, 4]。因为 a 和 b 指向同一个列表对象，append 修改的是对象本身，所以 a 也变了。"},
        headers=headers,
    )
    assert r.status_code == 200, r.text
    tick = r.json()
    assert tick["evaluation"]["verdict"] in {"correct", "partial"}


@pytest.mark.asyncio
async def test_regenerate_and_feedback(client):
    headers = await auth_headers(client, "regen_student")
    course_id, kp_id = await get_first_course_and_kp()
    res = await client.post(
        "/api/sessions", json={"course_id": course_id, "knowledge_point_id": kp_id}, headers=headers
    )
    sid = res.json()["id"]
    await client.post(f"/api/sessions/{sid}/start", headers=headers)
    r = await client.post(
        f"/api/sessions/{sid}/answer",
        json={"content": "输出 [1,2,3,100]，因为 a 和 b 指向同一个列表对象。"},
        headers=headers,
    )
    assert r.status_code == 200
    reply_id = r.json()["reply"]["id"]

    regen = await client.post(f"/api/sessions/{sid}/regenerate", json={}, headers=headers)
    assert regen.status_code == 200, regen.text
    assert regen.json()["content"]

    fb = await client.post(
        f"/api/sessions/messages/{reply_id}/feedback",
        json={"useful": True, "comment": "有帮助"},
        headers=headers,
    )
    assert fb.status_code == 200


@pytest.mark.asyncio
async def test_user_data_isolation(client):
    headers_a = await auth_headers(client, "iso_student_a")
    headers_b = await auth_headers(client, "iso_student_b")
    course_id, kp_id = await get_first_course_and_kp()

    res = await client.post(
        "/api/sessions", json={"course_id": course_id, "knowledge_point_id": kp_id}, headers=headers_a
    )
    sid = res.json()["id"]
    await client.post(f"/api/sessions/{sid}/start", headers=headers_a)

    # B cannot read/answer A's session
    assert (await client.get(f"/api/sessions/{sid}", headers=headers_b)).status_code == 403
    assert (
        await client.post(f"/api/sessions/{sid}/answer", json={"content": "hack"}, headers=headers_b)
    ).status_code == 403
    assert (await client.post(f"/api/sessions/{sid}/finish", headers=headers_b)).status_code == 403

    # B's dashboard has no A data
    dash_b = await client.get("/api/dashboard", headers=headers_b)
    assert dash_b.status_code == 200
    assert dash_b.json()["total_learning_seconds"] == 0

    # B cannot see A's report
    fin = await client.post(f"/api/sessions/{sid}/finish", headers=headers_a)
    report_id = fin.json()["report"]["id"]
    assert (await client.get(f"/api/reports/{report_id}", headers=headers_b)).status_code == 403


@pytest.mark.asyncio
async def test_personal_learner_can_manage_own_content(client):
    headers = await auth_headers(client, "owner_learner")
    other = await auth_headers(client, "other_learner")

    # any learner can create a course and its content
    c = await client.post(
        "/api/courses",
        json={"title": "我的Python笔记", "description": "个人创建", "level": "beginner"},
        headers=headers,
    )
    assert c.status_code == 201, c.text
    course_id = c.json()["id"]

    ch = await client.post(
        f"/api/courses/{course_id}/chapters", json={"title": "第一章", "order_index": 1}, headers=headers
    )
    assert ch.status_code == 201, ch.text
    chapter_id = ch.json()["id"]
    kp = await client.post(
        "/api/courses/knowledge-points",
        json={
            "chapter_id": chapter_id,
            "title": "新知识点",
            "summary": "简介",
            "content": "内容",
            "learning_objective": "目标",
            "difficulty": 2,
        },
        headers=headers,
    )
    assert kp.status_code == 201, kp.text
    kp_id = kp.json()["id"]
    q = await client.post(
        f"/api/courses/knowledge-points/{kp_id}/questions",
        json={"prompt": "什么是新知识点？", "question_type": "concept", "difficulty": 2, "reference_answer": "新知识点是一种概念"},
        headers=headers,
    )
    assert q.status_code == 201, q.text
    question_id = q.json()["id"]

    # another learner cannot edit or delete this course
    assert (await client.patch(f"/api/courses/{course_id}", json={"title": "篡改"}, headers=other)).status_code == 403
    assert (await client.delete(f"/api/courses/{course_id}", headers=other)).status_code == 403
    assert (await client.patch(f"/api/courses/chapters/{chapter_id}", json={"title": "篡改"}, headers=other)).status_code == 403
    assert (await client.patch(f"/api/courses/knowledge-points/{kp_id}", json={"title": "篡改"}, headers=other)).status_code == 403
    assert (await client.patch(f"/api/courses/questions/{question_id}", json={"prompt": "篡改"}, headers=other)).status_code == 403

    # owner can update everything
    assert (await client.patch(f"/api/courses/{course_id}", json={"title": "我的Python笔记v2"}, headers=headers)).status_code == 200
    assert (await client.patch(f"/api/courses/chapters/{chapter_id}", json={"title": "第一章（修订）"}, headers=headers)).status_code == 200
    assert (await client.patch(f"/api/courses/knowledge-points/{kp_id}", json={"title": "新知识点v2"}, headers=headers)).status_code == 200
    assert (await client.patch(f"/api/courses/questions/{question_id}", json={"prompt": "什么是知识点v2？"}, headers=headers)).status_code == 200

    # owner can delete in reverse order
    assert (await client.delete(f"/api/courses/questions/{question_id}", headers=headers)).status_code == 200
    assert (await client.delete(f"/api/courses/knowledge-points/{kp_id}", headers=headers)).status_code == 200
    assert (await client.delete(f"/api/courses/chapters/{chapter_id}", headers=headers)).status_code == 200
    assert (await client.delete(f"/api/courses/{course_id}", headers=headers)).status_code == 200


@pytest.mark.asyncio
async def test_dashboard_mastery_profile_and_report_endpoints(client):
    headers = await auth_headers(client, "dash_student")
    course_id, kp_id = await get_first_course_and_kp()
    res = await client.post(
        "/api/sessions", json={"course_id": course_id, "knowledge_point_id": kp_id}, headers=headers
    )
    sid = res.json()["id"]
    await client.post(f"/api/sessions/{sid}/start", headers=headers)
    await client.post(
        f"/api/sessions/{sid}/answer",
        json={"content": "输出 [1, 2, 3, 100]，因为 a 和 b 指向同一个列表对象，append 修改的是对象本身。"},
        headers=headers,
    )

    dash = await client.get("/api/dashboard", headers=headers)
    assert dash.status_code == 200, dash.text
    d = dash.json()
    assert d["total_points"] > 0
    assert len(d["weekly_trend"]) == 7
    assert d["mastery_distribution"]
    assert isinstance(d["suggestions"], list)

    mastery = await client.get(f"/api/mastery/{kp_id}", headers=headers)
    assert mastery.status_code == 200
    m = mastery.json()
    assert m["mastery_score"] > 0
    assert m["attempt_count"] == 1
    assert m["concept"] > 0

    history = await client.get(f"/api/mastery/{kp_id}/history", headers=headers)
    assert history.status_code == 200
    assert len(history.json()) >= 1

    profile = await client.get("/api/profile", headers=headers)
    assert profile.status_code == 200
    p = profile.json()
    assert p["question_count"] == 1
    assert p["session_count"] >= 1

    reports = await client.get("/api/reports", headers=headers)
    assert reports.status_code == 200

    ev = await client.get("/api/evidence", headers=headers)
    assert ev.status_code == 200
    assert len(ev.json()) >= 1


@pytest.mark.asyncio
async def test_ai_access_requires_own_verified_api_key(client):
    """Every account must configure and verify its own API key before any AI service."""
    # register directly so the account has no key (auth_headers would provision one)
    res = await client.post(
        "/api/auth/register",
        json={
            "username": "nokey_user",
            "email": "nokey@example.com",
            "password": "nokey123",
            "display_name": "NoKey",
        },
    )
    assert res.status_code == 201, res.text
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}

    # status reports not configured
    st = await client.get("/api/auth/llm", headers=headers)
    assert st.status_code == 200
    assert st.json()["configured"] is False
    assert st.json()["verified"] is False

    course_id, kp_id = await get_first_course_and_kp()
    # creating a session is allowed (no AI involved), but opening it is blocked
    s = await client.post(
        "/api/sessions", json={"course_id": course_id, "knowledge_point_id": kp_id}, headers=headers
    )
    assert s.status_code == 201, s.text
    sid = s.json()["id"]

    for method, path, body in [
        ("post", f"/api/sessions/{sid}/start", None),
        ("post", f"/api/sessions/{sid}/answer", {"content": "答案是 42"}),
        ("post", f"/api/sessions/{sid}/hint", {}),
        ("post", f"/api/sessions/{sid}/regenerate", {}),
        ("post", f"/api/sessions/{sid}/finish", None),
        ("get", f"/api/sessions/{sid}/report", None),
        ("post", f"/api/sessions/{sid}/report/analyze", None),
        ("post", f"/api/sessions/{sid}/chat/stream", {"content": "hi"}),
    ]:
        r = await client.request(method, path, json=body, headers=headers)
        assert r.status_code == 402, (path, r.status_code, r.text)
        assert r.json()["code"] == "llm_not_configured"
        assert "API" in r.json()["detail"]

    # saving a key without verifying it still blocks AI
    put = await client.put(
        "/api/auth/llm",
        json={
            "provider": "deepseek",
            "api_key": "sk-new-unverified-key-000",
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
        },
        headers=headers,
    )
    assert put.status_code == 200, put.text
    assert put.json()["configured"] is True
    assert put.json()["verified"] is False
    r = await client.post(f"/api/sessions/{sid}/start", headers=headers)
    assert r.status_code == 402
    assert r.json()["code"] == "llm_not_configured"

    # the connection test unlocks AI
    test = await client.post("/api/auth/llm/test", headers=headers)
    assert test.status_code == 200, test.text
    assert test.json()["ok"] is True
    assert test.json()["verified"] is True
    st = await client.get("/api/auth/llm", headers=headers)
    assert st.json()["verified"] is True
    r = await client.post(f"/api/sessions/{sid}/start", headers=headers)
    assert r.status_code == 200, r.text


@pytest.mark.asyncio
async def test_invalid_api_key_is_reported_and_keeps_ai_blocked(client):
    from app.services.model_provider import LLMResult

    res = await client.post(
        "/api/auth/register",
        json={
            "username": "badkey_user",
            "email": "badkey@example.com",
            "password": "badkey123",
            "display_name": "BadKey",
        },
    )
    assert res.status_code == 201
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}

    await client.put(
        "/api/auth/llm",
        json={
            "provider": "deepseek",
            "api_key": "sk-invalid-key-000",
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
        },
        headers=headers,
    )
    # make the connection test fail with an auth error (invalid key)
    from tests.conftest import MockProvider
    import app.services.user_llm as user_llm_module

    fail = MockProvider(
        fail=LLMResult(
            content="",
            status="error",
            error="401 Unauthorized",
            error_kind="auth",
            error_message="API Key 无效或鉴权失败，请在设置中检查 Key 和 Base URL 是否正确",
            model="mock-model",
        )
    )
    orig = user_llm_module.ModelProvider
    user_llm_module.ModelProvider = lambda **kw: fail
    try:
        test = await client.post("/api/auth/llm/test", headers=headers)
    finally:
        user_llm_module.ModelProvider = orig
    assert test.status_code == 200
    body = test.json()
    assert body["ok"] is False
    assert body["error_kind"] == "auth"
    assert body["verified"] is False
    assert "无效" in body["detail"]

    # an invalid key never unlocks AI
    course_id, kp_id = await get_first_course_and_kp()
    s = await client.post(
        "/api/sessions", json={"course_id": course_id, "knowledge_point_id": kp_id}, headers=headers
    )
    sid = s.json()["id"]
    r = await client.post(f"/api/sessions/{sid}/start", headers=headers)
    assert r.status_code == 402
    assert r.json()["code"] == "llm_not_configured"
