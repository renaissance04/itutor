from __future__ import annotations

"""Per-account LLM API configuration.

Every account MUST bring and verify its own API key before using any AI
service (workbench, hint, regenerate, report analysis, chat stream).

- The key is stored encrypted at rest (see ``encrypt_secret`` / ``decrypt_secret``)
  and never returned to the browser — only a masked form is exposed.
- ``provider_for_user(user)`` raises ``LLMNotConfiguredError`` (HTTP 402) when the
  account has no usable key, and ``LLMInvalidError`` (HTTP 422) when the key has
  not been verified or the provider rejects it.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import urlparse

from app.core.errors import LLMInvalidError, LLMNotConfiguredError, ValidationError
from app.core.security import decrypt_secret, encrypt_secret, mask_secret
from app.services.model_provider import LLMResult, ModelProvider

# Presets shown in the settings UI.
LLM_PRESETS: list[dict[str, str]] = [
    {
        "id": "deepseek",
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "docs_url": "https://platform.deepseek.com/api_keys",
    },
    {
        "id": "openai",
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "docs_url": "https://platform.openai.com/api-keys",
    },
    {
        "id": "moonshot",
        "label": "Kimi (Moonshot)",
        "base_url": "https://api.moonshot.cn/v1",
        "model": "moonshot-v1-8k",
        "docs_url": "https://platform.moonshot.cn/console/api-keys",
    },
    {
        "id": "qwen",
        "label": "通义千问 (DashScope)",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
        "docs_url": "https://bailian.console.aliyun.com/",
    },
]


def preset_for(provider: str | None) -> dict[str, str] | None:
    for p in LLM_PRESETS:
        if p["id"] == provider:
            return p
    return None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def set_user_llm(
    user: object,
    *,
    provider: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
) -> None:
    """Store (or update) the account's own LLM credentials.

    Leaving ``api_key`` empty keeps the existing key (so the user can change
    model/base_url without re-typing the secret). Setting a new key resets the
    verification flag: the user must pass the connection test again.
    """
    preset = preset_for(provider)
    if provider and preset is None and provider != "custom":
        raise ValidationError("不支持的模型服务商")

    if base_url is not None and base_url.strip():
        user.llm_base_url = base_url.strip().rstrip("/")
    elif preset is not None:
        user.llm_base_url = preset["base_url"]

    if model is not None and model.strip():
        user.llm_model = model.strip()
    elif preset is not None:
        user.llm_model = preset["model"]

    if provider:
        user.llm_provider = provider

    if api_key is not None and api_key.strip():
        user.llm_api_key_enc = encrypt_secret(api_key.strip())
        # A newly supplied key must be verified before AI features unlock.
        user.llm_verified_at = None

    if not getattr(user, "llm_api_key_enc", None):
        raise ValidationError("请填写 API Key")
    if not getattr(user, "llm_base_url", None):
        raise ValidationError("请填写 Base URL")
    if not getattr(user, "llm_model", None):
        raise ValidationError("请填写模型名称")
    user.llm_configured_at = _now()


def clear_user_llm(user: object) -> None:
    user.llm_provider = None
    user.llm_api_key_enc = None
    user.llm_base_url = None
    user.llm_model = None
    user.llm_configured_at = None
    user.llm_verified_at = None


def user_api_key(user: object) -> str:
    return decrypt_secret(getattr(user, "llm_api_key_enc", None))


def is_user_llm_configured(user: object | None) -> bool:
    if user is None:
        return False
    key = decrypt_secret(getattr(user, "llm_api_key_enc", None))
    base_url = (getattr(user, "llm_base_url", None) or "").strip()
    model = (getattr(user, "llm_model", None) or "").strip()
    return bool(key and base_url and model)


def is_user_llm_verified(user: object | None) -> bool:
    return bool(getattr(user, "llm_verified_at", None))


def user_llm_status(user: object | None) -> dict:
    configured = is_user_llm_configured(user)
    key = user_api_key(user) if configured else ""
    base_url = (getattr(user, "llm_base_url", None) or "").rstrip("/") or None
    return {
        "configured": configured,
        "verified": bool(configured and is_user_llm_verified(user)),
        "provider": getattr(user, "llm_provider", None),
        "base_url": base_url,
        "model": getattr(user, "llm_model", None),
        "api_key_masked": mask_secret(key) if configured else None,
        "configured_at": (
            user.llm_configured_at.isoformat() if getattr(user, "llm_configured_at", None) else None
        ),
        "verified_at": (
            user.llm_verified_at.isoformat() if getattr(user, "llm_verified_at", None) else None
        ),
    }


@dataclass
class LLMStatus:
    configured: bool
    provider: str | None
    base_url: str | None
    base_url_host: str | None
    model: str | None
    api_key_masked: str | None
    timeout: float
    max_retries: int
    env_vars: list[str]

    def as_dict(self) -> dict:
        return {
            "configured": self.configured,
            "provider": self.provider,
            "base_url": self.base_url,
            "base_url_host": self.base_url_host,
            "model": self.model,
            "api_key_masked": self.api_key_masked,
            "timeout": self.timeout,
            "max_retries": self.max_retries,
            "env_vars": self.env_vars,
        }


def _build_user_provider(user: object | None) -> ModelProvider:
    """Build the account's provider from stored credentials (no verification check)."""
    if user is None:
        raise LLMNotConfiguredError("未找到账号信息，无法校验 API Key")
    if not is_user_llm_configured(user):
        raise LLMNotConfiguredError(
            "使用 AI 教学前，请先在「学习档案 → 我的 API 配置」中填写并验证你自己的大模型 API Key"
        )
    return ModelProvider(
        api_key=user_api_key(user),
        base_url=user.llm_base_url,
        model=user.llm_model,
    )


