from __future__ import annotations

from sqlalchemy import Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import BaseModel


class Course(BaseModel):
    __tablename__ = "courses"

    title: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(200), unique=True, index=True, nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    cover_color: Mapped[str] = mapped_column(String(32), default="#5267E8", nullable=False)
    cover_emoji: Mapped[str] = mapped_column(String(16), default="📘", nullable=False)
    level: Mapped[str] = mapped_column(String(32), default="beginner", nullable=False)
    total_minutes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    owner_teacher_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("users.id"), nullable=True, index=True
    )
    class_name: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    objective: Mapped[str | None] = mapped_column(Text, nullable=True)
    published: Mapped[bool] = mapped_column(default=True, nullable=False)

    chapters = relationship(
        "Chapter", back_populates="course", order_by="Chapter.order_index", lazy="selectin"
    )


class Chapter(BaseModel):
    __tablename__ = "chapters"
    __table_args__ = (UniqueConstraint("course_id", "order_index", name="uq_chapter_order"),)

    course_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    order_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    course = relationship("Course", back_populates="chapters")
    knowledge_points = relationship(
        "KnowledgePoint",
        back_populates="chapter",
        order_by="KnowledgePoint.order_index",
        lazy="selectin",
    )


class KnowledgePoint(BaseModel):
    __tablename__ = "knowledge_points"

    chapter_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("chapters.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    content: Mapped[str | None] = mapped_column(Text, nullable=True)  # markdown teaching material
    learning_objective: Mapped[str | None] = mapped_column(Text, nullable=True)
    difficulty: Mapped[int] = mapped_column(Integer, default=2, nullable=False)  # 1..5
    estimated_minutes: Mapped[int] = mapped_column(Integer, default=15, nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    course_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    key_concepts: Mapped[str | None] = mapped_column(Text, nullable=True)  # comma separated

    chapter = relationship("Chapter", back_populates="knowledge_points")
    questions = relationship("Question", back_populates="knowledge_point", lazy="selectin")
    rubric = relationship("EvaluationRubric", back_populates="knowledge_point", uselist=False)


class Question(BaseModel):
    """A curated item in the question bank for a knowledge point."""

    __tablename__ = "questions"

    knowledge_point_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("knowledge_points.id", ondelete="CASCADE"), nullable=False, index=True
    )
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    question_type: Mapped[str] = mapped_column(String(32), default="concept", nullable=False)
    difficulty: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    reference_answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    rubric: Mapped[str | None] = mapped_column(Text, nullable=True)
    hint_l1: Mapped[str | None] = mapped_column(Text, nullable=True)
    hint_l2: Mapped[str | None] = mapped_column(Text, nullable=True)
    hint_l3: Mapped[str | None] = mapped_column(Text, nullable=True)
    common_misconception: Mapped[str | None] = mapped_column(Text, nullable=True)

    knowledge_point = relationship("KnowledgePoint", back_populates="questions")


class EvaluationRubric(BaseModel):
    """Evaluation-only retrieval material (standard answer + rubric + common errors)."""

    __tablename__ = "evaluation_rubrics"

    knowledge_point_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("knowledge_points.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    standard_answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    dimension_descriptors: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON text
    common_misconceptions: Mapped[str | None] = mapped_column(Text, nullable=True)

    knowledge_point = relationship("KnowledgePoint", back_populates="rubric")
