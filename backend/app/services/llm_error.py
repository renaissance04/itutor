from __future__ import annotations

"""Strict LLM invocation helpers.

AI features (analysis, teaching strategy, feedback, report analysis) must call
the user's real LLM API. Failures are surfaced as explicit errors instead of
silently falling back to scripted content, so the UI never displays a fake
"AI finished" state. Pure deterministic functions (dimension scoring, mastery
formula, non-attempt classification) stay rule-based by design and do not go
through here.
"""

from collections.abc import Awaitable, Callable

from app.core.errors import AppError
from app.services.model_provider import LLMResult, ModelProvider

ERROR_CODES = {
    "auth": ("llm_auth_failed", 401),
    "quota": ("llm_quota_exhausted", 402),
    "quota_exhausted": ("llm_quota_exhausted", 402),
    "network": ("llm_network_error", 502),
    "timeout": ("llm_timeout", 504),
    "server": ("llm_server_error", 502),
    "bad_response": ("llm_bad_response", 502),
    "error": ("llm_call_failed", 502),
}


class LLMCallError(AppError):
    """A real LLM call failed; carries the classified error kind for the UI."""

    def __init__(self, kind: str, message: str, *, detail: str | None = None):
        code, status = ERROR_CODES.get(kind, ("llm_call_failed", 502))
        super().__init__(message, code=code, status_code=status)
        self.error_kind = kind
        self.detail = detail


def llm_failure(kind: str | None, message: str | None, raw: str | None = None) -> LLMCallError:
    k = kind or "error"
    msg = message or "AI 模型调用失败，请稍后重试"
    return LLMCallError(k, msg, detail=(raw or "")[:300] or None)


async def call_llm(
    provider: ModelProvider,
    messages: list[dict[str, str]],
    *,
    purpose: str,
    on_result: Callable[[LLMResult], Awaitable[None]] | None = None,
    **kwargs,
) -> LLMResult:
    """Call the LLM and raise LLMCallError if it did not succeed."""
    result = await provider.chat(messages, **kwargs)
    if on_result is not None:
        await on_result(result)
    if result.status != "ok" or not (result.content or "").strip():
        raise llm_failure(result.error_kind, result.error_message, result.error)
    return result
