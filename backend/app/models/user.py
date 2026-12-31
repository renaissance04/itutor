from __future__ import annotations

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import BaseModel


class Role(BaseModel):
    __tablename__ = "roles"

    name: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)  # student/teacher/admin
    description: Mapped[str | None] = mapped_column(String(255), nullable=True)


class User(BaseModel):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    email: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False)
    avatar_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    role: Mapped[str] = mapped_column(String(32), default="student", nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_login_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Learning stats (denormalized accumulators, source of truth is sessions)
    total_learning_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    current_streak_days: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_study_date: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    teacher_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True, index=True)
    class_name: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)

    # Per-account LLM API configuration (mandatory before using AI services)
    llm_provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    llm_api_key_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    llm_base_url: Mapped[str | None] = mapped_column(String(256), nullable=True)
    llm_model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    llm_configured_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    llm_verified_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    preferences = relationship("UserLearningPreference", back_populates="user", uselist=False)


class UserLearningPreference(BaseModel):
    __tablename__ = "user_learning_preferences"

    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id"), unique=True, nullable=False, index=True
    )
    preferred_difficulty: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    preferred_style: Mapped[str] = mapped_column(String(32), default="socratic", nullable=False)
    daily_goal_minutes: Mapped[int] = mapped_column(Integer, default=30, nullable=False)
    hint_allowance: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    show_explanations: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    extra: Mapped[str | None] = mapped_column(String(1024), nullable=True)

    user = relationship("User", back_populates="preferences")
