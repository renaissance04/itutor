from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.course import Chapter, Course, EvaluationRubric, KnowledgePoint, Question


class CourseRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    def _base(self):
        return (
            select(Course)
            .options(
                selectinload(Course.chapters)
                .selectinload(Chapter.knowledge_points)
                .selectinload(KnowledgePoint.questions)
            )
            .where(Course.is_deleted.is_(False))
        )

    async def list(self, *, class_name: str | None = None, owner_teacher_id: str | None = None) -> list[Course]:
        stmt = self._base()
        if class_name:
            stmt = stmt.where((Course.class_name == class_name) | (Course.class_name.is_(None)))
        if owner_teacher_id:
            stmt = stmt.where(Course.owner_teacher_id == owner_teacher_id)
        stmt = stmt.order_by(Course.created_at.asc())
        res = await self.db.execute(stmt)
        return list(res.scalars().unique().all())

    async def get(self, course_id: str) -> Course | None:
        res = await self.db.execute(self._base().where(Course.id == course_id))
        return res.scalars().unique().one_or_none()

    async def get_plain(self, course_id: str) -> Course | None:
        res = await self.db.execute(
            select(Course).where(Course.id == course_id, Course.is_deleted.is_(False))
        )
        return res.scalar_one_or_none()

    async def create(self, **kwargs) -> Course:
        course = Course(**kwargs)
        self.db.add(course)
        await self.db.flush()
        return course

    async def add_chapter(self, **kwargs) -> Chapter:
        chapter = Chapter(**kwargs)
        self.db.add(chapter)
        await self.db.flush()
        return chapter

    async def get_chapter(self, chapter_id: str) -> Chapter | None:
        res = await self.db.execute(
            select(Chapter).where(Chapter.id == chapter_id, Chapter.is_deleted.is_(False))
        )
        return res.scalar_one_or_none()

    async def add_knowledge_point(self, **kwargs) -> KnowledgePoint:
        kp = KnowledgePoint(**kwargs)
        self.db.add(kp)
        await self.db.flush()
        return kp

    async def get_knowledge_point(self, kp_id: str) -> KnowledgePoint | None:
        res = await self.db.execute(
            select(KnowledgePoint)
            .options(selectinload(KnowledgePoint.questions))
            .where(KnowledgePoint.id == kp_id, KnowledgePoint.is_deleted.is_(False))
        )
        return res.scalars().unique().one_or_none()

    async def get_questions(self, kp_id: str) -> list[Question]:
        res = await self.db.execute(
            select(Question).where(Question.knowledge_point_id == kp_id, Question.is_deleted.is_(False))
        )
        return list(res.scalars().all())

    async def get_question(self, question_id: str) -> Question | None:
        res = await self.db.execute(
            select(Question).where(Question.id == question_id, Question.is_deleted.is_(False))
        )
        return res.scalar_one_or_none()

    async def add_question(self, **kwargs) -> Question:
        q = Question(**kwargs)
        self.db.add(q)
        await self.db.flush()
        return q

    async def get_rubric(self, kp_id: str) -> EvaluationRubric | None:
        res = await self.db.execute(
            select(EvaluationRubric).where(
                EvaluationRubric.knowledge_point_id == kp_id,
                EvaluationRubric.is_deleted.is_(False),
            )
        )
        return res.scalar_one_or_none()
