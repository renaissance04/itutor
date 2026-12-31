from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SessionCreateRequest(BaseModel):
    course_id: str
    knowledge_point_id: str | None = None
    task_id: str | None = None
    goal: str | None = None


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    course_id: str
    knowledge_point_id: str | None
    task_id: str | None
    status: str
    goal: str | None
    started_at: datetime
    ended_at: datetime | None
    duration_seconds: int
    current_difficulty: int
    questions_asked: int
    questions_answered: int
    correct_count: int
    hint_count: int
    consecutive_errors: int
    hint_level_used: int
    progress_score: float
    current_question_id: str | None


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    session_id: str
    role: str
    content: str
    message_type: str
    question_id: str | None = None
    hint_level: int = 0
    difficulty: int = 2
    meta: dict | None = None
    created_at: datetime


class SessionDetailOut(SessionOut):
    messages: list[MessageOut] = []
    course_title: str | None = None
    knowledge_point_title: str | None = None
    knowledge_point_objective: str | None = None


class AnswerRequest(BaseModel):
    content: str = Field(min_length=1, max_length=8000)
    message_id: str | None = None


class RegenerateRequest(BaseModel):
    pass


class HintRequest(BaseModel):
    level: int | None = Field(default=None, ge=1, le=4)


class TeachingDecisionOut(BaseModel):
    next_action: str
    reason: str
    hint_level: int = 0
    next_question_type: str = "concept"
    target_knowledge_point: str = ""
    difficulty: int = 2
    confidence: float = 0.0


class EvaluationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    verdict: str
    is_correct: bool
    error_type: str | None
    is_independent: bool
    hint_count: int
    explanation_quality: int
    dimensions_json: dict | None
    misconception: str | None
    rationale: str
    evaluator: str
    question_prompt: str
    student_answer: str
    created_at: datetime


class TickResponse(BaseModel):
    """Result of one tutor turn after a student message."""

    evaluation: EvaluationOut | None = None
    decision: TeachingDecisionOut
    reply: MessageOut | None = None
    question: MessageOut | None = None
    session: SessionOut
    mastery: "MasteryOut | None" = None
    report: "ReportOut | None" = None


class MasteryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    knowledge_point_id: str
    mastery_score: float
    mastery_level: str
    concept: float
    principle: float
    code: float
    application: float
    transfer: float
    attempt_count: int
    correct_count: int
    hint_dependency: float
    trend: str
    last_evaluated_at: datetime | None = None
    knowledge_point_title: str | None = None


class MasteryHistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    mastery_score: float
    mastery_level: str
    dimensions_json: dict | None
    created_at: datetime


class TaskCreate(BaseModel):
    course_id: str
    knowledge_point_id: str | None = None
    title: str = Field(min_length=2, max_length=200)
    description: str | None = None
    goal: str | None = None
    target_mastery: float = Field(default=0.7, ge=0, le=1)
    due_at: datetime | None = None
    estimated_minutes: int = 20
    user_id: str | None = None  # teacher assigns to a student; student creates own if omitted
    source: str = "teacher"


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    course_id: str
    knowledge_point_id: str | None
    title: str
    description: str | None
    status: str
    goal: str | None
    target_mastery: float
    due_at: datetime | None
    completed_at: datetime | None
    estimated_minutes: int
    source: str


class ReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    session_id: str | None
    course_id: str | None
    title: str
    report_type: str
    duration_seconds: int
    questions_asked: int
    questions_answered: int
    correct_count: int
    hint_used: int
    summary: str | None
    facts_json: dict | None
    rule_inference_json: dict | None
    ai_analysis_json: dict | None
    ai_suggestions_json: dict | None
    generated_at: datetime | None


class SuggestionOut(BaseModel):
    title: str
    detail: str
    kind: Literal["review", "misconception", "transfer", "continue"] = "continue"
    knowledge_point_id: str | None = None


class DashboardOut(BaseModel):
    total_learning_seconds: int
    completed_tasks: int
    current_streak_days: int
    mastered_points: int
    total_points: int
    mastery_distribution: dict[str, int]
    weekly_trend: list[dict]
    recent_sessions: list[dict]
    continue_learning: list[dict]
    suggestions: list[SuggestionOut]
    recent_reports: list[dict]
    user: dict


class TeachingFeedback(BaseModel):
    message_id: str
    useful: bool
    comment: str | None = None
