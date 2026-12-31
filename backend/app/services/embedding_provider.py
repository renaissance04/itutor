from __future__ import annotations

"""Embedding provider (OpenAI-compatible ``POST {base_url}/embeddings``).

Hard rules (see docs/RAG2_DESIGN.md §5):

* The key comes from ``EMBEDDING_API_KEY`` only and is independent from the
  per-account ``LLM_API_KEY``; it is never stored in the DB, never returned to
  the browser and never written to logs.
* Any failure is classified and reported: no fake vectors, no random vectors,
  no silent fallback to keyword search. Callers (DocumentService /
  RetrievalService / TutorService) must treat a non-ok result as an explicit
  failure.
"""

import asyncio
import math
import time
from dataclasses import dataclass, field

import httpx

from app.core.config import settings

MAX_BATCH_SIZE = 32
MAX_INPUT_CHARS = 2000

EMBEDDING_ERROR_KINDS = (
    "not_configured",
    "auth",
    "quota",
    "model_not_found",
    "unsupported",
    "timeout",
    "network",
    "bad_response",
    "dim_mismatch",
    "empty",
)


@dataclass
class EmbeddingResult:
    vectors: list[list[float]] = field(default_factory=list)
    model: str = ""
    dim: int = 0
    latency_ms: int = 0
    status: str = "ok"  # ok / error / timeout
    error_kind: str | None = None
    error_message: str | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.status == "ok" and bool(self.vectors)


def classify_embedding_status(code: int, body: str = "") -> tuple[str, str]:
    """Map an upstream HTTP error to (error_kind, user-facing Chinese message)."""
    low = (body or "").lower()
    if code in (401, 403):
        return "auth", "Embedding 服务鉴权失败，请检查 EMBEDDING_API_KEY 是否有效"
    if code == 402 or "insufficient_quota" in low or "quota" in low or "余额" in low or "欠费" in low:
        return "quota", "Embedding 服务额度不足，请检查账户余额"
    if code == 429:
        return "quota", "Embedding 服务请求过于频繁（429），请稍后重试"
    if code == 404 or "model_not_found" in low or "does not exist" in low or "model" in low and "not found" in low:
        return "model_not_found", "Embedding 模型不存在（404），请检查 EMBEDDING_MODEL 与 EMBEDDING_BASE_URL"
    if code == 400 and ("not support" in low or "unsupported" in low or "embeddings" in low and "not" in low):
        return "unsupported", f"该服务不支持 Embedding 模型或参数（400）：{body[:120]}"
    if code == 400:
        return "unsupported", f"Embedding 请求被拒绝（400）：{body[:120]}"
    if code >= 500:
        return "bad_response", f"Embedding 服务端异常（HTTP {code}），请稍后重试"
    return "bad_response", f"Embedding 服务返回错误（HTTP {code}）"


def _normalize_text(text: str, max_chars: int) -> str:
    t = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(t) > max_chars:
        t = t[:max_chars]
    return t


def _validate_vectors(raw_items, expected: int, expected_dim: int) -> tuple[str | None, str | None]:
    """Return (error_kind, message) or (None, None) when the payload is valid."""
    if not isinstance(raw_items, list) or len(raw_items) != expected:
        return "bad_response", f"Embedding 返回条数与输入不一致（期望 {expected}，实际 {len(raw_items) if isinstance(raw_items, list) else '非数组'}）"
    if expected == 0:
        return "empty", "没有可向量化的文本"
    dim = None
    for item in raw_items:
        if not isinstance(item, dict):
            return "bad_response", "Embedding 返回结构非法"
        vec = item.get("embedding")
        if not isinstance(vec, list) or not vec:
            return "empty", "Embedding 返回了空向量"
        if dim is None:
            dim = len(vec)
        elif len(vec) != dim:
            return "dim_mismatch", "Embedding 返回的各条向量维度不一致"
        for v in vec:
            if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(float(v)):
                return "bad_response", "Embedding 返回了非数值向量"
    if expected_dim and dim != expected_dim:
        return "dim_mismatch", f"Embedding 维度不符（期望 {expected_dim}，实际 {dim}）"
    return None, None


