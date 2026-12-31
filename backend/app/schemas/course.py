from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class QuestionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    prompt: str
    question_type: str
    difficulty: int
    knowledge_point_id: str
    hint_l1: str | None = None
    hint_l2: str | None = None
    hint_l3: str | None = None
    common_misconception: str | None = None


class QuestionCreate(BaseModel):
    prompt: str = Field(min_length=3)
    question_type: str = "concept"
    difficulty: int = Field(default=2, ge=1, le=5)
    reference_answer: str | None = None
    rubric: str | None = None
    hint_l1: str | None = None
    hint_l2: str | None = None
    hint_l3: str | None = None
    common_misconception: str | None = None


class KnowledgePointOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    chapter_id: str
    title: str
    summary: str | None = None
    content: str | None = None
    learning_objective: str | None = None
    difficulty: int
    estimated_minutes: int
    order_index: int
    key_concepts: str | None = None
    questions: list[QuestionOut] = []


class KnowledgePointCreate(BaseModel):
    chapter_id: str
    title: str = Field(min_length=2, max_length=200)
    summary: str | None = None
    content: str | None = None
    learning_objective: str | None = None
    difficulty: int = Field(default=2, ge=1, le=5)
    estimated_minutes: int = 15
    order_index: int = 0
    key_concepts: str | None = None


class KnowledgePointUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    summary: str | None = None
    content: str | None = None
    learning_objective: str | None = None
    difficulty: int | None = Field(default=None, ge=1, le=5)
    estimated_minutes: int | None = Field(default=None, ge=1, le=300)
    order_index: int | None = None
    key_concepts: str | None = None


class ChapterUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    description: str | None = None
    order_index: int | None = None


class QuestionUpdate(BaseModel):
    prompt: str | None = None
    question_type: str | None = None
    difficulty: int | None = Field(default=None, ge=1, le=5)
    reference_answer: str | None = None
    rubric: str | None = None
    hint_l1: str | None = None
    hint_l2: str | None = None
    hint_l3: str | None = None
    common_misconception: str | None = None


class ChapterOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    course_id: str
    title: str
    description: str | None = None
    order_index: int
    knowledge_points: list[KnowledgePointOut] = []


class ChapterCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    description: str | None = None
    order_index: int = 0


class CourseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    slug: str
    description: str | None = None
    cover_color: str
    cover_emoji: str
    level: str
    total_minutes: int
    class_name: str | None = None
    published: bool
    owner_teacher_id: str | None = None
    created_at: datetime | None = None


class CourseDetailOut(CourseOut):
    chapters: list[ChapterOut] = []
    progress: float = 0.0
    last_studied_at: datetime | None = None
    knowledge_point_count: int = 0
    objective: str | None = None


class CourseCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    description: str | None = None
    cover_color: str = "#5267E8"
    cover_emoji: str = "📘"
    level: str = "beginner"
    class_name: str | None = None
    objective: str | None = None
    published: bool = True


class CourseUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    cover_color: str | None = None
    cover_emoji: str | None = None
    level: str | None = None
    class_name: str | None = None
    objective: str | None = None
    published: bool | None = None
