from __future__ import annotations

from fastapi import APIRouter

from app.core.config import settings

router = APIRouter(tags=["system"])


@router.get("/health")
async def health():
    return {"status": "ok", "app": settings.app_name, "env": settings.app_env}


@router.get("/meta")
async def meta():
    # AI teaching requires each user's own API key, configured on the user account.
    return {
        "app": settings.app_name,
        "llm_requires_user_key": True,
    }