class EmbeddingProvider:
    """OpenAI-compatible embeddings client with strict validation."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        dimensions: int | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
        batch_size: int | None = None,
        max_input_chars: int | None = None,
    ) -> None:
        self.api_key = (settings.embedding_api_key if api_key is None else api_key).strip()
        self.base_url = (settings.embedding_base_url if base_url is None else base_url).strip().rstrip("/")
        self.model = model or settings.embedding_model
        self.dimensions = int(settings.embedding_dimensions if dimensions is None else dimensions)
        self.timeout = timeout if timeout is not None else settings.embedding_timeout
        self.max_retries = max_retries if max_retries is not None else settings.embedding_max_retries
        self.batch_size = min(MAX_BATCH_SIZE, batch_size or settings.embedding_batch_size or MAX_BATCH_SIZE)
        self.max_input_chars = max_input_chars or settings.embedding_max_input_chars or MAX_INPUT_CHARS

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self.base_url)

    @property
    def provider_name(self) -> str:
        return "openai-compatible"

    def _headers(self) -> dict[str, str]:
        # NOTE: keep the key out of __repr__/logs; only used for the auth header.
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    async def _request(self, texts: list[str]) -> EmbeddingResult:
        started = time.perf_counter()
        payload: dict = {"model": self.model, "input": texts}
        if self.dimensions and self.dimensions > 0:
            payload["dimensions"] = self.dimensions
        last_error_kind: str | None = None
        last_error_msg: str | None = None
        last_error: str | None = None
        for attempt in range(self.max_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    resp = await client.post(
                        f"{self.base_url}/embeddings",
                        headers=self._headers(),
                        json=payload,
                    )
                if resp.status_code == 429 or resp.status_code >= 500:
                    last_error = f"HTTP {resp.status_code}"
                    if attempt < self.max_retries:
                        await asyncio.sleep(0.5 * (attempt + 1))
                        continue
                    kind, msg = classify_embedding_status(resp.status_code, resp.text[:300])
                    return EmbeddingResult(
                        model=self.model, status="error", error_kind=kind, error_message=msg,
                        error=resp.text[:300], latency_ms=int((time.perf_counter() - started) * 1000),
                    )
                if resp.status_code >= 400:
                    kind, msg = classify_embedding_status(resp.status_code, resp.text[:300])
                    return EmbeddingResult(
                        model=self.model, status="error", error_kind=kind, error_message=msg,
                        error=f"HTTP {resp.status_code}: {resp.text[:200]}",
                        latency_ms=int((time.perf_counter() - started) * 1000),
                    )
                try:
                    data = resp.json()
                except Exception:
                    return EmbeddingResult(
                        model=self.model, status="error", error_kind="bad_response",
                        error_message="Embedding 服务返回的响应不是合法 JSON",
                        latency_ms=int((time.perf_counter() - started) * 1000),
                    )
                data_items = data.get("data") if isinstance(data, dict) else None
                if isinstance(data_items, list):
                    # OpenAI returns items with an index; sort by it when present
                    try:
                        data_items = sorted(data_items, key=lambda x: x.get("index", 0))
                    except Exception:
                        pass
                err_kind, err_msg = _validate_vectors(data_items, len(texts), self.dimensions)
                if err_kind:
                    return EmbeddingResult(
                        model=self.model, status="error", error_kind=err_kind, error_message=err_msg,
                        error=err_msg, latency_ms=int((time.perf_counter() - started) * 1000),
                    )
                vectors = [[float(v) for v in item["embedding"]] for item in data_items]
                return EmbeddingResult(
                    vectors=vectors, model=self.model, dim=len(vectors[0]),
                    latency_ms=int((time.perf_counter() - started) * 1000), status="ok",
                )
            except (httpx.TimeoutException, asyncio.TimeoutError) as exc:
                last_error_kind, last_error_msg, last_error = "timeout", "Embedding 请求超时，请稍后重试", f"timeout: {exc}"
                if attempt < self.max_retries:
                    await asyncio.sleep(0.5 * (attempt + 1))
                    continue
                return EmbeddingResult(
                    model=self.model, status="timeout", error_kind="timeout", error_message=last_error_msg,
                    error=last_error, latency_ms=int((time.perf_counter() - started) * 1000),
                )
            except Exception as exc:  # network / DNS / TLS
                last_error_kind, last_error_msg = "network", "无法连接 Embedding 服务，请检查网络或 EMBEDDING_BASE_URL"
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt < self.max_retries:
                    await asyncio.sleep(0.5 * (attempt + 1))
                    continue
                return EmbeddingResult(
                    model=self.model, status="error", error_kind="network", error_message=last_error_msg,
                    error=last_error, latency_ms=int((time.perf_counter() - started) * 1000),
                )
        return EmbeddingResult(
            model=self.model, status="timeout" if last_error_kind == "timeout" else "error",
            error_kind=last_error_kind or "error", error_message=last_error_msg or "Embedding 请求失败",
            error=last_error, latency_ms=int((time.perf_counter() - started) * 1000),
        )

    async def embed_text(self, text: str) -> EmbeddingResult:
        if not self.configured:
            return EmbeddingResult(
                model=self.model, status="error", error_kind="not_configured",
                error_message="Embedding 服务尚未配置（缺少 EMBEDDING_API_KEY 或 EMBEDDING_BASE_URL）",
            )
        t = _normalize_text(text, self.max_input_chars)
        if not t:
            return EmbeddingResult(model=self.model, status="error", error_kind="empty", error_message="文本为空，无法生成向量")
        return await self._request([t])

    async def embed_batch(self, texts: list[str], batch_size: int | None = None) -> EmbeddingResult:
        """Embed many texts. Any failing shard fails the whole call (no partial writes)."""
        if not self.configured:
            return EmbeddingResult(
                model=self.model, status="error", error_kind="not_configured",
                error_message="Embedding 服务尚未配置（缺少 EMBEDDING_API_KEY 或 EMBEDDING_BASE_URL）",
            )
        if not texts:
            return EmbeddingResult(model=self.model, status="error", error_kind="empty", error_message="没有可向量化的文本")
        starts = time.perf_counter()
        cleaned = [_normalize_text(t, self.max_input_chars) for t in texts]
        if any(not t for t in cleaned):
            return EmbeddingResult(model=self.model, status="error", error_kind="empty", error_message="存在空文本，无法向量化")
        size = min(MAX_BATCH_SIZE, batch_size or self.batch_size)
        all_vectors: list[list[float]] = []
        dim = 0
        for i in range(0, len(cleaned), size):
            result = await self._request(cleaned[i : i + size])
            if not result.ok:
                return result
            if dim == 0:
                dim = result.dim
            elif result.dim != dim:
                return EmbeddingResult(
                    model=self.model, status="error", error_kind="dim_mismatch",
                    error_message="不同批次的 Embedding 维度不一致",
                )
            all_vectors.extend(result.vectors)
        if len(all_vectors) != len(cleaned):
            return EmbeddingResult(
                model=self.model, status="error", error_kind="bad_response",
                error_message="Embedding 返回条数与输入不一致",
            )
        return EmbeddingResult(
            vectors=all_vectors, model=self.model, dim=dim,
            latency_ms=int((time.perf_counter() - starts) * 1000), status="ok",
        )

    async def health_check(self) -> EmbeddingResult:
        """Send one tiny text to verify key / base_url / model / dimensions."""
        return await self.embed_text("health check")


def embedding_provider_configured() -> bool:
    return bool(settings.embedding_api_key.strip() and settings.embedding_base_url.strip())


def get_embedding_provider() -> EmbeddingProvider:
    """Return the configured provider (constructed from settings each time so
    environment changes in tests/deployments take effect)."""
    return EmbeddingProvider()


def embedding_status() -> dict:
    """Public status for UI surfaces: never includes the key or full URL."""
    return {
        "configured": embedding_provider_configured(),
        "model": settings.embedding_model,
        "dimensions": settings.embedding_dimensions or None,
    }
