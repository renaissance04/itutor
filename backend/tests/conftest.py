from __future__ import annotations

import json
import os
import sys
import tempfile
from typing import Any, AsyncIterator

# Must be set before importing app modules (settings are loaded at import time)
_tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp.close()
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{_tmp.name.replace(os.sep, '/')}"
# Tests run against a FAKE LLM provider (explicitly marked Mock mode): the same
# code paths that call the real API are exercised, but the HTTP call is replaced.
os.environ["LLM_API_KEY"] = "test-mock-key"
os.environ["LLM_BASE_URL"] = "https://api.deepseek.com/v1"
os.environ["LLM_MODEL"] = "deepseek-chat"
# Embeddings: tests always use a FAKE deterministic embedding provider (see
# tests/conftest.py::MockEmbeddingProvider patched into EmbeddingProvider).
os.environ["EMBEDDING_API_KEY"] = "test-mock-embedding-key"
os.environ["EMBEDDING_BASE_URL"] = "https://api.mock-embedding.test/v1"
os.environ["EMBEDDING_MODEL"] = "mock-embedding"
os.environ["EMBEDDING_DIMENSIONS"] = "0"  # MockEmbeddingProvider reports dim=64; 0 = no forced dim
# Keep test defaults independent of whatever the developer's local .env uses
# (e.g. a calibrated EMBEDDING_MIN_SCORE for the real embedding model).
os.environ["EMBEDDING_MIN_SCORE"] = "0.30"
os.environ["EMBEDDING_TOP_K"] = "6"
os.environ["RETRIEVAL_MAX_INJECTED"] = "3"
os.environ["RETRIEVAL_MAX_INJECTED_CHARS"] = "1500"
os.environ["UPLOAD_DIR"] = os.path.join(tempfile.gettempdir(), "itutor-test-uploads")
os.environ.setdefault("JWT_SECRET", "test-secret-key-for-tests-only-1234567890")

import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.config import settings  # noqa: E402
from app.core.database import Base, SessionLocal, engine  # noqa: E402
from app.core.ratelimit import reset_rate_limits  # noqa: E402
from app.main import app  # noqa: E402
from app.models.course import Course, KnowledgePoint  # noqa: E402
from app.services.model_provider import LLMResult  # noqa: E402
from app.services import model_provider as mp_module  # noqa: E402
from app.tasks.seed import seed  # noqa: E402


