from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

import httpx

from app.core.config import settings


@dataclass
class LLMResult:
    content: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    latency_ms: int = 0
    status: str = "ok"  # ok / error / timeout
    error: str | None = None
    model: str = ""
    error_kind: str | None = None  # auth / quota / network / timeout / server / bad_response
    error_message: str | None = None  # user-facing Chinese message


def classify_http_status(code: int, body: str = "") -> tuple[str, str]:
    """Map an upstream HTTP error to a user-facing (kind, message)."""
    low = (body or "").lower()
    if code in (401, 403):
        return "auth", "API Key 无效或鉴权失败，请在设置中检查 Key 和 Base URL 是否正确"
    if code == 402 or "insufficient_quota" in low or "quota" in low or "余额" in low or "欠费" in low or "credit" in low:
        return "quota", "账户余额不足或额度已耗尽，请到模型服务商处充值后重试"
    if code == 429:
        return "quota", "请求过于频繁或额度受限（429），请稍后重试"
    if code >= 500:
        return "server", f"模型服务端异常（HTTP {code}），请稍后重试"
    if code == 404:
        return "bad_response", "接口或模型不存在（404），请检查 Base URL 与模型名称"
    if code == 400:
        return "bad_response", f"请求被模型服务拒绝（400）：{body[:120]}"
    return "error", f"模型服务返回错误（HTTP {code}）"


class LLMUnavailableError(RuntimeError):
    pass


