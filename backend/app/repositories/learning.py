from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.learning import (
    AnswerEvaluation,
    KnowledgeMastery,
    LearningEvidence,
    LearningReport,
    LearningSession,
    LearningTask,
    MasteryHistory,
    Message,
    ModelUsageLog,
)


class SessionRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def create(self, **kwargs) -> LearningSession:
        s = LearningSession(**kwargs)
        self.db.add(s)
        await self.db.flush()
        return s

    async def get(self, session_id: str, user_id: str | None = None) -> LearningSession | None:
        stmt = select(LearningSession).where(
            LearningSession.id == session_id, LearningSession.is_deleted.is_(False)
        )
        if user_id:
            stmt = stmt.where(LearningSession.user_id == user_id)
        res = await self.db.execute(stmt)
        return res.scalar_one_or_none()

    async def list(self, user_id: str, *, status: str | None = None, limit: int = 50) -> list[LearningSession]:
        stmt = select(LearningSession).where(
            LearningSession.user_id == user_id,
            LearningSession.knowledge_point_id.isnot(None),
            LearningSession.is_deleted.is_(False),
        )
        if status:
            stmt = stmt.where(LearningSession.status == status)
        stmt = stmt.order_by(LearningSession.started_at.desc()).limit(limit)
        res = await self.db.execute(stmt)
        return list(res.scalars().all())

    async def list_for_teacher(self, student_ids: list[str], limit: int = 100) -> list[LearningSession]:
        if not student_ids:
            return []
        res = await self.db.execute(
            select(LearningSession)
            .where(
                LearningSession.user_id.in_(student_ids),
                LearningSession.is_deleted.is_(False),
            )
            .order_by(LearningSession.started_at.desc())
            .limit(limit)
        )
        return list(res.scalars().all())

    async def count_completed_tasks(self, user_id: str) -> int:
        res = await self.db.execute(
            select(func.count(LearningTask.id)).where(
                LearningTask.user_id == user_id,
                LearningTask.status == "completed",
                LearningTask.is_deleted.is_(False),
            )
        )
        return int(res.scalar() or 0)


class MessageRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def add(self, **kwargs) -> Message:
        m = Message(**kwargs)
        self.db.add(m)
        await self.db.flush()
        return m

    async def list_for_session(self, session_id: str, limit: int = 200) -> list[Message]:
        res = await self.db.execute(
            select(Message)
            .where(Message.session_id == session_id, Message.is_deleted.is_(False))
            .order_by(Message.created_at.asc(), Message.id.asc())
            .limit(limit)
        )
        return list(res.scalars().all())

    async def update(self, message: Message, **kwargs) -> Message:
        for k, v in kwargs.items():
            setattr(message, k, v)
        await self.db.flush()
        return message


class EvaluationRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def add(self, **kwargs) -> AnswerEvaluation:
        e = AnswerEvaluation(**kwargs)
        self.db.add(e)
        await self.db.flush()
        return e

    async def list_for_session(self, session_id: str) -> list[AnswerEvaluation]:
        res = await self.db.execute(
            select(AnswerEvaluation)
            .where(AnswerEvaluation.session_id == session_id)
            .order_by(AnswerEvaluation.created_at.asc())
        )
        return list(res.scalars().all())

    async def list_for_kp(self, user_id: str, kp_id: str, limit: int = 50) -> list[AnswerEvaluation]:
        res = await self.db.execute(
            select(AnswerEvaluation)
            .where(
                AnswerEvaluation.user_id == user_id,
                AnswerEvaluation.knowledge_point_id == kp_id,
            )
            .order_by(AnswerEvaluation.created_at.desc())
            .limit(limit)
        )
        return list(res.scalars().all())


class EvidenceRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def add(self, **kwargs) -> LearningEvidence:
        e = LearningEvidence(**kwargs)
        self.db.add(e)
        await self.db.flush()
        return e

    async def list_for_kp(self, user_id: str, kp_id: str) -> list[LearningEvidence]:
        res = await self.db.execute(
            select(LearningEvidence)
            .where(
                LearningEvidence.user_id == user_id,
                LearningEvidence.knowledge_point_id == kp_id,
            )
            .order_by(LearningEvidence.created_at.desc())
        )
        return list(res.scalars().all())


class MasteryRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get(self, user_id: str, kp_id: str) -> KnowledgeMastery | None:
        res = await self.db.execute(
            select(KnowledgeMastery).where(
                KnowledgeMastery.user_id == user_id,
                KnowledgeMastery.knowledge_point_id == kp_id,
            )
        )
        return res.scalar_one_or_none()

    async def list_for_user(self, user_id: str) -> list[KnowledgeMastery]:
        res = await self.db.execute(
            select(KnowledgeMastery).where(KnowledgeMastery.user_id == user_id)
        )
        return list(res.scalars().all())

    async def list_for_users(self, user_ids: list[str]) -> list[KnowledgeMastery]:
        if not user_ids:
            return []
        res = await self.db.execute(
            select(KnowledgeMastery).where(KnowledgeMastery.user_id.in_(user_ids))
        )
        return list(res.scalars().all())

    async def add_history(self, **kwargs) -> MasteryHistory:
        h = MasteryHistory(**kwargs)
        self.db.add(h)
        await self.db.flush()
        return h

    async def list_history(self, user_id: str, kp_id: str | None = None, limit: int = 100) -> list[MasteryHistory]:
        stmt = select(MasteryHistory).where(MasteryHistory.user_id == user_id)
        if kp_id:
            stmt = stmt.where(MasteryHistory.knowledge_point_id == kp_id)
        res = await self.db.execute(stmt.order_by(MasteryHistory.created_at.asc()).limit(limit))
        return list(res.scalars().all())


class TaskRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def add(self, **kwargs) -> LearningTask:
        t = LearningTask(**kwargs)
        self.db.add(t)
        await self.db.flush()
        return t

    async def get(self, task_id: str) -> LearningTask | None:
        res = await self.db.execute(
            select(LearningTask).where(LearningTask.id == task_id, LearningTask.is_deleted.is_(False))
        )
        return res.scalar_one_or_none()

    async def list(self, user_id: str, *, status: str | None = None) -> list[LearningTask]:
        stmt = select(LearningTask).where(
            LearningTask.user_id == user_id, LearningTask.is_deleted.is_(False)
        )
        if status:
            stmt = stmt.where(LearningTask.status == status)
        res = await self.db.execute(stmt.order_by(LearningTask.created_at.desc()))
        return list(res.scalars().all())


class ReportRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def add(self, **kwargs) -> LearningReport:
        r = LearningReport(**kwargs)
        self.db.add(r)
        await self.db.flush()
        return r

    async def get(self, report_id: str) -> LearningReport | None:
        res = await self.db.execute(
            select(LearningReport).where(
                LearningReport.id == report_id, LearningReport.is_deleted.is_(False)
            )
        )
        return res.scalar_one_or_none()

    async def list(self, user_id: str, limit: int = 20) -> list[LearningReport]:
        res = await self.db.execute(
            select(LearningReport)
            .where(LearningReport.user_id == user_id, LearningReport.is_deleted.is_(False))
            .order_by(LearningReport.created_at.desc())
            .limit(limit)
        )
        return list(res.scalars().all())

    async def get_by_session(self, session_id: str) -> LearningReport | None:
        res = await self.db.execute(
            select(LearningReport).where(LearningReport.session_id == session_id)
        )
        return res.scalar_one_or_none()


class UsageRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def add(self, **kwargs) -> ModelUsageLog:
        log = ModelUsageLog(**kwargs)
        self.db.add(log)
        await self.db.flush()
        return log

    async def monthly_tokens(self) -> int:
        now = datetime.now(timezone.utc)
        start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        res = await self.db.execute(
            select(func.coalesce(func.sum(ModelUsageLog.total_tokens), 0)).where(
                ModelUsageLog.created_at >= start
            )
        )
        return int(res.scalar() or 0)
