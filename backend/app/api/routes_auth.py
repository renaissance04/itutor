from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.core.config import settings
from app.models.user import User
from app.repositories.users import UserRepository
from app.schemas.auth import (
    ForgotPasswordRequest,
    LLMPresetOut,
    LLMSettingsOut,
    LLMSettingsUpdate,
    LoginRequest,
    PasswordChange,
    PreferencesOut,
    PreferencesUpdate,
    RegisterRequest,
    TokenResponse,
    UserOut,
    UserUpdate,
)
from app.services.auth_service import AuthService
from app.services.user_llm import LLM_PRESETS

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=TokenResponse, status_code=201)
async def register(payload: RegisterRequest, db: AsyncSession = Depends(get_db)):
    service = AuthService(db)
    user = await service.register(
        username=payload.username,
        email=str(payload.email),
        password=payload.password,
        display_name=payload.display_name,
        role=payload.role,
    )
    token = service.create_token(user)
    await db.commit()
    return {
        "access_token": token,
        "expires_in": settings.jwt_access_token_minutes * 60,
        "user": UserOut.model_validate(user),
    }


@router.post("/login", response_model=TokenResponse)
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)):
    service = AuthService(db)
    user, token = await service.login(payload.identifier, payload.password)
    await service.touch_login(user)
    await db.commit()
    return {
        "access_token": token,
        "expires_in": settings.jwt_access_token_minutes * 60,
        "user": UserOut.model_validate(user),
    }


@router.post("/forgot-password")
async def forgot_password(payload: ForgotPasswordRequest):
    # No email delivery configured; return a generic message to avoid account enumeration.
    _ = payload
    return {"detail": "如果该账号存在，我们已向其绑定邮箱发送重置说明。"}


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(get_current_user)):
    return user


@router.patch("/me", response_model=UserOut)
async def update_me(
    payload: UserUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(user, k, v)
    await db.commit()
    return user


@router.post("/change-password")
async def change_password(
    payload: PasswordChange,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await AuthService(db).change_password(user, payload.current_password, payload.new_password)
    await db.commit()
    return {"detail": "密码已更新"}


@router.get("/preferences", response_model=PreferencesOut)
async def get_preferences(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    pref = await UserRepository(db).ensure_preferences(user)
    await db.commit()
    return pref


@router.patch("/preferences", response_model=PreferencesOut)
async def update_preferences(
    payload: PreferencesUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    pref = await UserRepository(db).ensure_preferences(user)
    for k, v in payload.model_dump(exclude_unset=True).items():
        setattr(pref, k, v)
    await db.commit()
    return pref


# ---------------------------------------------------------------------------
# Per-account LLM API configuration (mandatory; each account uses its own key)
# ---------------------------------------------------------------------------
@router.get("/llm", response_model=LLMSettingsOut)
async def get_llm_settings(user: User = Depends(get_current_user)):
    """Return the current account's masked API status."""
    from app.services.user_llm import user_llm_status

    return user_llm_status(user)


@router.get("/llm/presets", response_model=list[LLMPresetOut])
async def get_llm_presets():
    return LLM_PRESETS


@router.put("/llm", response_model=LLMSettingsOut)
async def update_llm_settings(
    payload: LLMSettingsUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Save the account's own API key; it must pass /auth/llm/test before use."""
    from app.services.user_llm import set_user_llm, user_llm_status

    set_user_llm(
        user,
        provider=payload.provider,
        api_key=payload.api_key,
        base_url=payload.base_url,
        model=payload.model,
    )
    await db.commit()
    return user_llm_status(user)


@router.delete("/llm")
async def delete_llm_settings(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.services.user_llm import clear_user_llm

    clear_user_llm(user)
    await db.commit()
    return {"detail": "已清除你的 API 配置", "configured": False}


@router.post("/llm/test")
async def test_llm_connection(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Send a tiny real request with the account's key; success marks it verified."""
    from app.services.user_llm import (
        mark_user_llm_unverified,
        mark_user_llm_verified,
        verify_user_llm,
    )

    result = await verify_user_llm(user)
    if result.status != "ok":
        # A rejected key must not unlock AI features.
        mark_user_llm_unverified(user)
        await db.commit()
        return {
            "ok": False,
            "error_kind": result.error_kind or "error",
            "detail": result.error_message or "连接失败，请检查 API Key、Base URL 和模型名称",
            "error": (result.error or "")[:300],
            "model": user.llm_model,
            "configured": True,
            "verified": False,
        }
    mark_user_llm_verified(user)
    await db.commit()
    return {
        "ok": True,
        "detail": "连接成功，API Key 验证通过",
        "model": user.llm_model,
        "configured": True,
        "verified": True,
    }
