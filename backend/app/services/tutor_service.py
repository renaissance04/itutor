from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.prompts import FOLLOWUP_SYSTEM, TEACHER_SYSTEM
from app.agents.workflow import (
    TutorContext,
    analyze_answer_node,
    build_tutor_context_text,
    decide_strategy_node,
)
from app.core.errors import NotFoundError, ValidationError
from app.evaluators.answer import AnalyzedAnswer, analyze_answer
from app.evaluators.mastery_service import MasteryService
from app.knowledge.retrieval_service import (
    RetrievalOutcome,
    RetrievalService,
    build_retrieval_block,
    validate_sources,
)
from app.knowledge.service import CourseKnowledgeService
from app.models.course import Question
from app.models.learning import KnowledgeMastery, LearningReport, LearningSession, Message
from app.repositories.courses import CourseRepository
from app.repositories.learning import (
    EvaluationRepository,
    EvidenceRepository,
    MasteryRepository,
    MessageRepository,
    ReportRepository,
    SessionRepository,
    UsageRepository,
)
from app.services.course_service import CourseService
from app.services.llm_error import call_llm, llm_failure
from app.services.model_provider import ModelProvider
from app.services.report_service import ReportService
from app.services.user_llm import provider_for_user
from app.strategies.decision import TeachingDecision, fallback_decision
from app.strategies.rules import decide_next_step

HISTORY_WINDOW = 12


