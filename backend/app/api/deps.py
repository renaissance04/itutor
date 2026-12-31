from __future__ import annotations

from collections.abc import AsyncGenerator

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.errors import AuthError, ForbiddenError
from app.core.ratelimit import check_rate_limit
from app.core.security import decode_access_token
from app.models.user import User
from app.repositories.users import UserRepository

bearer = HTTPBearer(auto_error=False)


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    if credentials is None:
        raise AuthError("缺少认证信息")
    try:
        payload = decode_access_token(credentials.credentials)
    except Exception:
        raise AuthError("登录已过期或无效，请重新登录")
    user_id = payload.get("sub")
    if not user_id:
        raise AuthError("无效的令牌")
    user = await UserRepository(db).get(user_id)
    if user is None:
        raise AuthError("用户不存在")
    if not user.is_active:
        raise AuthError("账号已被禁用")
    # per-user rate limit
    check_rate_limit(f"user:{user.id}")
    return user


def require_roles(*roles: str):
    async def _dep(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise ForbiddenError("当前角色无权执行该操作")
        return user

    return _dep


async def require_llm_configured(user: User = Depends(get_current_user)) -> User:
    """Block AI endpoints unless the account has its own verified API key."""
    from app.services.user_llm import provider_for_user

    provider_for_user(user)  # raises LLMNotConfiguredError (402) with an explicit message
    return user


async def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> User | None:
    if credentials is None:
        return None
    try:
        payload = decode_access_token(credentials.credentials)
    except Exception:
        return None
    user = await UserRepository(db).get(payload.get("sub", ""))
    return user


__all__ = ["get_db", "get_current_user", "require_roles", "require_llm_configured", "get_optional_user", "bearer"]