class MockProvider:
    """Deterministic fake LLM for tests. Mirrors ModelProvider's interface.

    Responses follow the prompts' JSON contracts (analyzer/decider/report) and
    are placed below for clarity. This is explicitly a test double.
    """

    def __init__(self, *, fail: LLMResult | None = None):
        self.api_key = "test-mock-key"
        self.base_url = "https://api.deepseek.com/v1"
        self.model = "mock-model"
        self.fail = fail
        self.calls: list[list[dict[str, str]]] = []
        self.reply_text = "好的，我们一起来看看这道题。你觉得最关键的是哪个条件？"

    @property
    def configured(self) -> bool:
        return True

    async def chat(self, messages, **kwargs) -> LLMResult:
        self.calls.append(messages)
        if self.fail is not None:
            return self.fail
        system = messages[0].get("content", "") if messages else ""
        user = messages[-1].get("content", "") if messages else ""
        if "verdict" in system and '"dimensions"' in system:
            # analyzer: infer a verdict from the student's answer text
            answer = user.split("学生回答：", 1)[-1].strip() if "学生回答：" in user else ""
            non_attempt = answer in {"try", "不会", "给点提示"} or len(answer) <= 3
            if non_attempt:
                content = json.dumps(
                    {
                        "verdict": "off_topic",
                        "error_type": None,
                        "explanation_quality": 0,
                        "is_independent": False,
                        "misconception": None,
                        "rationale": "学生未给出实际作答",
                        "dimensions": {"concept": 0, "principle": 0, "code": 0, "application": 0, "transfer": 0},
                    },
                    ensure_ascii=False,
                )
            else:
                wrong = ("局部变量" in answer) or ("42" in answer)
                content = json.dumps(
                    {
                        "verdict": "incorrect" if wrong else "correct",
                        "error_type": "concept" if wrong else None,
                        "explanation_quality": 0 if wrong else 2,
                        "is_independent": True,
                        "misconception": "认为函数内修改的是局部变量" if wrong else None,
                        "rationale": "回答错误，存在概念误解" if wrong else "回答正确，理由基本充分",
                        "dimensions": (
                            {"concept": 1, "principle": 0, "code": 1, "application": 0, "transfer": 0}
                            if wrong
                            else {"concept": 3, "principle": 2, "code": 1, "application": 1, "transfer": 0}
                        ),
                    },
                    ensure_ascii=False,
                )
        elif "next_action" in system and "可选动作" in system:
            # decider: follow the state line "评价结论：<verdict> ... 规则建议：<action>"
            verdict = "correct"
            if "评价结论：incorrect" in system:
                verdict = "incorrect"
            elif "评价结论：partial" in system:
                verdict = "partial"
            elif "评价结论：off_topic" in system:
                verdict = "off_topic"
            if verdict == "incorrect":
                import re as _re2

                m = _re2.search(r"当前提示等级：(\d+)", system)
                cur = int(m.group(1)) if m else 0
                if "规则建议：EXPLAIN_CONCEPT" in system or cur >= 3:
                    action = "EXPLAIN_CONCEPT"
                    hint_level = 4
                else:
                    action = "GIVE_HINT"
                    hint_level = min(4, cur + 1)
            elif "规则建议：GIVE_HINT" in system and verdict != "correct":
                action = "GIVE_HINT"
                hint_level = 1
            elif verdict in {"partial", "off_topic"}:
                action = "ASK_FOLLOWUP"
                hint_level = 0
            else:
                action = "RAISE_DIFFICULTY"
                hint_level = 0
            content = json.dumps(
                {
                    "next_action": action,
                    "reason": "根据评价选择下一步教学动作",
                    "hint_level": hint_level,
                    "next_question_type": "principle",
                    "difficulty": 3,
                    "confidence": 0.8,
                },
                ensure_ascii=False,
            )
        elif "suggestions" in user and "summary" in user:
            content = json.dumps(
                {
                    "summary": "本次作答表现不错，概念理解清晰。",
                    "strengths": ["概念理解"],
                    "weaknesses": ["知识迁移"],
                    "suggestions": [
                        {"title": "进入迁移练习", "detail": "尝试把该机制迁移到新场景中检验。", "kind": "transfer"}
                    ],
                },
                ensure_ascii=False,
            )
        else:
            # reply: quote the student's words for non-attempt turns so the UI/UX
            # contract "reply reacts to what the student said" is observable in Mock mode
            reply = self.reply_text
            if "学生本轮原话：" in system:
                raw = system.split("学生本轮原话：", 1)[1].split("\n", 1)[0].strip()
                if raw:
                    import re as _re

                    m = _re.search(r"""['"]hint_level['"]\s*:\s*(\d+)""", system)
                    lvl = m.group(1) if m else "1"
                    texts = {
                        "1": "我们先抓住关键条件，再想想对象的指向关系。",
                        "2": "注意 a 和 b 是否指向同一个列表对象。",
                        "3": "想一想 append 修改的到底是哪个对象，a 会不会跟着变。",
                    }
                    reply = f"收到「{raw}」——第 {lvl} 级提示：{texts.get(lvl, texts['1'])}"
            content = reply
        return LLMResult(content=content, status="ok", model=self.model, total_tokens=10, latency_ms=5)

    async def stream_chat(self, messages) -> AsyncIterator[dict[str, Any]]:
        result = await self.chat(messages)
        if result.status != "ok":
            yield {"type": "error", "error": result.error, "error_kind": result.error_kind}
            return
        yield {"type": "delta", "content": result.content}
        yield {"type": "done"}


class MockEmbeddingProvider:
    """Deterministic fake embeddings (test double, explicitly marked Mock).

    Similar meaning -> similar vector: texts sharing (CJK bigrams / words) are
    mapped into the same hashed buckets, then L2-normalized. A failure can be
    injected to exercise the "embedding failed must not persist vectors" rule.
    """

    DIM = 64
    _COLLIDE = False  # default off; single hash per token

    def __init__(self, *, fail_kind: str | None = None, vector_dim: int | None = None, configured: bool = True):
        self.fail_kind = fail_kind
        self.vector_dim = vector_dim
        self.model = "mock-embedding"
        self.calls: list[list[str]] = []
        self.configured = configured

    def _embed_one(self, text: str) -> list[float]:
        import hashlib
        import re

        vec = [0.0] * self.DIM
        tokens: list[str] = []
        t = (text or "").lower()
        # drop markdown syntax so heading markers do not become "tokens"
        t = re.sub(r"^#{1,6}\s*", "", t, flags=re.M)
        for m in re.finditer(r"[a-z0-9_]+", t):
            tokens.append(m.group(0))
        cjk_runs = re.findall(r"[\u4e00-\u9fff]+", t)
        for run in cjk_runs:
            tokens.extend(run[i : i + 2] for i in range(len(run) - 1))
            if len(run) == 1:
                tokens.append(run)  # only single-char runs need unigram tokens
        if not tokens:
            tokens = [t or " "]
        for tok in tokens:
            h = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16)
            # spread each token over 3 buckets to reduce hash collisions between
            # unrelated tokens (deterministic, still lexical-overlap driven)
            vec[h % self.DIM] += 1.0
        norm = sum(v * v for v in vec) ** 0.5
        if norm == 0:
            vec[0] = 1.0
            norm = 1.0
        return [round(v / norm, 6) for v in vec]

    async def embed_text(self, text: str) -> EmbeddingResult:
        return await self.embed_batch([text])

    async def embed_batch(self, texts: list[str], batch_size: int | None = None) -> EmbeddingResult:
        from app.services.embedding_provider import EmbeddingResult

        self.calls.append(list(texts))
        if self.fail_kind:
            return EmbeddingResult(
                model=self.model, status="error", error_kind=self.fail_kind,
                error_message=f"mock embedding failure ({self.fail_kind})",
            )
        if not texts:
            return EmbeddingResult(model=self.model, status="error", error_kind="empty", error_message="no text")
        dim = self.vector_dim or self.DIM
        vectors = [self._embed_one(t)[:dim] + [0.0] * max(0, dim - self.DIM) for t in texts]
        return EmbeddingResult(vectors=vectors, model=self.model, dim=dim, status="ok")

    async def health_check(self) -> EmbeddingResult:
        return await self.embed_text("健康检查")


