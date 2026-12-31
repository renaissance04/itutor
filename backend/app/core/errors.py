from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse


class AppError(Exception):
    def __init__(self, message: str, code: str = "app_error", status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class NotFoundError(AppError):
    def __init__(self, message: str = "资源不存在"):
        super().__init__(message, code="not_found", status_code=404)


class ForbiddenError(AppError):
    def __init__(self, message: str = "无权访问该资源"):
        super().__init__(message, code="forbidden", status_code=403)


class AuthError(AppError):
    def __init__(self, message: str = "认证失败"):
        super().__init__(message, code="unauthorized", status_code=401)


class ConflictError(AppError):
    def __init__(self, message: str = "资源冲突"):
        super().__init__(message, code="conflict", status_code=409)


class ValidationError(AppError):
    def __init__(self, message: str = "参数校验失败"):
        super().__init__(message, code="validation_error", status_code=422)


class RateLimitError(AppError):
    def __init__(self, message: str = "请求频率过高，请稍后再试"):
        super().__init__(message, code="rate_limited", status_code=429)


class LLMNotConfiguredError(AppError):
    """The user has not configured (or verified) their own LLM API; AI features are blocked."""

    def __init__(self, message: str = "使用 AI 教学前，请先配置你自己的大模型 API"):
        super().__init__(message, code="llm_not_configured", status_code=402)


class LLMInvalidError(AppError):
    """The user's own LLM API was rejected by the provider (bad key / quota / model)."""

    def __init__(self, message: str = "你的大模型 API Key 无效或已失效，请重新配置", error_kind: str = "auth"):
        super().__init__(message, code="llm_invalid", status_code=422)
        self.error_kind = error_kind


class EmbeddingNotConfiguredError(AppError):
    """The platform embedding service (EMBEDDING_API_KEY / BASE_URL) is not configured."""

    def __init__(self, message: str = "向量检索服务尚未配置（缺少 Embedding API 配置），请联系管理员或稍后重试"):
        super().__init__(message, code="embedding_not_configured", status_code=402)


class EmbeddingFailedError(AppError):
    """Calling the embedding provider failed; the caller must not pretend it succeeded."""

    def __init__(self, message: str = "文档向量化失败，请稍后重试", error_kind: str = "error"):
        super().__init__(message, code="embedding_failed", status_code=422)
        self.error_kind = error_kind


class CitationError(AppError):
    """Raised when a citation is not backed by this turn's retrieval result."""

    def __init__(self, message: str = "引用来源无效"):
        super().__init__(message, code="invalid_citation", status_code=422)


def register_error_handlers(app) -> None:
    from fastapi.exceptions import RequestValidationError

    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError):
        payload = {"detail": exc.message, "code": exc.code}
        error_kind = getattr(exc, "error_kind", None)
        if error_kind:
            payload["error_kind"] = error_kind
            payload["retryable"] = error_kind not in {"auth", "quota", "quota_exhausted"}
        return JSONResponse(status_code=exc.status_code, content=payload)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={"detail": "参数校验失败", "code": "validation_error", "errors": exc.errors()},
        )

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception):
        return JSONResponse(
            status_code=500,
            content={"detail": "服务器内部错误", "code": "internal_error"},
        )