class TutorService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.sessions = SessionRepository(db)
        self.messages = MessageRepository(db)
        self.evals = EvaluationRepository(db)
        self.evidence = EvidenceRepository(db)
        self.mastery_repo = MasteryRepository(db)
        self.reports = ReportRepository(db)
        self.courses = CourseRepository(db)
        self.usage = UsageRepository(db)
        self.mastery_service = MasteryService(db)
        self.knowledge = CourseKnowledgeService()
        self.retrieval = RetrievalService(db)
        self.course_service = CourseService(db)

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    async def _log_usage(self, *, user_id: str, session_id: str | None, purpose: str, result) -> None:
        if result is None:
            return
        await self.usage.add(
            user_id=user_id,
            session_id=session_id,
            model=result.model,
            purpose=purpose,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            total_tokens=result.total_tokens,
            latency_ms=result.latency_ms,
            status=result.status,
            error_message=(result.error or "")[:500] or None,
        )

    async def _context(self, session: LearningSession) -> tuple[TutorContext, object]:
        kp = await self.courses.get_knowledge_point(session.knowledge_point_id) if session.knowledge_point_id else None
        course = await self.courses.get_plain(session.course_id)
        mastery = (
            await self.mastery_repo.get(session.user_id, session.knowledge_point_id)
            if session.knowledge_point_id
            else None
        )
        msgs = await self.messages.list_for_session(session.id, limit=HISTORY_WINDOW)
        evidence = (
            await self.evidence.list_for_kp(session.user_id, session.knowledge_point_id)
            if session.knowledge_point_id
            else []
        )
        misconceptions = [e.detail for e in evidence if e.detail and e.evidence_type == "misconception"]
        ctx = TutorContext(
            course_title=course.title if course else "课程",
            kp_title=kp.title if kp else "知识点",
            kp_objective=(kp.learning_objective if kp else None) or session.goal,
            kp_content=(kp.content or kp.summary) if kp else None,
            kp_difficulty=(kp.difficulty if kp else 2) or 2,
            mastery_score=float(mastery.mastery_score) if mastery else 0.0,
            mastery_level=mastery.mastery_level if mastery else "not_started",
            mastery_dimensions={
                "concept": mastery.concept if mastery else 0,
                "principle": mastery.principle if mastery else 0,
                "code": mastery.code if mastery else 0,
                "application": mastery.application if mastery else 0,
                "transfer": mastery.transfer if mastery else 0,
            },
            recent_messages=[
                {"role": m.role, "content": m.content}
                for m in msgs
                if m.message_type in {"chat", "question", "feedback", "followup"}
            ][-6:],
            misconception_history=misconceptions,
        )
        return ctx, kp

    def _session_dict(self, session: LearningSession) -> dict:
        state = dict(session.state_json or {})
        return {
            "consecutive_errors": session.consecutive_errors,
            "hint_level": session.hint_level_used,
            "hint_count": int(state.get("current_hint_count", 0)),
            "mastery_score": float(state.get("mastery_score", 0.0)),
            "transfer_passed": bool(state.get("transfer_passed", False)),
            "questions_answered": session.questions_answered,
            "difficulty": session.current_difficulty,
            "goal_met": bool(state.get("goal_met", False)),
        }

    # ------------------------------------------------------------------
    # question generation
    # ------------------------------------------------------------------
    async def pick_question(
        self,
        *,
        kp_id: str,
        question_type: str,
        difficulty: int,
        exclude_ids: list[str] | None = None,
    ) -> Question | None:
        questions = await self.courses.get_questions(kp_id)
        candidates = [q for q in questions if not exclude_ids or q.id not in exclude_ids]
        if not candidates:
            candidates = questions
        if not candidates:
            return None
        # type match first, then nearest difficulty
        typed = [q for q in candidates if q.question_type == question_type]
        pool = typed or candidates
        pool_difficulty = sorted(pool, key=lambda q: abs((q.difficulty or 2) - difficulty))
        # prefer not already answered in this session
        return pool_difficulty[0]

    async def _pick_question_for(
        self,
        session: LearningSession,
        question_type: str,
        difficulty: int,
        provider: ModelProvider | None = None,
    ) -> tuple[Question | None, str | None, int]:
        """Pick a question, falling back to LLM generation when the bank is empty."""
        if not session.knowledge_point_id:
            return None, None, difficulty
        q = await self.pick_question(
            kp_id=session.knowledge_point_id,
            question_type=question_type,
            difficulty=difficulty,
            exclude_ids=list((session.state_json or {}).get("asked_question_ids", []) or []),
        )
        if q is not None:
            return q, None, q.difficulty or difficulty

        # LLM-generated question when the bank has nothing (requires user's own API)
        if provider is None:
            provider = await self._user_provider(session.user_id)
        if provider is None or not provider.configured:
            from app.core.errors import LLMNotConfiguredError

            raise LLMNotConfiguredError()
        kp = await self.courses.get_knowledge_point(session.knowledge_point_id)
        course = await self.courses.get_plain(session.course_id)
        result = await provider.chat(
            [
                {"role": "system", "content": TEACHER_SYSTEM},
                {
                    "role": "user",
                    "content": (
                        f"请为知识点《{kp.title if kp else ''}》（课程：{course.title if course else ''}）"
                        f"生成一道{question_type}类型的题目，难度 {difficulty}/5。"
                        "只输出题目内容（中文），不要包含答案。"
                    ),
                },
            ],
            max_tokens=400,
        )
        await self._log_usage(user_id=session.user_id, session_id=session.id, purpose="question", result=result)
        if result.status != "ok" or not result.content.strip():
            raise llm_failure(result.error_kind, result.error_message, result.error)
        return None, result.content.strip(), difficulty

    # ------------------------------------------------------------------
    # asking a question (first turn / after evaluation)
    # ------------------------------------------------------------------
    async def ask_question(
        self,
        session: LearningSession,
        *,
        question_type: str = "concept",
        difficulty: int | None = None,
        hint_level: int = 0,
        lead_in: str | None = None,
        provider: ModelProvider | None = None,
    ) -> Message | None:
        difficulty = difficulty or session.current_difficulty or 2
        q, generated, used_difficulty = await self._pick_question_for(
            session, question_type, difficulty, provider=provider
        )
        state = dict(session.state_json or {})
        if q is not None:
            content = q.prompt
            msg = await self.messages.add(
                session_id=session.id,
                user_id=session.user_id,
                role="assistant",
                content=content,
                message_type="question",
                question_id=q.id,
                difficulty=used_difficulty,
                meta={
                    "question_type": q.question_type,
                    "question_id": q.id,
                    "hint_level": hint_level,
                    "target_knowledge_point": session.knowledge_point_id,
                },
            )
            state["current_question"] = {
                "id": q.id,
                "prompt": q.prompt,
                "question_type": q.question_type,
                "difficulty": used_difficulty,
                "reference": q.reference_answer,
                "rubric": q.rubric,
                "misconception": q.common_misconception,
                "hint_l1": q.hint_l1,
                "hint_l2": q.hint_l2,
                "hint_l3": q.hint_l3,
            }
            asked = list(state.get("asked_question_ids", []) or [])
            asked.append(q.id)
            state["asked_question_ids"] = asked[-30:]
        elif generated:
            content = generated
            msg = await self.messages.add(  # generated by the LLM in ask_question
                session_id=session.id,
                user_id=session.user_id,
                role="assistant",
                content=content,
                message_type="question",
                difficulty=used_difficulty,
                meta={
                    "question_type": question_type,
                    "generated": True,
                    "hint_level": hint_level,
                    "target_knowledge_point": session.knowledge_point_id,
                },
            )
            state["current_question"] = {
                "id": None,
                "prompt": generated,
                "question_type": question_type,
                "difficulty": used_difficulty,
                "reference": None,
                "rubric": None,
                "misconception": None,
                "hint_l1": None,
                "hint_l2": None,
                "hint_l3": None,
            }
        else:
            # No bank question available: generate the question with the LLM (no fixed template)
            if provider is None:
                provider = await self._user_provider(session.user_id)
            if provider is None or not provider.configured:
                from app.core.errors import LLMNotConfiguredError

                raise LLMNotConfiguredError()
            kp = await self.courses.get_knowledge_point(session.knowledge_point_id) if session.knowledge_point_id else None
            course = await self.courses.get_plain(session.course_id)
            result = await provider.chat(
                [
                    {"role": "system", "content": TEACHER_SYSTEM},
                    {
                        "role": "user",
                        "content": (
                            f"请为知识点《{kp.title if kp else '知识点'}》（课程：{course.title if course else '课程'}）"
                            f"生成一道 {question_type} 类型的教学问题，难度 {used_difficulty}/5。"
                            "要求用中文，一次只问一个问题，不直接给出答案，只输出题目内容。"
                        ),
                    },
                ],
                max_tokens=400,
            )
            await self._log_usage(user_id=session.user_id, session_id=session.id, purpose="question", result=result)
            if result.status != "ok" or not result.content.strip():
                raise llm_failure(result.error_kind, result.error_message, result.error)
            content = result.content.strip()
            msg = await self.messages.add(
                session_id=session.id,
                user_id=session.user_id,
                role="assistant",
                content=content,
                message_type="question",
                difficulty=used_difficulty,
                meta={"question_type": question_type, "generated": True, "hint_level": hint_level, "target_knowledge_point": session.knowledge_point_id},
            )
            state["current_question"] = {
                "id": None,
                "prompt": content,
                "question_type": question_type,
                "difficulty": used_difficulty,
                "reference": None,
                "rubric": None,
                "misconception": None,
                "hint_l1": None,
                "hint_l2": None,
                "hint_l3": None,
            }
        state["current_hint_level"] = hint_level
        state["current_hint_count"] = 0
        session.current_question_id = state["current_question"]["id"]
        session.questions_asked = (session.questions_asked or 0) + 1
        session.state_json = state
        await self.db.flush()
        return msg

    async def open_session(
        self,
        session: LearningSession,
        if_empty: bool = True,
        provider: ModelProvider | None = None,
    ):
        """Ensure there is a question to answer, used when entering the workbench."""
        state = dict(session.state_json or {})
        if if_empty and state.get("current_question"):
            return None
        return await self.ask_question(session, provider=provider)

    async def _user_provider(self, user_id: str) -> ModelProvider:
        """The account's own LLM provider (raises LLMNotConfiguredError when blocked)."""
        from app.core.errors import LLMNotConfiguredError
        from app.models.user import User

        user = await self.db.get(User, user_id)
        if user is None:
            raise LLMNotConfiguredError("未找到账号信息，无法使用 AI 教学")
        return provider_for_user(user)

    # ------------------------------------------------------------------
    # the main tutoring turn
    # ------------------------------------------------------------------
    async def handle_answer(
        self,
        session: LearningSession,
        *,
        content: str,
        provider: ModelProvider,
        user_message_id: str | None = None,
    ) -> dict:
        """Evaluate one student turn with the user's own LLM API.

        ``provider`` is mandatory: AI teaching always calls the model API that the
        logged-in user configured (raises LLMNotConfiguredError before this point
        when no key is present). LLM failures are surfaced as an error instead of
        silently degrading to a scripted reply.
        """
        if not session.knowledge_point_id:
            raise ValidationError("会话缺少知识点")
        kp = await self.courses.get_knowledge_point(session.knowledge_point_id)
        if kp is None:
            raise NotFoundError("知识点不存在")
        state = dict(session.state_json or {})
        current_q = state.get("current_question") or {}
        if not current_q:
            # student sent a message before any question: treat it as introductory
            await self.messages.add(
                session_id=session.id,
                user_id=session.user_id,
                role="user",
                content=content,
                message_type="chat",
            )
            msg = await self.ask_question(session, provider=provider)
            return {"evaluation": None, "decision": None, "reply": msg, "session": session, "mastery": None, "report": None}

        hint_count = int(state.get("current_hint_count", 0))
        hint_level = int(state.get("current_hint_level", 0))
        difficulty = int(current_q.get("difficulty") or session.current_difficulty or 2)
        qtype = current_q.get("question_type") or "concept"

        # ---- 1. rule-based analysis ------------------------------------
        rule = analyze_answer(
            question=current_q.get("prompt", ""),
            question_type=qtype,
            reference_answer=current_q.get("reference"),
            rubric=current_q.get("rubric"),
            common_misconception=current_q.get("misconception"),
            difficulty=difficulty,
            answer=content,
            hint_count=hint_count,
            hint_level=hint_level,
            independence=hint_count == 0,
        )

        # ---- 2. LLM refinement (required: uses the user's own API) ------
        # The rule pass above supplies deterministic clues (e.g. non-attempt
        # classification / dimension caps); the LLM refines real answers and any
        # LLM failure is surfaced as an error (no silent fallback to templates).
        if rule.no_attempt:
            analysis = rule
        else:
            analysis = await analyze_answer_node(
                ctx=await self._ctx_light(session, kp.id),
                question_prompt=current_q.get("prompt", ""),
                question_type=qtype,
                reference_answer=current_q.get("reference"),
                rubric=current_q.get("rubric"),
                common_misconception=current_q.get("misconception"),
                difficulty=difficulty,
                answer=content,
                hint_count=hint_count,
                hint_level=hint_level,
                is_independent=hint_count == 0,
                rule_result=rule,
                provider=provider,
                use_llm=True,
            )

        # ---- 3. persist evaluation + evidence -------------------------
        user_msg = await self.messages.add(
            session_id=session.id,
            user_id=session.user_id,
            role="user",
            content=content,
            message_type="chat",
            question_id=current_q.get("id"),
            hint_level=hint_count,
            difficulty=difficulty,
        )
        _ = user_message_id

        # ---- 3a. non-attempt (meta-dialogue / not an answer) ------------
        # "try", "不会", "给点提示"... are not scored: no evaluation row, no
        # mastery/evidence update, no verdict in the learning statistics.
        if analysis.no_attempt:
            decision = decide_next_step(**self._rule_kwargs({
                "consecutive_errors": session.consecutive_errors,
                "hint_level": hint_level,
                "hint_count": hint_count,
                "mastery_score": float(state.get("mastery_score", 0.0)),
                "transfer_passed": bool(state.get("transfer_passed", False)),
                "questions_answered": session.questions_answered,
                "difficulty": difficulty,
                "goal_met": bool(state.get("goal_met", False)),
            }, analysis))
            # advance to the next concrete hint level (never repeat the same level)
            if decision.next_action == "GIVE_HINT":
                decision.hint_level = min(3, max(hint_level + 1, decision.hint_level))
            reply_msg, next_msg, finished = await self._produce_reply(
                session=session,
                kp=kp,
                context_text=await self._context_text(session),
                analysis=analysis,
                decision=decision,
                current_q=current_q,
                hint_count=hint_count,
                hint_level=hint_level,
                state=state,
                provider=provider,
                last_answer=content,
            )
            session.state_json = state
            if finished:
                session.status = "completed"
            await self.db.flush()
            return {
                "evaluation": None,
                "decision": decision,
                "reply": reply_msg,
                "question": next_msg,
                "session": session,
                "mastery": await self.mastery_repo.get(session.user_id, session.knowledge_point_id),
                "report": None,
                "no_attempt": True,
            }

        evaluation = await self.evals.add(
            session_id=session.id,
            user_id=session.user_id,
            knowledge_point_id=session.knowledge_point_id,
            question_id=current_q.get("id"),
            question_prompt=current_q.get("prompt", ""),
            student_answer=content,
            question_type=qtype,
            difficulty=difficulty,
            hint_count=hint_count,
            is_independent=analysis.is_independent,
            is_correct=analysis.verdict == "correct",
            verdict=analysis.verdict,
            error_type=analysis.error_type,
            explanation_quality=analysis.explanation_quality,
            dimensions_json=analysis.dimensions.as_dict(),
            misconception=analysis.misconception,
            rationale=analysis.rationale,
            evaluator=analysis.evaluator,
            message_id=user_msg.id,
        )

        polarity = "positive" if analysis.verdict == "correct" else ("negative" if analysis.verdict in {"incorrect", "off_topic"} else "neutral")
        await self.evidence.add(
            user_id=session.user_id,
            knowledge_point_id=session.knowledge_point_id,
            session_id=session.id,
            evaluation_id=evaluation.id,
            evidence_type="answer",
            weight=1.0 if analysis.verdict == "correct" else 0.5,
            polarity=polarity,
            detail=f"verdict={analysis.verdict}; error={analysis.error_type}; explanation={analysis.explanation_quality}",
            source_excerpt=content[:500],
        )
        if analysis.misconception:
            await self.evidence.add(
                user_id=session.user_id,
                knowledge_point_id=session.knowledge_point_id,
                session_id=session.id,
                evaluation_id=evaluation.id,
                evidence_type="misconception",
                weight=1.0,
                polarity="negative",
                detail=analysis.misconception,
                source_excerpt=content[:500],
            )
        if qtype == "transfer" and analysis.verdict == "correct" and hint_count == 0:
            await self.evidence.add(
                user_id=session.user_id,
                knowledge_point_id=session.knowledge_point_id,
                session_id=session.id,
                evaluation_id=evaluation.id,
                evidence_type="transfer_correct",
                weight=1.0,
                polarity="positive",
                detail="独立通过迁移题",
                source_excerpt=content[:500],
            )

        # ---- 4. update session counters --------------------------------
        session.questions_answered = (session.questions_answered or 0) + 1
        if analysis.verdict == "correct":
            session.correct_count = (session.correct_count or 0) + 1
            session.consecutive_errors = 0
        elif analysis.verdict in {"incorrect"}:
            session.consecutive_errors = (session.consecutive_errors or 0) + 1
        await self.db.flush()

        # ---- 5. mastery recompute --------------------------------------
        estimate = await self.mastery_service.recompute(
            user_id=session.user_id,
            kp_id=session.knowledge_point_id,
            session_id=session.id,
            evaluation_id=evaluation.id,
            current_dimensions=analysis.dimensions,
        )
        mastery_row = await self.mastery_repo.get(session.user_id, session.knowledge_point_id)
        state["mastery_score"] = estimate.score
        if qtype == "transfer" and analysis.verdict == "correct" and hint_count == 0:
            state["transfer_passed"] = True
        state["goal_met"] = bool(state.get("goal_met")) or estimate.score >= 80

        # ---- 6. teaching decision --------------------------------------
        sdict = {
            "consecutive_errors": session.consecutive_errors,
            "hint_level": session.hint_level_used,
            "hint_count": hint_count,
            "mastery_score": estimate.score,
            "transfer_passed": bool(state.get("transfer_passed", False)),
            "questions_answered": session.questions_answered,
            "difficulty": difficulty,
            "goal_met": bool(state.get("goal_met", False)),
        }
        decision: TeachingDecision
        # Teaching strategy is chosen by the LLM from the analysis + learning state;
        # the rule engine only supplies the sanity baseline for validation.
        decision = await decide_strategy_node(
            analysis=analysis,
            consecutive_errors=session.consecutive_errors,
            hint_level=session.hint_level_used,
            hint_count=hint_count,
            mastery_score=estimate.score,
            transfer_passed=sdict["transfer_passed"],
            questions_answered=session.questions_answered,
            difficulty=difficulty,
            session_goal_met=sdict["goal_met"],
            provider=provider,
            use_llm=True,
        )

        # ---- 7. produce reply + next question ---------------------------
        reply_msg, next_msg, finished = await self._produce_reply(
            session=session,
            kp=kp,
            context_text=await self._context_text(session),
            analysis=analysis,
            decision=decision,
            current_q=current_q,
            hint_count=hint_count,
            hint_level=hint_level,
            state=state,
            provider=provider,
            last_answer=content,
        )

        # ---- 8. persist session state ----------------------------------
        session.state_json = state
        if finished:
            from app.core.timeutil import now_utc, seconds_between

            session.status = "completed"
            session.ended_at = now_utc()
            session.duration_seconds = seconds_between(session.started_at, session.ended_at)
            state["current_question"] = None
        await self.db.flush()

        report = None
        if finished:
            report = await ReportService(self.db).generate_session_report(session)

        return {
            "evaluation": evaluation,
            "decision": decision,
            "reply": reply_msg,
            "question": next_msg,
            "session": session,
            "mastery": mastery_row,
            "report": report,
        }

    def _rule_kwargs(self, sdict: dict, analysis: AnalyzedAnswer) -> dict:
        return {
            "verdict": analysis.verdict,
            "error_type": analysis.error_type,
            "explanation_quality": analysis.explanation_quality,
            "hint_count": sdict["hint_count"],
            "hint_level": sdict["hint_level"],
            "consecutive_errors": sdict["consecutive_errors"],
            "mastery_score": sdict["mastery_score"],
            "transfer_passed": sdict["transfer_passed"],
            "questions_answered": sdict["questions_answered"],
            "current_difficulty": sdict["difficulty"],
            "session_goal_met": sdict["goal_met"],
        }

    async def _ctx_light(self, session: LearningSession, kp_id: str) -> TutorContext:
        ctx, _ = await self._context(session)
        return ctx

    async def _context_text(self, session: LearningSession) -> str:
        ctx, _ = await self._context(session)
        return build_tutor_context_text(ctx)

    # ------------------------------------------------------------------
    # RAG 2.0 retrieval (never fabricates: failure -> explicit empty material)
    # ------------------------------------------------------------------
    async def _retrieve_for_session(
        self,
        session: LearningSession,
        query: str,
        *,
        force: bool = False,
    ) -> tuple[RetrievalOutcome | None, str]:
        """Retrieve relevant chunks from the user's own documents for this turn.

        Returns (outcome, retrieval_block). Never raises and never falls back to
        keyword search: on embedding failure the outcome is marked not-ok and
        the block is empty with an explicit note, so the tutor continues
        without pretending to have sources.
        """
        q = (query or "").strip()
        if not q:
            return None, ""
        try:
            outcome = await self.retrieval.search(
                user_id=session.user_id,
                query=q,
                course_id=session.course_id,
                knowledge_point_id=session.knowledge_point_id,
                include_personal=True,
            )
        except Exception as exc:  # defensive: retrieval must not break teaching
            outcome = RetrievalOutcome(query=q, ok=False, error_kind="embedding_failed", error_message=str(exc))
        if not outcome.ok or not outcome.results:
            return outcome, ""
        return outcome, build_retrieval_block(outcome.results)

    def _query_for_turn(
        self,
        *,
        session: LearningSession,
        kp_title: str | None,
        content: str,
        current_q: dict | None = None,
    ) -> str:
        parts: list[str] = []
        if kp_title:
            parts.append(kp_title)
        if current_q and current_q.get("prompt"):
            parts.append(str(current_q.get("prompt"))[:200])
        if content:
            parts.append(str(content)[:500])
        return " ".join(p for p in parts if p).strip()[:800]

    def _citations_from_outcome(
        self,
        outcome: RetrievalOutcome | None,
        retrieved: list,
    ) -> dict:
        """meta fragment for the assistant message: only verified citations."""
        if outcome is None:
            return {}
        if not outcome.ok:
            return {
                "retrieval": {
                    "ok": False,
                    "error_kind": outcome.error_kind,
                    "message": outcome.error_message or "本轮未检索到资料",
                },
                "citations": [],
            }
        cites = validate_sources(outcome.citations, retrieved) if retrieved else []
        retrieval_meta: dict = {"ok": True, "count": len(retrieved), "message": outcome.message}
        if outcome.scopes:
            retrieval_meta["scopes"] = outcome.scopes
            retrieval_meta["scope_counts"] = outcome.scope_counts
        return {"retrieval": retrieval_meta, "citations": cites}

    async def _produce_reply(
        self,
        *,
        session: LearningSession,
        kp,
        context_text: str,
        analysis: AnalyzedAnswer,
        decision: TeachingDecision,
        current_q: dict,
        hint_count: int,
        hint_level: int,
        state: dict,
        provider: ModelProvider | None,
        last_answer: str | None = None,
        retrieval_block: str = "",
        retrieved: list | None = None,
        retrieval_outcome: RetrievalOutcome | None = None,
    ) -> tuple[Message | None, Message | None, bool]:
        """Create the tutor feedback message (always generated by the LLM) and the next question."""
        action = decision.next_action
        finished = action == "FINISH_SESSION"

        # RAG 2.0: retrieve the current user's own document chunks for this turn.
        # On failure the outcome is explicit (ok=False) and the block is empty —
        # the tutor continues teaching and NEVER fabricates citations.
        if retrieval_outcome is None and (last_answer or current_q.get("prompt")):
            query = self._query_for_turn(
                session=session,
                kp_title=getattr(kp, "title", None),
                content=last_answer or "",
                current_q=current_q,
            )
            retrieval_outcome, block = await self._retrieve_for_session(session, query)
            retrieval_block = block or ""
            retrieved = list(getattr(retrieval_outcome, "results", None) or []) if retrieval_outcome else []
        retrieved = retrieved or []

        # 1) hint / explanation text (LLM generates it; curated hint material is only
        #    passed as grounding context so the model can phrase a staged hint)
        hint_text = ""
        if action == "GIVE_HINT":
            level = max(1, min(4, decision.hint_level))
            hint_text = current_q.get(f"hint_l{min(max(level, 1), 3)}") or ""
            if analysis.no_attempt and analysis.staged_hint:
                hint_text = (hint_text + "\n" + analysis.staged_hint).strip() if hint_text else analysis.staged_hint
        if action == "EXPLAIN_CONCEPT":
            hint_text = await self._explanation_text(
                kp, context_text, current_q, provider, session, retrieval_block=retrieval_block
            )
            decision.hint_level = 4

        # 2) feedback message — MUST come from the LLM (raises on any API failure)
        feedback_content = await self._llm_feedback(
            provider=provider,
            session=session,
            context_text=context_text,
            analysis=analysis,
            decision=decision,
            hint_text=hint_text,
            last_answer=last_answer,
            retrieval_block=retrieval_block,
        )

        rag_meta = self._citations_from_outcome(retrieval_outcome, retrieved)
        reply_msg = await self.messages.add(
            session_id=session.id,
            user_id=session.user_id,
            role="assistant",
            content=feedback_content,
            message_type="explanation" if action == "EXPLAIN_CONCEPT" else "feedback",
            question_id=current_q.get("id"),
            hint_level=decision.hint_level if action in {"GIVE_HINT", "EXPLAIN_CONCEPT"} else hint_level,
            difficulty=current_q.get("difficulty") or session.current_difficulty,
            meta={
                "next_action": action,
                "reason": decision.reason,
                "error_type": analysis.error_type,
                "verdict": analysis.verdict,
                "hint_level": decision.hint_level,
                "dimensions": analysis.dimensions.as_dict(),
                **rag_meta,
            },
        )

        # 3) next question
        next_msg: Message | None = None
        if finished:
            state["current_question"] = None
            return reply_msg, None, True

        if action == "GIVE_HINT":
            # keep the same question, just raise hint level
            next_level = max(hint_level, decision.hint_level)
            session.hint_level_used = next_level
            session.hint_count = (session.hint_count or 0) + 1
            state["current_hint_level"] = next_level
            state["current_hint_count"] = hint_count + 1
            if analysis.no_attempt:
                # exploring/asking for help is NOT answer wrongness -> no error streak
                session.consecutive_errors = 0
            return reply_msg, None, False

        if action == "EXPLAIN_CONCEPT":
            if analysis.no_attempt:
                # Hint ceiling reached without any answer attempt: give the full
                # explanation and stay on the same question so the student can
                # now try it; reset the hint ladder so the next ask starts fresh.
                session.hint_level_used = 0
                state["current_hint_level"] = 0
                state["current_hint_count"] = 0
                return reply_msg, None, False
            next_msg = await self.ask_question(
                session, question_type="retest", difficulty=max(1, (current_q.get("difficulty") or 2) - 1)
            )
            return reply_msg, next_msg, False

        if action == "ASK_FOLLOWUP":
            next_msg = await self.ask_question(
                session,
                question_type="followup",
                difficulty=current_q.get("difficulty") or session.current_difficulty,
                hint_level=hint_level,
            )
            return reply_msg, next_msg, False

        if action == "LOWER_DIFFICULTY":
            session.current_difficulty = max(1, (current_q.get("difficulty") or 2) - 1)
            next_msg = await self.ask_question(session, question_type="concept", difficulty=session.current_difficulty)
            return reply_msg, next_msg, False

        if action == "RAISE_DIFFICULTY":
            session.current_difficulty = min(5, (current_q.get("difficulty") or 2) + 1)
            next_msg = await self.ask_question(
                session, question_type=decision.next_question_type or "principle", difficulty=session.current_difficulty
            )
            return reply_msg, next_msg, False

        if action == "KNOWLEDGE_TRANSFER":
            next_msg = await self.ask_question(
                session, question_type="transfer", difficulty=min(5, (current_q.get("difficulty") or 2))
            )
            return reply_msg, next_msg, False

        if action == "RETEST":
            next_msg = await self.ask_question(
                session, question_type="retest", difficulty=max(1, (current_q.get("difficulty") or 2) - 1)
            )
            return reply_msg, next_msg, False

        return reply_msg, None, False

    async def _llm_feedback(
        self,
        *,
        provider: ModelProvider,
        session: LearningSession,
        context_text: str,
        analysis: AnalyzedAnswer,
        decision: TeachingDecision,
        hint_text: str = "",
        last_answer: str | None = None,
        retrieval_block: str = "",
    ) -> str:
        decision_text = {
            "verdict": analysis.verdict,
            "error_type": analysis.error_type,
            "explanation_quality": analysis.explanation_quality,
            "misconception": analysis.misconception,
            "rationale": analysis.rationale,
            "next_action": decision.next_action,
            "reason": decision.reason,
            "hint_level": decision.hint_level,
            "no_attempt": analysis.no_attempt,
            "attempt_kind": analysis.attempt_kind,
        }
        extra = ""
        if hint_text:
            extra += f"\n本轮建议使用的提示/解释素材（请自然改写或补充，不要照搬）：\n{hint_text}"
        if last_answer:
            extra += f"\n学生本轮原话：{last_answer[:300]}"
        if analysis.no_attempt:
            extra += (
                "\n注意：学生这一轮没有给出实际作答（例如回复 'try'、请求提示或表示卡住）。"
                "不要把它当作答错，要针对学生的原话回应，并给出一个更具体的小提示或引导，仍然一次只问一个问题。"
            )
        if retrieval_block:
            extra += (
                "\n\n## 检索到的学习资料（本轮）\n"
                + retrieval_block
                + "\n\n请优先依据以上资料作答；引用资料时用 [编号] 标注，禁止编造资料中不存在的出处。"
            )
        else:
            extra += (
                "\n\n## 检索到的学习资料（本轮）\n（本轮未检索到资料：不要假装引用资料，也不要编造来源，"
                "按常规教学继续即可。）"
            )
        messages = [
            {
                "role": "system",
                "content": TEACHER_SYSTEM
                + "\n\n"
                + FOLLOWUP_SYSTEM.replace("{decision}", str(decision_text)).replace("{material}", context_text)
                + extra,
            },
            {"role": "user", "content": "请给出你的回应，只输出回应正文，尽量简洁（不超过 250 字），一次只问一个问题。"},
        ]
        result = await call_llm(
            provider,
            messages,
            purpose="feedback",
            on_result=lambda r: self._log_usage(user_id=session.user_id, session_id=session.id, purpose="feedback", result=r),
            max_tokens=600,
        )
        return result.content.strip()

    async def _explanation_text(
        self,
        kp,
        context_text: str,
        current_q: dict,
        provider: ModelProvider | None,
        session: LearningSession,
        *,
        retrieval_block: str = "",
    ) -> str:
        if provider is None:
            provider = await self._user_provider(session.user_id)
        if provider is None or not provider.configured:
            from app.core.errors import LLMNotConfiguredError

            raise LLMNotConfiguredError()
        kp_content = ""
        if kp.summary:
            kp_content += f"知识点简介：{kp.summary}\n"
        if kp.content:
            kp_content += f"教学材料：\n{kp.content[:1500]}\n"
        if current_q.get("reference"):
            kp_content += f"参考答案要点：{current_q['reference']}\n"
        retrieval_section = (
            "## 检索到的学习资料（本轮）\n" + retrieval_block
            if retrieval_block
            else "## 检索到的学习资料（本轮）\n（本轮未检索到资料：不要假装引用资料，也不要编造来源）"
        )
        messages = [
            {
                "role": "system",
                "content": TEACHER_SYSTEM + "\n\n" + context_text + "\n\n" + kp_content + "\n\n" + retrieval_section,
            },
            {
                "role": "user",
                "content": (
                    f"请完整、清晰地解释知识点《{kp.title}》的核心概念，结合题目：{current_q.get('prompt','')[:300]}。"
                    "解释后提出一个检验理解的问题。"
                ),
            },
        ]
        result = await call_llm(
            provider,
            messages,
            purpose="explain",
            on_result=lambda r: self._log_usage(user_id=session.user_id, session_id=session.id, purpose="explain", result=r),
            max_tokens=800,
        )
        return result.content.strip()

    # ------------------------------------------------------------------
    # regenerate / hint / finish
    # ------------------------------------------------------------------
    async def regenerate_last(self, session: LearningSession, provider: ModelProvider | None = None) -> Message:
        """Re-produce the last assistant message with the LLM (never a fixed template)."""
        if provider is None:
            provider = await self._user_provider(session.user_id)
        if provider is None or not provider.configured:
            from app.core.errors import LLMNotConfiguredError

            raise LLMNotConfiguredError()
        msgs = await self.messages.list_for_session(session.id)
        last_assistant = next((m for m in reversed(msgs) if m.role == "assistant"), None)
        if last_assistant is None:
            raise ValidationError("没有可重新生成的回复")
        state = dict(session.state_json or {})
        current_q = state.get("current_question") or {}
        if not current_q:
            return await self.ask_question(session, provider=provider)
        last_meta = last_assistant.meta or {}
        action = last_meta.get("next_action", "ASK_FOLLOWUP")
        verdict = last_meta.get("verdict", "partial")
        explanation_quality = int(last_meta.get("explanation_quality", 0) or 0)
        analysis = AnalyzedAnswer(
            verdict=verdict,
            error_type=last_meta.get("error_type"),
            explanation_quality=explanation_quality,
            dimensions=analysis_dims_from(last_meta.get("dimensions")),
            is_independent=True,
            misconception=last_meta.get("misconception"),
            rationale=last_meta.get("reason") or "regenerated",
            key_points_missing=[],
            key_points_hit=[],
        )
        decision = TeachingDecision(
            next_action=action,
            reason="重新生成回复",
            hint_level=int(last_meta.get("hint_level", 0) or 0),
            difficulty=current_q.get("difficulty") or 2,
        )
        context_text = await self._context_text(session)
        kp = (
            await self.courses.get_knowledge_point(session.knowledge_point_id)
            if session.knowledge_point_id
            else None
        )
        last_user = next((m for m in reversed(msgs) if m.role == "user"), None)
        query = self._query_for_turn(
            session=session,
            kp_title=getattr(kp, "title", None),
            content=last_user.content if last_user else "",
            current_q=current_q,
        )
        retrieval_outcome, retrieval_block = await self._retrieve_for_session(session, query)
        retrieved = list(getattr(retrieval_outcome, "results", None) or []) if retrieval_outcome else []
        hint_text = ""
        if action == "EXPLAIN_CONCEPT":
            hint_text = await self._explanation_text(
                kp, context_text, current_q, provider, session, retrieval_block=retrieval_block
            )
        elif action == "GIVE_HINT":
            level = max(1, min(3, int(last_meta.get("hint_level", 0) or 1)))
            hint_text = current_q.get(f"hint_l{level}") or ""
        content = await self._llm_feedback(
            provider=provider,
            session=session,
            context_text=context_text,
            analysis=analysis,
            decision=decision,
            hint_text=hint_text,
            retrieval_block=retrieval_block,
        )
        rag_meta = self._citations_from_outcome(retrieval_outcome, retrieved)
        return await self.messages.add(
            session_id=session.id,
            user_id=session.user_id,
            role="assistant",
            content=content,
            message_type="explanation" if action == "EXPLAIN_CONCEPT" else "feedback",
            question_id=current_q.get("id"),
            hint_level=int(last_meta.get("hint_level", 0) or 0),
            meta={**last_meta, "regenerated": True, **rag_meta},
        )

    async def request_hint(
        self,
        session: LearningSession,
        level: int | None = None,
        provider: ModelProvider | None = None,
    ) -> Message:
        if provider is None:
            provider = await self._user_provider(session.user_id)
        if provider is None or not provider.configured:
            from app.core.errors import LLMNotConfiguredError

            raise LLMNotConfiguredError()
        state = dict(session.state_json or {})
        current_q = state.get("current_question")
        if not current_q:
            raise ValidationError("当前没有正在作答的题目")
        current_level = int(state.get("current_hint_level", 0))
        next_level = min(4, level if level is not None else current_level + 1)
        hint_material = current_q.get(f"hint_l{min(next_level, 3)}") or current_q.get("hint_l1") or ""
        context_text = await self._context_text(session)
        kp = (
            await self.courses.get_knowledge_point(session.knowledge_point_id)
            if session.knowledge_point_id
            else None
        )
        query = self._query_for_turn(
            session=session,
            kp_title=getattr(kp, "title", None),
            content=current_q.get("prompt", ""),
            current_q=current_q,
        )
        retrieval_outcome, retrieval_block = await self._retrieve_for_session(session, query)
        retrieved = list(getattr(retrieval_outcome, "results", None) or []) if retrieval_outcome else []
        retrieval_section = (
            "\n\n## 检索到的学习资料（本轮）\n" + retrieval_block
            if retrieval_block
            else "\n\n## 检索到的学习资料（本轮）\n（本轮未检索到资料：不要假装引用资料，也不要编造来源）"
        )
        messages = [
            {"role": "system", "content": TEACHER_SYSTEM + "\n\n" + context_text + retrieval_section},
            {
                "role": "user",
                "content": (
                    f"当前题目：{current_q.get('prompt', '')[:400]}\n"
                    f"学生请求第 {next_level} 级提示。\n"
                    + (f"可参考的提示素材（可改写，不要一次给出答案）：{hint_material}\n" if hint_material else "")
                    + "请用中文给出一个循序渐进、不直接揭示完整答案的提示，一次只引导一步。"
                ),
            },
        ]
        result = await call_llm(
            provider,
            messages,
            purpose="hint",
            on_result=lambda r: self._log_usage(user_id=session.user_id, session_id=session.id, purpose="hint", result=r),
            max_tokens=300,
        )
        hint = result.content.strip()
        msg = await self.messages.add(
            session_id=session.id,
            user_id=session.user_id,
            role="assistant",
            content=hint,
            message_type="hint",
            question_id=current_q.get("id"),
            hint_level=next_level,
            meta={"hint_level": next_level, **self._citations_from_outcome(retrieval_outcome, retrieved)},
        )
        state["current_hint_level"] = next_level
        state["current_hint_count"] = int(state.get("current_hint_count", 0)) + 1
        session.state_json = state
        session.hint_level_used = max(session.hint_level_used, next_level)
        session.hint_count = (session.hint_count or 0) + 1
        await self.db.flush()
        return msg

    async def finish(self, session: LearningSession) -> LearningReport:
        if session.status == "active":
            from app.core.timeutil import now_utc, seconds_between

            session.ended_at = now_utc()
            session.duration_seconds = seconds_between(session.started_at, session.ended_at)
            session.status = "completed"
            await self.db.flush()
        return await ReportService(self.db).generate_session_report(session)


def analysis_dims_from(data: dict | None):
    from app.evaluators.dimensions import DimensionResult

    if not data:
        return DimensionResult()
    return DimensionResult(**{k: float(data.get(k, 0) or 0) for k in ("concept", "principle", "code", "application", "transfer")})


__all__ = ["TutorService", "fallback_decision"]
