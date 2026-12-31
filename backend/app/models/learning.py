from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import BaseModel


class LearningTask(BaseModel):
    __tablename__ = "learning_tasks"

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    course_id: Mapped[str] = mapped_column(String(36), ForeignKey("courses.id"), nullable=False, index=True)
    knowledge_point_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("knowledge_points.id"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False, index=True)
    # pending / in_progress / completed / cancelled
    goal: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_mastery: Mapped[float] = mapped_column(Float, default=0.7, nullable=False)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    estimated_minutes: Mapped[int] = mapped_column(Integer, default=20, nullable=False)
    source: Mapped[str] = mapped_column(String(32), default="teacher", nullable=False)  # teacher/ai/self


class LearningSession(BaseModel):
    __tablename__ = "learning_sessions"

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    course_id: Mapped[str] = mapped_column(String(36), ForeignKey("courses.id"), nullable=False, index=True)
    knowledge_point_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("knowledge_points.id"), nullable=True, index=True
    )
    task_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("learning_tasks.id"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False, index=True)
    # active / completed / abandoned
    goal: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # rolling session state
    current_difficulty: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    consecutive_errors: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    hint_level_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    questions_asked: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    questions_answered: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    correct_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    hint_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    progress_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    current_question_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    state_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class Message(BaseModel):
    __tablename__ = "messages"

    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learning_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # user / assistant / system
    content: Mapped[str] = mapped_column(Text, nullable=False)
    message_type: Mapped[str] = mapped_column(String(32), default="chat", nullable=False)
    # chat / question / feedback / feedback_question / hint / explanation / summary
    question_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    hint_level: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    difficulty: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    meta: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class AnswerEvaluation(BaseModel):
    """Per-answer evaluation tied to the concrete question + answer."""

    __tablename__ = "answer_evaluations"

    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learning_sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    knowledge_point_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("knowledge_points.id"), nullable=True, index=True
    )
    question_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    question_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    student_answer: Mapped[str] = mapped_column(Text, nullable=False)
    question_type: Mapped[str] = mapped_column(String(32), default="concept", nullable=False)
    difficulty: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    hint_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_independent: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_correct: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    verdict: Mapped[str] = mapped_column(String(32), default="incorrect", nullable=False)
    # correct / partial / incorrect / off_topic
    error_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # concept / principle / logic / code / application / comprehension
    explanation_quality: Mapped[int] = mapped_column(Integer, default=0, nullable=False)  # 0..3
    dimensions_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    misconception: Mapped[str | None] = mapped_column(Text, nullable=True)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    evaluator: Mapped[str] = mapped_column(String(32), default="rule", nullable=False)  # rule / llm
    message_id: Mapped[str | None] = mapped_column(String(36), nullable=True)


class LearningEvidence(BaseModel):
    """Extracted evidence that a knowledge point was (partially) demonstrated."""

    __tablename__ = "learning_evidence"

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    knowledge_point_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("knowledge_points.id"), nullable=False, index=True
    )
    session_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    evaluation_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    evidence_type: Mapped[str] = mapped_column(String(32), default="answer", nullable=False)
    # answer / hint_use / transfer / error
    weight: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    polarity: Mapped[str] = mapped_column(String(16), default="positive", nullable=False)
    # positive / negative / neutral
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)


class KnowledgeMastery(BaseModel):
    __tablename__ = "knowledge_mastery"

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    knowledge_point_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("knowledge_points.id"), nullable=False, index=True
    )
    # overall mastery 0..100 (explainable composite, see evaluators/mastery.py)
    mastery_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    mastery_level: Mapped[str] = mapped_column(String(32), default="not_started", nullable=False)
    # not_started / needs_review / basic / mastered
    concept: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)  # 0..4
    principle: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    code: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    application: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    transfer: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    correct_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    hint_dependency: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    last_evaluated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    trend: Mapped[str] = mapped_column(String(16), default="flat", nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class MasteryHistory(BaseModel):
    """Append-only snapshot of mastery so trends can be traced over time."""

    __tablename__ = "mastery_history"

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    knowledge_point_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    session_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    mastery_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    mastery_level: Mapped[str] = mapped_column(String(32), default="not_started", nullable=False)
    dimensions_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class LearningReport(BaseModel):
    __tablename__ = "learning_reports"

    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    session_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    course_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    report_type: Mapped[str] = mapped_column(String(32), default="session", nullable=False)
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    questions_asked: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    questions_answered: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    correct_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    hint_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    facts_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    rule_inference_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    ai_analysis_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    ai_suggestions_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ModelUsageLog(BaseModel):
    __tablename__ = "model_usage_logs"

    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    session_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    provider: Mapped[str] = mapped_column(String(32), default="openai-compatible", nullable=False)
    model: Mapped[str] = mapped_column(String(64), nullable=False)
    purpose: Mapped[str] = mapped_column(String(32), default="tutor", nullable=False)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="ok", nullable=False)  # ok / error / timeout
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
