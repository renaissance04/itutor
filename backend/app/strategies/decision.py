from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


NextAction = Literal[
    "ASK_FOLLOWUP",
    "GIVE_HINT",
    "EXPLAIN_CONCEPT",
    "LOWER_DIFFICULTY",
    "RAISE_DIFFICULTY",
    "KNOWLEDGE_TRANSFER",
    "RETEST",
    "FINISH_SESSION",
]


class TeachingDecision(BaseModel):
    next_action: NextAction
    reason: str
    hint_level: int = Field(default=0, ge=0, le=4)
    next_question_type: str = "concept"
    target_knowledge_point: str = ""
    difficulty: int = Field(default=2, ge=1, le=5)
    confidence: float = Field(default=0.0, ge=0, le=1)

    @field_validator("next_question_type")
    @classmethod
    def _normalize_type(cls, v: str) -> str:
        allowed = {"concept", "principle", "code", "application", "transfer", "followup"}
        return v if v in allowed else "concept"


class TutorState(dict):
    """The state carried between LangGraph nodes (plain dict for serializability)."""


def fallback_decision(reason: str = "模型输出无效，使用规则决策") -> TeachingDecision:
    return TeachingDecision(
        next_action="ASK_FOLLOWUP",
        reason=reason,
        hint_level=1,
        next_question_type="concept",
        target_knowledge_point="",
        difficulty=2,
        confidence=0.2,
    )