@pytest.fixture(autouse=True)
def mock_embedding(monkeypatch):
    """Auto-used fake embedding provider; override attributes to inject failures."""
    fake = MockEmbeddingProvider()
    import app.knowledge.document_service as ds
    import app.knowledge.retrieval_service as rs
    import app.services.embedding_provider as ep

    monkeypatch.setattr(ep, "get_embedding_provider", lambda: fake)
    monkeypatch.setattr(ds, "EmbeddingProvider", lambda *a, **k: fake)
    monkeypatch.setattr(rs, "EmbeddingProvider", lambda *a, **k: fake)
    return fake


@pytest.fixture(autouse=True)
def _mock_llm(monkeypatch):
    """Every test uses the Mock provider unless it explicitly overrides it."""
    provider = MockProvider()
    monkeypatch.setattr(mp_module, "_default_provider", provider)
    # provider_for_user builds a fresh ModelProvider from settings -> patch the class
    monkeypatch.setattr("app.services.user_llm.ModelProvider", lambda **kwargs: provider)
    return provider


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _setup_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    async with SessionLocal() as db:
        await seed()
        await db.commit()
    yield
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest_asyncio.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.fixture(autouse=True)
def _reset_limits():
    reset_rate_limits()
    yield
    reset_rate_limits()


async def provision_llm_key(client: AsyncClient, headers: dict) -> None:
    """Give a test account its own API key and mark it verified (Mock provider)."""
    res = await client.put(
        "/api/auth/llm",
        json={
            "provider": "deepseek",
            "api_key": "sk-test-mock-key-000000",
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
        },
        headers=headers,
    )
    assert res.status_code == 200, res.text
    t = await client.post("/api/auth/llm/test", headers=headers)
    assert t.status_code == 200, t.text
    assert t.json().get("ok") is True, t.text


async def register_and_login(client: AsyncClient, username: str) -> dict:
    res = await client.post(
        "/api/auth/register",
        json={
            "username": username,
            "email": f"{username}@example.com",
            "password": username + "123",
            "display_name": username,
        },
    )
    assert res.status_code == 201, res.text
    data = res.json()
    headers = {"Authorization": f"Bearer {data['access_token']}"}
    await provision_llm_key(client, headers)
    return {"token": data["access_token"], "user": data["user"]}


async def auth_headers(client: AsyncClient, username: str) -> dict:
    res = await client.post(
        "/api/auth/register",
        json={
            "username": username,
            "email": f"{username}@example.com",
            "password": username + "123",
            "display_name": username,
        },
    )
    if res.status_code >= 400:
        res = await client.post(
            "/api/auth/login", json={"identifier": username, "password": username + "123"}
        )
    data = res.json()
    headers = {"Authorization": f"Bearer {data['access_token']}"}
    await provision_llm_key(client, headers)
    return headers


async def get_first_course_and_kp():
    async with SessionLocal() as db:
        res = await db.execute(select(Course).where(Course.slug == "python-basics"))
        course = res.scalar_one()
        res2 = await db.execute(
            select(KnowledgePoint)
            .where(KnowledgePoint.course_id == course.id, KnowledgePoint.title == "函数参数传递机制")
        )
        kp = res2.scalar_one()
        return course.id, kp.id


def disable_llm(monkeypatch):
    """Kept for API compatibility; per-account keys are exercised via /auth/llm."""
    provider = MockProvider(
        fail=LLMResult(
            content="", status="error", error="LLM not configured", error_kind="auth",
            error_message="尚未配置大模型 API", model="mock-model",
        )
    )
    monkeypatch.setattr("app.services.user_llm.ModelProvider", lambda **kwargs: provider)
    return provider


def use_failing_llm(monkeypatch, kind: str = "auth"):
    """Simulate a real LLM call failure with a given error kind."""
    from app.services.model_provider import LLMResult

    fail = LLMResult(
        content="",
        status="timeout" if kind == "timeout" else "error",
        error=f"mock failure ({kind})",
        error_kind=kind,
        error_message="模型服务调用失败（测试）",
        model="mock-model",
    )
    provider = MockProvider(fail=fail)
    monkeypatch.setattr("app.services.user_llm.ModelProvider", lambda **kwargs: provider)
    return provider
