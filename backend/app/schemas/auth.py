from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    email: str = Field(min_length=5, max_length=128)
    password: str = Field(min_length=6, max_length=128)
    display_name: str = Field(min_length=1, max_length=64)
    # Personal learner platform: the only account type is the learner (student).
    role: str = Field(default="student", pattern="^student$")

    @field_validator("email")
    @classmethod
    def _validate_email(cls, v: str) -> str:
        v = v.strip().lower()
        if "@" not in v or "." not in v.split("@")[-1] or " " in v:
            raise ValueError("邮箱格式不正确")
        return v


class LoginRequest(BaseModel):
    identifier: str = Field(min_length=3)  # username or email
    password: str = Field(min_length=1)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: "UserOut"


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    username: str
    email: str
    display_name: str
    avatar_url: str | None = None
    role: str
    is_active: bool
    current_streak_days: int = 0
    total_learning_seconds: int = 0
    class_name: str | None = None
    created_at: datetime | None = None


class UserUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=64)
    avatar_url: str | None = Field(default=None, max_length=512)
    class_name: str | None = Field(default=None, max_length=64)


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=6, max_length=128)


class ForgotPasswordRequest(BaseModel):
    identifier: str


class PreferencesOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    preferred_difficulty: int
    preferred_style: str
    daily_goal_minutes: int
    hint_allowance: int
    show_explanations: bool


class PreferencesUpdate(BaseModel):
    preferred_difficulty: int | None = Field(default=None, ge=1, le=5)
    preferred_style: str | None = None
    daily_goal_minutes: int | None = Field(default=None, ge=5, le=300)
    hint_allowance: int | None = Field(default=None, ge=0, le=4)
    show_explanations: bool | None = None


class LLMSettingsOut(BaseModel):
    """Per-account LLM API status (never contains the raw API key)."""

    configured: bool = False
    verified: bool = False
    provider: str | None = None
    base_url: str | None = None
    model: str | None = None
    api_key_masked: str | None = None
    configured_at: str | None = None
    verified_at: str | None = None


class LLMSettingsUpdate(BaseModel):
    provider: str | None = Field(default=None, max_length=32)
    api_key: str | None = Field(default=None, max_length=256)
    base_url: str | None = Field(default=None, max_length=256)
    model: str | None = Field(default=None, max_length=128)


class LLMPresetOut(BaseModel):
    id: str
    label: str
    base_url: str
    model: str
    docs_url: str = ""


TokenResponse.model_rebuild()
