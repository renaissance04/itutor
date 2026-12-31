from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.models.course import Chapter, Course, EvaluationRubric, KnowledgePoint, Question
from app.models.user import User
from app.repositories.courses import CourseRepository
from app.repositories.learning import MasteryRepository, SessionRepository


def slugify(title: str) -> str:
    import re

    base = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "-", title.lower()).strip("-") or "course"
    return f"{base}-{int(datetime.now(timezone.utc).timestamp())}"


class CourseService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.courses = CourseRepository(db)
        self.mastery = MasteryRepository(db)
        self.sessions = SessionRepository(db)

    # ---- personal learner read ----
    async def list_courses(self, user: User) -> list[dict]:
        # Personal learning platform: every published course is visible, plus the
        # courses the learner created themselves (even if still draft).
        courses = await self.courses.list()
        out: list[dict] = []
        for c in courses:
            if not c.published and c.owner_teacher_id != user.id:
                continue
            student_sessions = await self.sessions.list(user.id, limit=200)
            kp_ids = [kp.id for ch in c.chapters for kp in ch.knowledge_points]
            mastery_map = {m.knowledge_point_id: m for m in await self.mastery.list_for_user(user.id)}
            relevant = [m for k in kp_ids if (m := mastery_map.get(k))]
            progress = (
                sum(min(1.0, m.mastery_score / 80.0) for m in relevant) / len(kp_ids)
                if kp_ids
                else 0.0
            )
            last = next((s.started_at for s in student_sessions if s.course_id == c.id), None)
            out.append(
                {
                    "id": c.id,
                    "title": c.title,
                    "slug": c.slug,
                    "description": c.description,
                    "cover_color": c.cover_color,
                    "cover_emoji": c.cover_emoji,
                    "level": c.level,
                    "total_minutes": c.total_minutes,
                    "class_name": c.class_name,
                    "published": c.published,
                    "owner_teacher_id": c.owner_teacher_id,
                    "created_at": c.created_at,
                    "chapters": c.chapters,
                    "progress": round(progress * 100, 1),
                    "last_studied_at": last,
                    "knowledge_point_count": len(kp_ids),
                    "objective": None,
                }
            )
        return out

    async def get_course_detail(self, course_id: str, user: User) -> dict:
        c = await self.courses.get(course_id)
        if c is None:
            raise NotFoundError("课程不存在")
        if not c.published and c.owner_teacher_id != user.id and user.role != "admin":
            raise ForbiddenError("课程未发布")
        kp_ids = [kp.id for ch in c.chapters for kp in ch.knowledge_points]
        mastery_map = {m.knowledge_point_id: m for m in await self.mastery.list_for_user(user.id)}
        relevant = [m for k in kp_ids if (m := mastery_map.get(k))]
        progress = (
            sum(min(1.0, m.mastery_score / 80.0) for m in relevant) / len(kp_ids) if kp_ids else 0.0
        )
        student_sessions = await self.sessions.list(user.id, limit=200)
        last = next((s.started_at for s in student_sessions if s.course_id == c.id), None)
        return {
            "id": c.id,
            "title": c.title,
            "slug": c.slug,
            "description": c.description,
            "cover_color": c.cover_color,
            "cover_emoji": c.cover_emoji,
            "level": c.level,
            "total_minutes": c.total_minutes,
            "class_name": c.class_name,
            "published": c.published,
            "owner_teacher_id": c.owner_teacher_id,
            "created_at": c.created_at,
            "objective": c.objective,
            "chapters": c.chapters,
            "progress": round(progress * 100, 1),
            "last_studied_at": last,
            "knowledge_point_count": len(kp_ids),
        }

    # ---- personal content management (each learner manages their own content;
    #      shared seed courses are read-only) ----
    @staticmethod
    def _owns(course: Course | None, user: User) -> bool:
        if user.role == "admin":
            return True
        # Shared/seed content (owner None) must not be modified by ordinary learners.
        return course is not None and course.owner_teacher_id == user.id

    async def create_course(self, user: User, payload: dict) -> Course:
        title = payload["title"].strip()
        course = await self.courses.create(
            title=title,
            slug=slugify(title),
            description=payload.get("description"),
            cover_color=payload.get("cover_color", "#5267E8"),
            cover_emoji=payload.get("cover_emoji", "📘"),
            level=payload.get("level", "beginner"),
            class_name=payload.get("class_name"),
            objective=payload.get("objective"),
            published=payload.get("published", True),
            owner_teacher_id=user.id,
        )
        return course

    async def update_course(self, course_id: str, user: User, payload: dict) -> Course:
        course = await self.courses.get_plain(course_id)
        if course is None:
            raise NotFoundError("课程不存在")
        if not self._owns(course, user):
            raise ForbiddenError("只能编辑自己创建的课程")
        for k, v in payload.items():
            if v is not None and hasattr(course, k):
                setattr(course, k, v)
        await self.db.flush()
        return course

    async def delete_course(self, course_id: str, user: User) -> None:
        course = await self.courses.get_plain(course_id)
        if course is None:
            raise NotFoundError("课程不存在")
        if not self._owns(course, user):
            raise ForbiddenError("只能删除自己创建的课程")
        course.is_deleted = True
        course.deleted_at = datetime.now(timezone.utc)
        # Personal knowledge base documents have no course link and are never
        # deleted with a course. Course/knowledge-point documents keep their
        # rows (and vectors) untouched: the course is gone from retrieval by
        # visibility rules, but user material is never silently destroyed.
        await self.db.flush()

    async def add_chapter(self, course_id: str, user: User, payload: dict) -> Chapter:
        course = await self.courses.get_plain(course_id)
        if course is None:
            raise NotFoundError("课程不存在")
        if not self._owns(course, user):
            raise ForbiddenError("只能编辑自己创建的课程")
        chapter = await self.courses.add_chapter(
            course_id=course_id,
            title=payload["title"],
            description=payload.get("description"),
            order_index=payload.get("order_index", 0),
        )
        return chapter

    async def update_chapter(self, chapter_id: str, user: User, payload: dict) -> Chapter:
        chapter = await self.courses.get_chapter(chapter_id)
        if chapter is None:
            raise NotFoundError("章节不存在")
        course = await self.courses.get_plain(chapter.course_id)
        if not self._owns(course, user):
            raise ForbiddenError("只能编辑自己创建的课程")
        for k, v in payload.items():
            if v is not None and hasattr(chapter, k):
                setattr(chapter, k, v)
        await self.db.flush()
        return chapter

    async def delete_chapter(self, chapter_id: str, user: User) -> None:
        chapter = await self.courses.get_chapter(chapter_id)
        if chapter is None:
            raise NotFoundError("章节不存在")
        course = await self.courses.get_plain(chapter.course_id)
        if not self._owns(course, user):
            raise ForbiddenError("只能编辑自己创建的课程")
        chapter.is_deleted = True
        chapter.deleted_at = datetime.now(timezone.utc)
        await self.db.flush()

    async def add_knowledge_point(self, user: User, payload: dict) -> KnowledgePoint:
        chapter = await self.courses.get_chapter(payload["chapter_id"])
        if chapter is None:
            raise NotFoundError("章节不存在")
        course = await self.courses.get_plain(chapter.course_id)
        if course is None:
            raise NotFoundError("课程不存在")
        if not self._owns(course, user):
            raise ForbiddenError("只能编辑自己创建的课程")
        kp = await self.courses.add_knowledge_point(
            chapter_id=chapter.id,
            course_id=chapter.course_id,
            title=payload["title"],
            summary=payload.get("summary"),
            content=payload.get("content"),
            learning_objective=payload.get("learning_objective"),
            difficulty=payload.get("difficulty", 2),
            estimated_minutes=payload.get("estimated_minutes", 15),
            order_index=payload.get("order_index", 0),
            key_concepts=payload.get("key_concepts"),
        )
        return kp

    async def update_knowledge_point(self, kp_id: str, user: User, payload: dict) -> KnowledgePoint:
        kp = await self.courses.get_knowledge_point(kp_id)
        if kp is None:
            raise NotFoundError("知识点不存在")
        course = await self.courses.get_plain(kp.course_id)
        if not self._owns(course, user):
            raise ForbiddenError("只能编辑自己创建的课程")
        for k, v in payload.items():
            if v is not None and hasattr(kp, k):
                setattr(kp, k, v)
        await self.db.flush()
        return kp

    async def delete_knowledge_point(self, kp_id: str, user: User) -> None:
        kp = await self.courses.get_knowledge_point(kp_id)
        if kp is None:
            raise NotFoundError("知识点不存在")
        course = await self.courses.get_plain(kp.course_id)
        if not self._owns(course, user):
            raise ForbiddenError("只能编辑自己创建的课程")
        kp.is_deleted = True
        kp.deleted_at = datetime.now(timezone.utc)
        await self.db.flush()

    async def add_question(self, user: User, kp_id: str, payload: dict) -> Question:
        kp = await self.courses.get_knowledge_point(kp_id)
        if kp is None:
            raise NotFoundError("知识点不存在")
        course = await self.courses.get_plain(kp.course_id)
        if not self._owns(course, user):
            raise ForbiddenError("只能编辑自己创建的课程")
        return await self.courses.add_question(
            knowledge_point_id=kp_id,
            prompt=payload["prompt"],
            question_type=payload.get("question_type", "concept"),
            difficulty=payload.get("difficulty", 2),
            reference_answer=payload.get("reference_answer"),
            rubric=payload.get("rubric"),
            hint_l1=payload.get("hint_l1"),
            hint_l2=payload.get("hint_l2"),
            hint_l3=payload.get("hint_l3"),
            common_misconception=payload.get("common_misconception"),
        )

    async def delete_question(self, question_id: str, user: User) -> None:
        q = await self.courses.get_question(question_id)
        if q is None:
            raise NotFoundError("题目不存在")
        kp = await self.courses.get_knowledge_point(q.knowledge_point_id)
        course = await self.courses.get_plain(kp.course_id) if kp else None
        if not self._owns(course, user):
            raise ForbiddenError("只能编辑自己创建的课程")
        q.is_deleted = True
        q.deleted_at = datetime.now(timezone.utc)
        await self.db.flush()

    async def set_rubric(self, user: User, kp_id: str, payload: dict) -> EvaluationRubric:
        kp = await self.courses.get_knowledge_point(kp_id)
        if kp is None:
            raise NotFoundError("知识点不存在")
        course = await self.courses.get_plain(kp.course_id)
        if not self._owns(course, user):
            raise ForbiddenError("只能编辑自己创建的课程")
        rubric = await self.courses.get_rubric(kp_id)
        if rubric is None:
            rubric = EvaluationRubric(knowledge_point_id=kp_id)
            self.db.add(rubric)
        rubric.standard_answer = payload.get("standard_answer")
        rubric.common_misconceptions = payload.get("common_misconceptions")
        rubric.dimension_descriptors = payload.get("dimension_descriptors")
        await self.db.flush()
        return rubric