class ModelProvider:
    """Single entry point for all LLM calls (OpenAI-compatible, e.g. DeepSeek).

    - configured purely from environment variables (never sent to browser)
    - timeout + retry + graceful degradation
    - token usage returned so callers can log it
    - supports streaming and non-streaming
    """

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> None:
        # No server-wide key fallback: every call must be backed by the
        # account's own configured API key (see services/user_llm.py).
        self.api_key = (api_key or "").strip()
        self.base_url = (base_url or settings.llm_base_url).rstrip("/")
        self.model = model or settings.llm_model
        self.timeout = timeout or settings.llm_timeout
        self.max_retries = max_retries if max_retries is not None else settings.llm_max_retries
        self.temperature = temperature if temperature is not None else settings.llm_temperature
        self.max_tokens = max_tokens or settings.llm_max_tokens

    @property
    def configured(self) -> bool:
        return bool(self.api_key.strip())

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    async def chat(
        self,
        messages: list[dict[str, str]],
        *,
        temperature: float | None = None,
        max_tokens: int | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> LLMResult:
        if not self.configured:
            return LLMResult(
                content="", status="error", error="LLM not configured", model=self.model,
                error_kind="auth", error_message="尚未配置大模型 API",
            )

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature if temperature is None else temperature,
            "max_tokens": self.max_tokens if max_tokens is None else max_tokens,
            "stream": False,
        }
        if response_format:
            payload["response_format"] = response_format

        started = time.perf_counter()
        last_error: str | None = None
        for attempt in range(self.max_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    resp = await client.post(
                        f"{self.base_url}/chat/completions",
                        headers=self._headers(),
                        json=payload,
                    )
                if resp.status_code >= 500 or resp.status_code == 429:
                    last_error = f"HTTP {resp.status_code}"
                    if attempt < self.max_retries:
                        await asyncio.sleep(0.6 * (attempt + 1))
                        continue
                    kind, msg = classify_http_status(resp.status_code, resp.text[:300])
                    return LLMResult(
                        content="", status="error", error=last_error, error_kind=kind, error_message=msg,
                        latency_ms=int((time.perf_counter() - started) * 1000), model=self.model,
                    )
                if resp.status_code >= 400:
                    kind, msg = classify_http_status(resp.status_code, resp.text[:300])
                    return LLMResult(
                        content="", status="error", error=f"HTTP {resp.status_code}: {resp.text[:200]}",
                        error_kind=kind, error_message=msg,
                        latency_ms=int((time.perf_counter() - started) * 1000), model=self.model,
                    )
                try:
                    data = resp.json()
                except Exception:
                    return LLMResult(
                        content="", status="error", error="invalid json", error_kind="bad_response",
                        error_message="模型返回的响应格式无法解析，请重试或更换模型",
                        latency_ms=int((time.perf_counter() - started) * 1000), model=self.model,
                    )
                choice = (data.get("choices") or [{}])[0]
                content = (choice.get("message") or {}).get("content") or ""
                if not isinstance(content, str) or not content.strip():
                    return LLMResult(
                        content="", status="error", error="empty content", error_kind="bad_response",
                        error_message="模型返回了空内容，请重试",
                        latency_ms=int((time.perf_counter() - started) * 1000), model=self.model,
                    )
                usage = data.get("usage") or {}
                return LLMResult(
                    content=content,
                    prompt_tokens=int(usage.get("prompt_tokens") or 0),
                    completion_tokens=int(usage.get("completion_tokens") or 0),
                    total_tokens=int(usage.get("total_tokens") or 0),
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    status="ok",
                    model=self.model,
                )
            except (httpx.TimeoutException, asyncio.TimeoutError) as exc:
                last_error = f"timeout: {exc}"
                if attempt < self.max_retries:
                    await asyncio.sleep(0.5 * (attempt + 1))
                    continue
                return LLMResult(
                    content="", status="timeout", error=last_error, error_kind="timeout",
                    error_message="模型请求超时，请稍后重试",
                    latency_ms=int((time.perf_counter() - started) * 1000), model=self.model,
                )
            except Exception as exc:  # network errors etc.
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt < self.max_retries:
                    await asyncio.sleep(0.5 * (attempt + 1))
                    continue
                return LLMResult(
                    content="", status="error", error=last_error, error_kind="network",
                    error_message="无法连接模型服务，请检查网络或 Base URL",
                    latency_ms=int((time.perf_counter() - started) * 1000), model=self.model,
                )
        return LLMResult(
            content="", status="timeout" if last_error and "timeout" in last_error else "error",
            error=last_error, error_kind="timeout" if last_error and "timeout" in last_error else "error",
            error_message="模型请求失败，请稍后重试",
            latency_ms=int((time.perf_counter() - started) * 1000), model=self.model,
        )

    async def stream_chat(self, messages: list[dict[str, str]]) -> AsyncIterator[dict[str, Any]]:
        """Yield {'type': 'delta', 'content': str} events and a final {'type': 'done', ...}."""
        if not self.configured:
            yield {"type": "error", "error": "LLM not configured", "error_kind": "auth", "error_message": "尚未配置大模型 API"}
            return
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        started = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                async with client.stream(
                    "POST", f"{self.base_url}/chat/completions", headers=self._headers(), json=payload
                ) as resp:
                    if resp.status_code >= 400:
                        body = (await resp.aread()).decode("utf-8", errors="ignore")[:300]
                        kind, msg = classify_http_status(resp.status_code, body)
                        yield {"type": "error", "error": f"HTTP {resp.status_code}: {body}", "error_kind": kind, "error_message": msg}
                        return
                    async for line in resp.aiter_lines():
                        if not line or not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        delta = (chunk.get("choices") or [{}])[0].get("delta") or {}
                        if delta.get("content"):
                            yield {"type": "delta", "content": delta["content"]}
                        usage = chunk.get("usage")
                        if usage:
                            yield {"type": "usage", "usage": usage}
        except (httpx.TimeoutException, asyncio.TimeoutError) as exc:
            yield {"type": "error", "error": f"timeout: {exc}", "error_kind": "timeout", "error_message": "模型请求超时，请稍后重试"}
            return
        except Exception as exc:
            yield {"type": "error", "error": f"{type(exc).__name__}: {exc}", "error_kind": "network", "error_message": "无法连接模型服务，请检查网络或 Base URL"}
            return
        yield {"type": "done", "latency_ms": int((time.perf_counter() - started) * 1000), "model": self.model}


_default_provider: ModelProvider | None = None


def get_model_provider() -> ModelProvider:
    global _default_provider
    if _default_provider is None:
        _default_provider = ModelProvider()
    return _default_provider


def set_model_provider(provider: ModelProvider | None) -> None:
    """Test hook to inject a fake provider."""
    global _default_provider
    _default_provider = provider
