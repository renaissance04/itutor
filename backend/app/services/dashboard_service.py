from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.course import Course, KnowledgePoint
from app.models.learning import (
    AnswerEvaluation,
    KnowledgeMastery,
    LearningReport,
    LearningSession,
    LearningTask,
)
from app.models.user import User
from app.repositories.learning import (
    EvaluationRepository,
    MasteryRepository,
    ReportRepository,
    SessionRepository,
    TaskRepository,
)


class DashboardService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.sessions = SessionRepository(db)
        self.mastery = MasteryRepository(db)
        self.reports = ReportRepository(db)
        self.tasks = TaskRepository(db)
        self.evals = EvaluationRepository(db)

    async def build(self, user: User) -> dict:
        now = datetime.now(timezone.utc)
        week_ago = now - timedelta(days=6)

        # ---- counts ----
        total_points = int(
            (await self.db.execute(select(func.count(KnowledgePoint.id)).where(KnowledgePoint.is_deleted.is_(False)))).scalar() or 0
        )
        mastery_rows = await self.mastery.list_for_user(user.id)
        distribution = {"mastered": 0, "basic": 0, "needs_review": 0, "not_started": 0}
        for m in mastery_rows:
            distribution[m.mastery_level] = distribution.get(m.mastery_level, 0) + 1
        studied = sum(distribution.get(k, 0) for k in ("mastered", "basic", "needs_review"))
        distribution["not_started"] = max(0, total_points - studied)
        mastered_points = distribution["mastered"]

        completed_tasks = await self.sessions.count_completed_tasks(user.id)
        sessions = await self.sessions.list(user.id, limit=200)

        # ---- weekly trend ----
        by_day: dict[str, dict] = {}
        for i in range(7):
            day = (now - timedelta(days=6 - i)).date()
            by_day[day.isoformat()] = {"date": day.isoformat(), "minutes": 0, "questions": 0}
        for s in sessions:
            d = s.started_at.date().isoformat() if s.started_at else None
            if d in by_day:
                by_day[d]["minutes"] += int((s.duration_seconds or 0) / 60)
        evals = await self.db.execute(
            select(AnswerEvaluation.created_at).where(
                AnswerEvaluation.user_id == user.id, AnswerEvaluation.created_at >= week_ago
            )
        )
        for (created_at,) in evals.all():
            d = created_at.date().isoformat() if created_at else None
            if d in by_day:
                by_day[d]["questions"] += 1
        weekly_trend = list(by_day.values())

        # ---- recent sessions ----
        recent = []
        for s in sessions[:6]:
            course = await self.db.get(Course, s.course_id)
            kp = await self.db.get(KnowledgePoint, s.knowledge_point_id) if s.knowledge_point_id else None
            recent.append(
                {
                    "session_id": s.id,
                    "course": course.title if course else None,
                    "course_id": s.course_id,
                    "knowledge_point": kp.title if kp else None,
                    "knowledge_point_id": s.knowledge_point_id,
                    "started_at": s.started_at.isoformat() if s.started_at else None,
                    "duration_seconds": s.duration_seconds,
                    "status": s.status,
                    "questions_answered": s.questions_answered,
                }
            )

        # ---- continue learning ----
        continue_learning = []
        seen: set[str] = set()
        for s in sessions:
            if s.status != "active" or s.knowledge_point_id in seen:
                continue
            seen.add(s.knowledge_point_id)
            course = await self.db.get(Course, s.course_id)
            kp = await self.db.get(KnowledgePoint, s.knowledge_point_id) if s.knowledge_point_id else None
            continue_learning.append(
                {
                    "session_id": s.id,
                    "course_id": s.course_id,
                    "course": course.title if course else None,
                    "knowledge_point_id": s.knowledge_point_id,
                    "knowledge_point": kp.title if kp else None,
                    "goal": s.goal,
                    "progress": round((s.questions_answered or 0) / max(1, (s.questions_asked or 1)) * 100, 1),
                    "started_at": s.started_at.isoformat() if s.started_at else None,
                }
            )
        # include in-progress tasks / not started first kp
        if len(continue_learning) < 3:
            tasks = await self.tasks.list(user.id, status="in_progress")
            for t in tasks[:2]:
                course = await self.db.get(Course, t.course_id)
                kp = await self.db.get(KnowledgePoint, t.knowledge_point_id) if t.knowledge_point_id else None
                continue_learning.append(
                    {
                        "session_id": None,
                        "task_id": t.id,
                        "course_id": t.course_id,
                        "course": course.title if course else None,
                        "knowledge_point_id": t.knowledge_point_id,
                        "knowledge_point": kp.title if kp else t.title,
                        "goal": t.goal,
                        "progress": 0,
                    }
                )

        # ---- suggestions ----
        suggestions = await self.build_suggestions(user, mastery_rows)

        # ---- recent reports ----
        reports = await self.reports.list(user.id, limit=5)
        recent_reports = [
            {
                "id": r.id,
                "title": r.title,
                "summary": r.summary,
                "created_at": r.created_at.isoformat() if r.created_at else None,
                "session_id": r.session_id,
            }
            for r in reports
        ]

        return {
            "total_learning_seconds": user.total_learning_seconds,
            "completed_tasks": completed_tasks,
            "current_streak_days": user.current_streak_days,
            "mastered_points": mastered_points,
            "total_points": total_points,
            "mastery_distribution": distribution,
            "weekly_trend": weekly_trend,
            "recent_sessions": recent,
            "continue_learning": continue_learning[:3],
            "suggestions": suggestions,
            "recent_reports": recent_reports,
            "user": {
                "id": user.id,
                "display_name": user.display_name,
                "role": user.role,
                "avatar_url": user.avatar_url,
            },
        }

    async def build_suggestions(self, user: User, mastery_rows: list[KnowledgeMastery]) -> list[dict]:
        suggestions: list[dict] = []
        # 1) weak knowledge points with recent errors
        weak = sorted(
            [m for m in mastery_rows if m.mastery_score < 60 and m.attempt_count > 0],
            key=lambda m: m.mastery_score,
        )[:2]
        for m in weak:
            kp = await self.db.get(KnowledgePoint, m.knowledge_point_id)
            if kp is None:
                continue
            suggestions.append(
                {
                    "title": f"巩固「{kp.title}」",
                    "detail": f"该知识点当前掌握度 {m.mastery_score:.0f}，建议再完成一次针对性练习。",
                    "kind": "review",
                    "knowledge_point_id": kp.id,
                }
            )
        # 2) misconceptions from evaluations
        misconceptions = await self.db.execute(
            select(AnswerEvaluation.misconception, AnswerEvaluation.knowledge_point_id)
            .where(
                AnswerEvaluation.user_id == user.id,
                AnswerEvaluation.misconception.isnot(None),
            )
            .order_by(AnswerEvaluation.created_at.desc())
            .limit(3)
        )
        seen = set()
        for mis, kp_id in misconceptions.all():
            if mis in seen:
                continue
            seen.add(mis)
            suggestions.append(
                {
                    "title": "纠正一个错误认知",
                    "detail": mis,
                    "kind": "misconception",
                    "knowledge_point_id": kp_id,
                }
            )
        # 3) mastered -> transfer
        mastered = [m for m in mastery_rows if m.mastery_level == "mastered"][:1]
        for m in mastered:
            kp = await self.db.get(KnowledgePoint, m.knowledge_point_id)
            if kp:
                suggestions.append(
                    {
                        "title": "进行知识迁移测试",
                        "detail": f"你已掌握「{kp.title}」，建议完成一次迁移练习，检验能否在新场景中应用。",
                        "kind": "transfer",
                        "knowledge_point_id": kp.id,
                    }
                )
        # 4) default: continue first unfinished knowledge point
        if not suggestions:
            kp = (
                await self.db.execute(
                    select(KnowledgePoint).where(KnowledgePoint.is_deleted.is_(False)).order_by(KnowledgePoint.order_index.asc()).limit(1)
                )
            ).scalar_one_or_none()
            if kp:
                suggestions.append(
                    {
                        "title": f"开始学习「{kp.title}」",
                        "detail": "你还没有开始学习这个知识点，建议从它开始建立学习节奏。",
                        "kind": "continue",
                        "knowledge_point_id": kp.id,
                    }
                )
        return suggestions[:4]
