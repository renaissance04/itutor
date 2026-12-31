from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, NotFoundError, ValidationError
from app.models.course import KnowledgePoint
from app.models.learning import LearningSession, Message
from app.models.user import User
from app.repositories.courses import CourseRepository
from app.repositories.learning import (
    EvaluationRepository,
    MasteryRepository,
    MessageRepository,
    ReportRepository,
    SessionRepository,
)


class SessionService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.sessions = SessionRepository(db)
        self.messages = MessageRepository(db)
        self.evaluations = EvaluationRepository(db)
        self.mastery = MasteryRepository(db)
        self.reports = ReportRepository(db)
        self.courses = CourseRepository(db)

    async def start_session(self, user: User, payload: dict) -> LearningSession:
        course = await self.courses.get(payload["course_id"])
        if course is None:
            raise NotFoundError("课程不存在")
        if user.role == "student" and not course.published:
            raise ForbiddenError("课程未发布")

        kp: KnowledgePoint | None = None
        kp_id = payload.get("knowledge_point_id")
        if kp_id:
            for ch in course.chapters:
                for k in ch.knowledge_points:
                    if k.id == kp_id:
                        kp = k
                        break
            if kp is None:
                raise NotFoundError("知识点不存在")
        else:
            # default: first knowledge point not yet mastered
            mastery_map = {m.knowledge_point_id: m for m in await self.mastery.list_for_user(user.id)}
            for ch in course.chapters:
                for k in ch.knowledge_points:
                    m = mastery_map.get(k.id)
                    if m is None or (m.mastery_score or 0) < 80:
                        kp = k
                        break
                if kp:
                    break
            if kp is None:
                for ch in course.chapters:
                    if ch.knowledge_points:
                        kp = ch.knowledge_points[0]
                        break
        if kp is None:
            raise ValidationError("该课程还没有知识点")

        # reuse an active session for the same knowledge point if present
        existing = await self.sessions.list(user.id, status="active")
        for s in existing:
            if s.knowledge_point_id == kp.id:
                s.state_json = s.state_json or {}
                return s

        s = await self.sessions.create(
            user_id=user.id,
            course_id=course.id,
            knowledge_point_id=kp.id,
            task_id=payload.get("task_id"),
            status="active",
            goal=payload.get("goal") or kp.learning_objective or f"理解：{kp.title}",
            started_at=datetime.now(timezone.utc),
            current_difficulty=kp.difficulty or 2,
            state_json={},
        )
        return s

    async def get_owned(self, session_id: str, user: User) -> LearningSession:
        s = await self.sessions.get(session_id)
        if s is None:
            raise NotFoundError("学习会话不存在")
        if s.user_id != user.id and user.role != "admin":
            raise ForbiddenError("无权访问该学习会话")
        return s

    async def detail(self, session_id: str, user: User) -> dict:
        s = await self.get_owned(session_id, user)
        msgs = await self.messages.list_for_session(session_id)
        course = await self.courses.get_plain(s.course_id)
        kp = None
        if s.knowledge_point_id:
            kp = await self.courses.get_knowledge_point(s.knowledge_point_id)
        return {
            "session": s,
            "messages": msgs,
            "course_title": course.title if course else None,
            "knowledge_point_title": kp.title if kp else None,
            "knowledge_point_objective": kp.learning_objective if kp else None,
        }

    async def ensure_welcome_message(self, s: LearningSession) -> Message:
        msgs = await self.messages.list_for_session(s.id)
        for m in msgs:
            if m.message_type == "welcome":
                return m
        kp = await self.courses.get_knowledge_point(s.knowledge_point_id) if s.knowledge_point_id else None
        title = kp.title if kp else "本知识点"
        objective = (kp.learning_objective if kp else None) or s.goal or ""
        content = (
            f"欢迎学习 **{title}**。\n\n"
            f"本次学习目标：{objective}\n\n"
            "我们通过对话来学习：我会提出一些问题，请你尝试用自己的话解释。"
            "回答正确但没有说明理由时，我会继续追问原因；连续遇到困难时，我会逐步给出提示。"
        )
        return await self.messages.add(
            session_id=s.id,
            user_id=s.user_id,
            role="assistant",
            content=content,
            message_type="welcome",
            meta={"knowledge_point": title},
        )

    async def end_session(self, session_id: str, user: User) -> dict:
        s = await self.get_owned(session_id, user)
        if s.status == "active":
            from app.core.timeutil import now_utc, seconds_between

            s.ended_at = now_utc()
            s.duration_seconds = seconds_between(s.started_at, s.ended_at)
            s.status = "completed"
            await self.db.flush()
        return {"session": s, "report": await self.reports.get_by_session(s.id)}

    async def list_sessions(self, user: User, limit: int = 50) -> list[LearningSession]:
        return await self.sessions.list(user.id, limit=limit)
