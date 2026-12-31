from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.evaluators.dimensions import DIMENSIONS, level_for_score
from app.models.learning import LearningReport, LearningSession
from app.repositories.courses import CourseRepository
from app.repositories.learning import (
    EvaluationRepository,
    EvidenceRepository,
    MasteryRepository,
    MessageRepository,
    ReportRepository,
    SessionRepository,
)

# Reports clearly separate four kinds of content:
#   facts         -> objective record (counts, durations, verdicts)
#   rule_inference-> deterministic computation (mastery delta, accuracy)
#   ai_analysis   -> subjective analysis (LLM or template when unavailable)
#   ai_suggestions-> next-step suggestions


class ReportService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.sessions = SessionRepository(db)
        self.messages = MessageRepository(db)
        self.evals = EvaluationRepository(db)
        self.evidence = EvidenceRepository(db)
        self.mastery = MasteryRepository(db)
        self.reports = ReportRepository(db)
        self.courses = CourseRepository(db)

    async def generate_session_report(
        self, session: LearningSession, *, force_ai: bool = False
    ) -> LearningReport:
        # AI report analysis is billed to the account's own API key: refuse to
        # generate (or regenerate) when the account has not configured/verified one.
        from app.models.user import User
        from app.services.user_llm import provider_for_user

        owner = await self.db.get(User, session.user_id)
        provider_for_user(owner)  # raises LLMNotConfiguredError (402) when blocked
        existing = await self.reports.get_by_session(session.id)
        if existing is not None and not force_ai and (existing.ai_analysis_json or {}).get("generated"):
            # keep the AI analysis that was really generated before
            return existing
        evaluations = await self.evals.list_for_session(session.id)
        kp = await self.courses.get_knowledge_point(session.knowledge_point_id) if session.knowledge_point_id else None
        course = await self.courses.get_plain(session.course_id)
        mastery_row = (
            await self.mastery.get(session.user_id, session.knowledge_point_id)
            if session.knowledge_point_id
            else None
        )
        evidence = (
            await self.evidence.list_for_kp(session.user_id, session.knowledge_point_id)
            if session.knowledge_point_id
            else []
        )
        history = (
            await self.mastery.list_history(session.user_id, session.knowledge_point_id, limit=200)
            if session.knowledge_point_id
            else []
        )

        if session.duration_seconds == 0 and session.started_at:
            from app.core.timeutil import seconds_between

            session.duration_seconds = seconds_between(session.started_at, session.ended_at)

        # ---------------- facts (objective) ----------------
        correct = sum(1 for e in evaluations if e.verdict == "correct")
        partial = sum(1 for e in evaluations if e.verdict == "partial")
        incorrect = sum(1 for e in evaluations if e.verdict == "incorrect")
        off_topic = sum(1 for e in evaluations if e.verdict == "off_topic")
        hint_used = sum(e.hint_count for e in evaluations)
        misconceptions: list[str] = []
        for e in evaluations:
            if e.misconception and e.misconception not in misconceptions:
                misconceptions.append(e.misconception)
        for ev in evidence:
            if ev.evidence_type == "misconception" and ev.detail and ev.detail not in misconceptions:
                misconceptions.append(ev.detail)

        facts = {
            "duration_seconds": session.duration_seconds,
            "questions_asked": session.questions_asked,
            "questions_answered": len(evaluations),
            "correct": correct,
            "partial": partial,
            "incorrect": incorrect,
            "off_topic": off_topic,
            "hint_used": hint_used,
            "knowledge_point": kp.title if kp else None,
            "course": course.title if course else None,
            "session_goal": session.goal,
            "started_at": session.started_at.isoformat() if session.started_at else None,
            "ended_at": session.ended_at.isoformat() if session.ended_at else None,
            "answer_details": [
                {
                    "question_id": e.question_id,
                    "verdict": e.verdict,
                    "error_type": e.error_type,
                    "hint_count": e.hint_count,
                    "is_independent": e.is_independent,
                    "evaluator": e.evaluator,
                    "rationale": e.rationale,
                }
                for e in evaluations
            ],
        }

        # ---------------- rule inference (deterministic) ----------------
        accuracy = round(correct / max(1, len(evaluations)), 3)
        session_history = [h for h in history if h.session_id == session.id]
        start_score = session_history[0].mastery_score if session_history else 0.0
        end_score = mastery_row.mastery_score if mastery_row else 0.0
        dimensions = {
            d: round(getattr(mastery_row, d), 2) if mastery_row else 0.0 for d in DIMENSIONS
        }
        error_types: dict[str, int] = {}
        for e in evaluations:
            if e.error_type:
                error_types[e.error_type] = error_types.get(e.error_type, 0) + 1
        rule_inference = {
            "accuracy": accuracy,
            "mastery_before": round(start_score, 1),
            "mastery_after": round(end_score, 1),
            "mastery_delta": round(end_score - start_score, 1),
            "mastery_level": level_for_score(end_score),
            "dimensions": dimensions,
            "hint_dependency": round(hint_used / max(1, len(evaluations)), 2),
            "error_type_distribution": error_types,
            "note": "以上为规则计算，用于提供可解释的量化参考，不等同于统计学意义上的掌握概率。",
        }

        # ---------------- AI analysis (subjective, MUST come from the LLM) ----------------
        # If no model is available or the call fails, the report is still generated
        # with objective facts + rule inference, but ai_analysis is explicitly marked
        # as not generated (never a fabricated "AI summary" or a template passed off as AI).
        weak_dims = sorted(dimensions.items(), key=lambda kv: kv[1])[:2]
        strong_dims = sorted(dimensions.items(), key=lambda kv: kv[1], reverse=True)[:2]
        dim_cn = {
            "concept": "概念理解",
            "principle": "原理理解",
            "code": "代码理解",
            "application": "应用能力",
            "transfer": "知识迁移",
        }
        ai_analysis: dict = {"generated": False, "model": None, "summary": "", "summary_text": "", "content": "", "strengths": [], "weaknesses": [], "error": None}
        ai_suggestions: dict = {"generated": False, "items": [], "suggestions": [], "source": None, "error": None}
        try:
            from app.models.user import User
            from app.services.llm_error import LLMCallError
            from app.services.user_llm import provider_for_user

            owner = await self.db.get(User, session.user_id)
            provider = provider_for_user(owner)
            data_context = {
                "知识点": kp.title if kp else "知识点",
                "作答次数": len(evaluations),
                "判定统计": {"correct": correct, "partial": partial, "incorrect": incorrect, "off_topic": off_topic},
                "提示次数": hint_used,
                "掌握度变化": f"{start_score:.0f} -> {end_score:.0f}",
                "五维": dimensions,
                "错误认知": misconceptions[:3],
                "掌握等级": level_for_score(end_score),
            }
            import json as _json

            prompt = (
                "你是学习分析助手。请基于下面的客观学习数据，输出严格 JSON：\n"
                '{"summary": "对本次学习的简短总结(120字内)", "strengths": ["优势1"], "weaknesses": ["薄弱点1"], '
                '"suggestions": [{"title": "建议标题", "detail": "具体可执行的建议", "kind": "review|continue|transfer|misconception"}]}\n'
                "要求：不要捏造数据，只依据给出的数据；建议要具体、可执行；输出只包含 JSON，不要额外文字。\n"
                f"学习数据：{_json.dumps(data_context, ensure_ascii=False)}"
            )
            result = await provider.chat(
                [
                    {"role": "system", "content": "你是 ITutor 的学习分析助手，只输出合法 JSON。"},
                    {"role": "user", "content": prompt},
                ],
                max_tokens=700,
            )
            if result.status == "ok" and result.content.strip():
                raw = result.content.strip()
                start = raw.find("{")
                end = raw.rfind("}")
                parsed = _json.loads(raw[start : end + 1]) if start != -1 and end != -1 else {}
                summary = str(parsed.get("summary") or "").strip()
                items = [s for s in (parsed.get("suggestions") or []) if isinstance(s, dict) and s.get("title")]
                if summary:
                    ai_analysis.update(
                        generated=True,
                        model=result.model,
                        summary=summary,
                        summary_text=summary,
                        content=summary,
                        strengths=[str(x) for x in (parsed.get("strengths") or [])][:4],
                        weaknesses=[str(x) for x in (parsed.get("weaknesses") or [])][:4],
                        error=None,
                    )
                if items:
                    ai_suggestions.update(generated=True, items=items, suggestions=items, source=result.model, error=None)
                if not summary:
                    ai_analysis["error"] = "模型返回格式不符合预期"
            else:
                ai_analysis["error"] = result.error_message or "AI 分析调用失败"
                ai_suggestions["error"] = ai_analysis["error"]
        except LLMCallError as exc:
            if force_ai:
                raise
            ai_analysis["error"] = exc.message
            ai_suggestions["error"] = exc.message
        except Exception as exc:  # noqa: BLE001
            from app.core.errors import AppError

            if isinstance(exc, AppError):
                # e.g. LLMNotConfiguredError: the account's API key is missing/unverified
                if force_ai:
                    raise
                ai_analysis["error"] = exc.message
                ai_suggestions["error"] = exc.message
                raise_exc = exc
            else:
                if force_ai:
                    raise
                ai_analysis["error"] = "AI 分析调用失败"
                ai_suggestions["error"] = "AI 分析调用失败"
                raise_exc = None
            _ = raise_exc

        title = f"{kp.title if kp else '学习'} · {datetime.now(timezone.utc).strftime('%m月%d日')} 学习报告"
        payload = dict(
            user_id=session.user_id,
            session_id=session.id,
            course_id=session.course_id,
            title=title,
            report_type="session",
            duration_seconds=session.duration_seconds,
            questions_asked=session.questions_asked,
            questions_answered=len(evaluations),
            correct_count=correct,
            hint_used=hint_used,
            summary=f"掌握度 {start_score:.0f} → {end_score:.0f}，正确率 {accuracy:.0%}",
            facts_json=facts,
            rule_inference_json=rule_inference,
            ai_analysis_json=ai_analysis,
            ai_suggestions_json=ai_suggestions,
            generated_at=datetime.now(timezone.utc),
        )
        if existing is not None:
            for k, v in payload.items():
                if k != "user_id" and k != "session_id":
                    setattr(existing, k, v)
            await self.db.flush()
            return existing
        return await self.reports.add(**payload)

    async def attach_ai_analysis(self, report: LearningReport) -> LearningReport:
        """Re-run the AI analysis for an existing report (explicit retry action)."""
        session = await self.sessions.get(report.session_id) if report.session_id else None
        if session is None:
            return report
        return await self.generate_session_report(session, force_ai=True)

    async def list_reports(self, user_id: str, limit: int = 20) -> list[LearningReport]:
        return await self.reports.list(user_id, limit=limit)

    async def get_report(self, report_id: str) -> LearningReport | None:
        return await self.reports.get(report_id)
