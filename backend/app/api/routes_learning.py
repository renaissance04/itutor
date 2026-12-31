from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db, require_llm_configured
from app.core.errors import ForbiddenError, NotFoundError
from app.models.course import Chapter, Course, KnowledgePoint
from app.models.learning import AnswerEvaluation, KnowledgeMastery, LearningReport
from app.models.user import User
from app.repositories.courses import CourseRepository
from app.repositories.learning import (
    EvaluationRepository,
    MasteryRepository,
    ReportRepository,
    SessionRepository,
    TaskRepository,
    UsageRepository,
)
from app.schemas.learning import (
    DashboardOut,
    MasteryHistoryOut,
    MasteryOut,
    ReportOut,
    TaskCreate,
    TaskOut,
)
from app.services.dashboard_service import DashboardService

router = APIRouter(tags=["learning"])


@router.get("/dashboard", response_model=DashboardOut)
async def dashboard(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await DashboardService(db).build(user)


@router.get("/mastery", response_model=list[MasteryOut])
async def list_mastery(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    rows = await MasteryRepository(db).list_for_user(user.id)
    out = []
    for m in rows:
        kp = await db.get(KnowledgePoint, m.knowledge_point_id)
        item = MasteryOut.model_validate(m).model_dump()
        item["knowledge_point_title"] = kp.title if kp else None
        out.append(item)
    return out


@router.get("/mastery/{kp_id}", response_model=MasteryOut)
async def get_mastery(
    kp_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    row = await MasteryRepository(db).get(user.id, kp_id)
    if row is None:
        return MasteryOut(
            knowledge_point_id=kp_id, mastery_score=0, mastery_level="not_started",
            concept=0, principle=0, code=0, application=0, transfer=0,
            attempt_count=0, correct_count=0, hint_dependency=0, trend="flat",
        )
    kp = await db.get(KnowledgePoint, kp_id)
    item = MasteryOut.model_validate(row).model_dump()
    item["knowledge_point_title"] = kp.title if kp else None
    return item


@router.get("/mastery/{kp_id}/history", response_model=list[MasteryHistoryOut])
async def mastery_history(
    kp_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    return await MasteryRepository(db).list_history(user.id, kp_id)


@router.get("/reports", response_model=list[ReportOut])
async def list_reports(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await ReportRepository(db).list(user.id)


@router.get("/reports/{report_id}", response_model=ReportOut)
async def get_report(
    report_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    report = await ReportRepository(db).get(report_id)
    if report is None:
        raise NotFoundError("报告不存在")
    if report.user_id != user.id:
        raise ForbiddenError("无权查看该报告")
    return report


@router.post("/reports/{report_id}/analyze", response_model=ReportOut)
async def analyze_report(
    report_id: str, user: User = Depends(require_llm_configured), db: AsyncSession = Depends(get_db)
):
    """Explicitly (re)generate the AI analysis of a report using the real LLM API."""
    from app.services.report_service import ReportService

    report = await ReportRepository(db).get(report_id)
    if report is None:
        raise NotFoundError("报告不存在")
    if report.user_id != user.id:
        raise ForbiddenError("无权查看该报告")
    report = await ReportService(db).attach_ai_analysis(report)
    await db.commit()
    return report


@router.get("/tasks", response_model=list[TaskOut])
async def list_tasks(
    status: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await TaskRepository(db).list(user.id, status=status)


@router.post("/tasks", response_model=TaskOut, status_code=201)
async def create_task(
    payload: TaskCreate, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    if payload.user_id and payload.user_id != user.id:
        raise ForbiddenError("学生只能为自己创建任务")
    from datetime import datetime, timezone

    task = await TaskRepository(db).add(
        user_id=user.id,
        course_id=payload.course_id,
        knowledge_point_id=payload.knowledge_point_id,
        title=payload.title,
        description=payload.description,
        goal=payload.goal,
        target_mastery=payload.target_mastery,
        due_at=payload.due_at,
        estimated_minutes=payload.estimated_minutes,
        source="self",
        status="pending",
    )
    await db.commit()
    return task


@router.post("/tasks/{task_id}/complete", response_model=TaskOut)
async def complete_task(
    task_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    from datetime import datetime, timezone

    task = await TaskRepository(db).get(task_id)
    if task is None:
        raise NotFoundError("任务不存在")
    if task.user_id != user.id:
        raise ForbiddenError("无权操作该任务")
    task.status = "completed"
    task.completed_at = datetime.now(timezone.utc)
    await db.commit()
    return task


@router.get("/evidence")
async def list_evidence(
    knowledge_point_id: str | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(AnswerEvaluation).where(AnswerEvaluation.user_id == user.id)
    if knowledge_point_id:
        stmt = stmt.where(AnswerEvaluation.knowledge_point_id == knowledge_point_id)
    stmt = stmt.order_by(AnswerEvaluation.created_at.desc()).limit(50)
    res = await db.execute(stmt)
    return [
        {
            "id": e.id,
            "knowledge_point_id": e.knowledge_point_id,
            "question_id": e.question_id,
            "verdict": e.verdict,
            "error_type": e.error_type,
            "hint_count": e.hint_count,
            "is_independent": e.is_independent,
            "misconception": e.misconception,
            "rationale": e.rationale,
            "dimensions": e.dimensions_json,
            "evaluator": e.evaluator,
            "session_id": e.session_id,
            "created_at": e.created_at.isoformat() if e.created_at else None,
        }
        for e in res.scalars().all()
    ]


@router.get("/profile")
async def learning_profile(
    course_id: str | None = None,
    days: int = Query(default=90, ge=1, le=365),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Long-term personal learning archive."""
    from datetime import datetime, timedelta, timezone

    from app.core.timeutil import ensure_aware

    since = datetime.now(timezone.utc) - timedelta(days=days)
    sessions = await SessionRepository(db).list(user.id, limit=500)
    if course_id:
        sessions = [s for s in sessions if s.course_id == course_id]
    sessions = [s for s in sessions if s.started_at and ensure_aware(s.started_at) >= since]

    mastery_rows = await MasteryRepository(db).list_for_user(user.id)
    history = await MasteryRepository(db).list_history(user.id, limit=1000)
    evals_stmt = select(AnswerEvaluation).where(
        AnswerEvaluation.user_id == user.id, AnswerEvaluation.created_at >= since
    )
    if course_id:
        evals_stmt = evals_stmt.where(AnswerEvaluation.knowledge_point_id.in_(
            select(KnowledgePoint.id).where(KnowledgePoint.course_id == course_id)
        ))
    all_evals = list((await db.execute(evals_stmt.order_by(AnswerEvaluation.created_at.asc()).limit(2000))).scalars().all())
    evals = [e for e in all_evals if e.created_at and ensure_aware(e.created_at) >= since]
    tasks = await TaskRepository(db).list(user.id)
    reports = await ReportRepository(db).list(user.id, limit=50)

    # activity by day
    activity: dict[str, dict] = {}
    for s in sessions:
        d = s.started_at.date().isoformat()
        row = activity.setdefault(d, {"date": d, "minutes": 0, "sessions": 0, "questions": 0})
        row["minutes"] += int((s.duration_seconds or 0) / 60)
        row["sessions"] += 1
    for e in evals:
        d = e.created_at.date().isoformat()
        row = activity.setdefault(d, {"date": d, "minutes": 0, "sessions": 0, "questions": 0})
        row["questions"] += 1

    # misconceptions over time
    misconception_points = []
    seen = set()
    for e in reversed(evals):
        if e.misconception and e.misconception not in seen:
            seen.add(e.misconception)
            misconception_points.append(
                {"misconception": e.misconception, "created_at": e.created_at.isoformat()}
            )

    completed_tasks = sum(1 for t in tasks if t.status == "completed")
    return {
        "total_learning_seconds": sum(s.duration_seconds or 0 for s in sessions),
        "session_count": len(sessions),
        "question_count": len(evals),
        "correct_rate": round(sum(1 for e in evals if e.verdict == "correct") / max(1, len(evals)), 3),
        "completed_tasks": completed_tasks,
        "total_tasks": len(tasks),
        "activity": sorted(activity.values(), key=lambda r: r["date"]),
        "mastery": [
            {
                "knowledge_point_id": m.knowledge_point_id,
                "mastery_score": m.mastery_score,
                "mastery_level": m.mastery_level,
                "trend": m.trend,
                "concept": m.concept,
                "principle": m.principle,
                "code": m.code,
                "application": m.application,
                "transfer": m.transfer,
            }
            for m in mastery_rows
        ],
        "mastery_history": [
            {
                "knowledge_point_id": h.knowledge_point_id,
                "mastery_score": h.mastery_score,
                "created_at": h.created_at.isoformat(),
                "session_id": h.session_id,
            }
            for h in history
        ],
        "misconceptions": misconception_points,
        "reports": [
            {"id": r.id, "title": r.title, "summary": r.summary, "created_at": r.created_at.isoformat()}
            for r in reports
        ],
    }
