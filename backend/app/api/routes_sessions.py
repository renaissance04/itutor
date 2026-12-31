from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db, require_llm_configured
from app.core.errors import NotFoundError
from app.models.user import User
from app.repositories.courses import CourseRepository
from app.repositories.learning import (
    EvidenceRepository,
    MasteryRepository,
    MessageRepository,
    ReportRepository,
    SessionRepository,
)
from app.schemas.learning import (
    AnswerRequest,
    EvaluationOut,
    HintRequest,
    MasteryOut,
    MessageOut,
    RegenerateRequest,
    ReportOut,
    SessionCreateRequest,
    SessionDetailOut,
    SessionOut,
    TickResponse,
)
from app.services.report_service import ReportService
from app.services.session_service import SessionService
from app.services.tutor_service import TutorService
from app.services.user_llm import provider_for_user

router = APIRouter(prefix="/sessions", tags=["sessions"])


def _session_out(s) -> SessionOut:
    return SessionOut.model_validate(s)


@router.get("", response_model=list[SessionOut])
async def list_sessions(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await SessionService(db).list_sessions(user)


@router.post("", response_model=SessionOut, status_code=201)
async def start_session(
    payload: SessionCreateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    session = await SessionService(db).start_session(user, payload.model_dump())
    await db.commit()
    return session


@router.get("/{session_id}", response_model=SessionDetailOut)
async def get_session(
    session_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    detail = await SessionService(db).detail(session_id, user)
    s = detail["session"]
    out = SessionDetailOut.model_validate(s)
    out.messages = [MessageOut.model_validate(m) for m in detail["messages"]]
    out.course_title = detail["course_title"]
    out.knowledge_point_title = detail["knowledge_point_title"]
    out.knowledge_point_objective = detail["knowledge_point_objective"]
    return out


@router.post("/{session_id}/start", response_model=SessionDetailOut)
async def open_session(
    session_id: str, user: User = Depends(require_llm_configured), db: AsyncSession = Depends(get_db)
):
    service = SessionService(db)
    s = await service.get_owned(session_id, user)
    needs_question = s.status == "active" and not (s.state_json or {}).get("current_question")
    if needs_question:
        # opening the workbench requires the user's own LLM API
        provider = provider_for_user(user)
        tutor = TutorService(db)
        await service.ensure_welcome_message(s)
        await tutor.open_session(s, provider=provider)
    await db.commit()
    return await get_session(session_id, user, db)


@router.post("/{session_id}/answer", response_model=TickResponse)
async def answer(
    session_id: str,
    payload: AnswerRequest,
    user: User = Depends(require_llm_configured),
    db: AsyncSession = Depends(get_db),
):
    service = SessionService(db)
    s = await service.get_owned(session_id, user)
    if s.status != "active":
        from app.core.errors import ValidationError

        raise ValidationError("该学习会话已结束，请重新开始")
    provider = provider_for_user(user)
    tutor = TutorService(db)
    result = await tutor.handle_answer(
        s, content=payload.content, provider=provider, user_message_id=payload.message_id
    )
    await db.commit()
    decision = result.get("decision")
    return TickResponse(
        evaluation=EvaluationOut.model_validate(result["evaluation"]) if result.get("evaluation") else None,
        decision=decision.model_dump() if decision else {
            "next_action": "ASK_FOLLOWUP", "reason": "", "hint_level": 0,
            "next_question_type": "concept", "target_knowledge_point": "", "difficulty": s.current_difficulty,
            "confidence": 0.0,
        },
        reply=MessageOut.model_validate(result["reply"]) if result.get("reply") else None,
        question=MessageOut.model_validate(result["question"]) if result.get("question") else None,
        session=_session_out(result["session"]),
        mastery=_mastery_out(result.get("mastery")),
        report=ReportOut.model_validate(result["report"]) if result.get("report") else None,
    )


def _mastery_out(m) :
    if m is None:
        return None
    return MasteryOut(
        knowledge_point_id=m.knowledge_point_id,
        mastery_score=m.mastery_score,
        mastery_level=m.mastery_level,
        concept=m.concept,
        principle=m.principle,
        code=m.code,
        application=m.application,
        transfer=m.transfer,
        attempt_count=m.attempt_count,
        correct_count=m.correct_count,
        hint_dependency=m.hint_dependency,
        trend=m.trend,
        last_evaluated_at=m.last_evaluated_at,
    )


@router.post("/{session_id}/hint", response_model=MessageOut)
async def request_hint(
    session_id: str,
    payload: HintRequest,
    user: User = Depends(require_llm_configured),
    db: AsyncSession = Depends(get_db),
):
    s = await SessionService(db).get_owned(session_id, user)
    provider = provider_for_user(user)
    msg = await TutorService(db).request_hint(s, payload.level, provider=provider)
    await db.commit()
    return msg


@router.post("/{session_id}/regenerate", response_model=MessageOut)
async def regenerate(
    session_id: str,
    payload: RegenerateRequest | None = None,
    user: User = Depends(require_llm_configured),
    db: AsyncSession = Depends(get_db),
):
    _ = payload
    s = await SessionService(db).get_owned(session_id, user)
    provider = provider_for_user(user)
    msg = await TutorService(db).regenerate_last(s, provider=provider)
    await db.commit()
    return msg


@router.post("/{session_id}/finish")
async def finish(
    session_id: str, user: User = Depends(require_llm_configured), db: AsyncSession = Depends(get_db)
):
    s = await SessionService(db).get_owned(session_id, user)
    report = await TutorService(db).finish(s)
    await db.commit()
    return {"session": _session_out(s), "report": ReportOut.model_validate(report)}


@router.post("/messages/{message_id}/feedback")
async def message_feedback(
    message_id: str,
    payload: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import select
    from app.models.learning import Message

    res = await db.execute(
        select(Message).where(Message.id == message_id, Message.user_id == user.id)
    )
    msg = res.scalar_one_or_none()
    if msg is None:
        raise NotFoundError("消息不存在")
    meta = dict(msg.meta or {})
    meta["feedback"] = {"useful": bool(payload.get("useful", True)), "comment": payload.get("comment")}
    msg.meta = meta
    await db.commit()
    return {"detail": "已记录反馈", "message_id": message_id}


# ---- mastery / evidence / reports under sessions prefix ----
@router.get("/{session_id}/evaluations", response_model=list[EvaluationOut])
async def session_evaluations(
    session_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    await SessionService(db).get_owned(session_id, user)
    from app.repositories.learning import EvaluationRepository

    return [
        EvaluationOut.model_validate(e)
        for e in await EvaluationRepository(db).list_for_session(session_id)
    ]


@router.get("/{session_id}/report", response_model=ReportOut)
async def session_report(
    session_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    s = await SessionService(db).get_owned(session_id, user)
    report = await ReportRepository(db).get_by_session(s.id)
    if report is None:
        report = await ReportService(db).generate_session_report(s)
        await db.commit()
    return report


@router.post("/{session_id}/report/analyze", response_model=ReportOut)
async def analyze_session_report(
    session_id: str, user: User = Depends(require_llm_configured), db: AsyncSession = Depends(get_db)
):
    """Explicitly (re)generate a report's AI analysis with the account's own API key."""
    s = await SessionService(db).get_owned(session_id, user)
    report = await ReportService(db).generate_session_report(s, force_ai=True)
    await db.commit()
    return report


@router.post("/{session_id}/chat/stream")
async def chat_stream(
    session_id: str,
    payload: AnswerRequest,
    user: User = Depends(require_llm_configured),
    db: AsyncSession = Depends(get_db),
):
    """SSE variant of /answer.

    Runs the full AI teaching turn (evaluation + strategy + LLM-generated reply;
    all real LLM calls, any failure raises an explicit error before streaming),
    then emits the structured payload as ``meta`` and the reply text as ``delta``
    events. The reply itself is produced by the LLM in ``handle_answer`` — there is
    no scripted/chunked-replay fallback.
    """
    import json as _json

    from fastapi.responses import StreamingResponse

    from app.core.errors import ValidationError

    service = SessionService(db)
    s = await service.get_owned(session_id, user)
    if s.status != "active":
        raise ValidationError("该学习会话已结束，请重新开始")

    provider = provider_for_user(user)
    tutor = TutorService(db)
    result = await tutor.handle_answer(
        s, content=payload.content, provider=provider, user_message_id=payload.message_id
    )
    await db.commit()

    decision = result.get("decision")
    evaluation = result.get("evaluation")
    reply = result.get("reply")
    answer_payload = {
        "evaluation": EvaluationOut.model_validate(evaluation).model_dump() if evaluation else None,
        "decision": decision.model_dump() if decision else None,
        "reply": MessageOut.model_validate(reply).model_dump() if reply else None,
        "question": MessageOut.model_validate(result["question"]).model_dump() if result.get("question") else None,
        "session": _session_out(result["session"]).model_dump(),
        "mastery": _mastery_out(result.get("mastery")).model_dump() if result.get("mastery") else None,
        "report": ReportOut.model_validate(result["report"]).model_dump() if result.get("report") else None,
    }

    async def event_stream():
        yield "event: meta\ndata: " + _json.dumps(answer_payload, ensure_ascii=False, default=str) + "\n\n"
        # The reply was generated by the LLM; stream it in small deltas (no template).
        reply_content = reply.content if reply else ""
        if reply_content:
            # split into character-sized chunks so the UI renders progressively
            step = max(2, len(reply_content) // 80)
            for i in range(0, len(reply_content), step):
                yield "event: delta\ndata: " + _json.dumps({"content": reply_content[i:i + step]}, ensure_ascii=False) + "\n\n"
        yield "event: done\ndata: {}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")