def provider_for_user(user: object | None) -> ModelProvider:
    """Return the account-owned provider, requiring a verified key."""
    provider = _build_user_provider(user)
    if not is_user_llm_verified(user):
        raise LLMNotConfiguredError(
            "你的 API Key 尚未通过连接验证，请先在「学习档案 → 我的 API 配置」中点击「测试连接」"
        )
    return provider


async def verify_user_llm(user: object) -> LLMResult:
    """Send a tiny real request with the account's own key to prove it works.

    The token budget is deliberately generous: reasoning models may spend their
    ``max_tokens`` budget on hidden ``reasoning_content`` and return an empty
    ``content`` when the budget is too small (e.g. ``max_tokens=16``), which
    would wrongly look like a broken key.
    """
    provider = _build_user_provider(user)
    return await provider.chat(
        [{"role": "user", "content": "请回复：OK"}],
        max_tokens=256,
    )


def mark_user_llm_verified(user: object) -> None:
    user.llm_verified_at = _now()


def mark_user_llm_unverified(user: object) -> None:
    user.llm_verified_at = None


def llm_status(user: object | None = None) -> LLMStatus:
    """Legacy server-status view, kept for compatibility only."""
    base_url = (getattr(user, "llm_base_url", None) or "").rstrip("/") or None
    configured = is_user_llm_configured(user)
    return LLMStatus(
        configured=configured,
        provider=getattr(user, "llm_provider", None),
        base_url=base_url,
        base_url_host=urlparse(base_url).hostname if base_url else None,
        model=getattr(user, "llm_model", None),
        api_key_masked=user_llm_status(user).get("api_key_masked") if configured else None,
        timeout=60.0,
        max_retries=2,
        env_vars=[],
    )


__all__ = [
    "LLM_PRESETS",
    "LLMStatus",
    "clear_user_llm",
    "is_user_llm_configured",
    "is_user_llm_verified",
    "llm_status",
    "mark_user_llm_unverified",
    "mark_user_llm_verified",
    "preset_for",
    "provider_for_user",
    "set_user_llm",
    "user_api_key",
    "user_llm_status",
    "verify_user_llm",
]
