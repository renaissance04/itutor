from __future__ import annotations

from app.strategies.decision import TeachingDecision


def decide_next_step(
    *,
    verdict: str,
    error_type: str | None,
    explanation_quality: int,
    hint_count: int,
    hint_level: int,
    consecutive_errors: int,
    mastery_score: float,
    transfer_passed: bool,
    questions_answered: int,
    current_difficulty: int,
    session_goal_met: bool,
    time_since_hint: int = 0,
) -> TeachingDecision:
    """Deterministic teaching-strategy rules.

    The LLM may propose a decision, but these rules bound it so that a broken
    model response can never stall the learning loop.
    """
    diff = max(1, min(5, current_difficulty))

    # --- Mastery reached: move to transfer or finish ---
    if mastery_score >= 85 and transfer_passed and questions_answered >= 2:
        return TeachingDecision(
            next_action="FINISH_SESSION",
            reason="已达标且完成迁移测试，可以结束本次学习",
            hint_level=0,
            next_question_type="transfer",
            difficulty=diff,
            confidence=0.9,
        )
    if mastery_score >= 85 and transfer_passed:
        return TeachingDecision(
            next_action="KNOWLEDGE_TRANSFER",
            reason="掌握度较高，进入知识迁移检验",
            hint_level=0,
            next_question_type="transfer",
            difficulty=min(5, diff + 1),
            confidence=0.85,
        )

    # --- Correct answer ---
    if verdict == "correct":
        if explanation_quality <= 1:
            return TeachingDecision(
                next_action="ASK_FOLLOWUP",
                reason="答案正确但缺少解释依据，追问原因以确认理解",
                hint_level=0,
                next_question_type="followup",
                difficulty=diff,
                confidence=0.8,
            )
        if mastery_score >= 70 and transfer_passed:
            return TeachingDecision(
                next_action="KNOWLEDGE_TRANSFER",
                reason="解释充分且掌握良好，尝试迁移到新场景",
                hint_level=0,
                next_question_type="transfer",
                difficulty=min(5, diff + 1),
                confidence=0.85,
            )
        return TeachingDecision(
            next_action="RAISE_DIFFICULTY",
            reason="回答正确且解释充分，适当提高难度",
            hint_level=0,
            next_question_type="application" if diff >= 3 else "principle",
            difficulty=min(5, diff + 1),
            confidence=0.8,
        )

    # --- Partial answer ---
    if verdict == "partial":
        return TeachingDecision(
            next_action="ASK_FOLLOWUP",
            reason="回答不完整，先追问缺失部分而不是直接判定错误",
            hint_level=min(1, max(0, hint_level)),
            next_question_type="followup",
            difficulty=diff,
            confidence=0.75,
        )

    # --- Not an answer attempt (no scoring) ---
    if verdict == "no_attempt":
        # Stuck / asking for hints / exploring: escalate hints gently and use the
        # next concrete hint (from the question bank, or a staged generic hint).
        if hint_level >= 3 or hint_count >= 3:
            return TeachingDecision(
                next_action="EXPLAIN_CONCEPT",
                reason="学生多次表示困惑/请求提示，给出完整概念解释，再给一道简单的检验题",
                hint_level=4,
                next_question_type="retest",
                difficulty=max(1, diff - 1),
                confidence=0.85,
            )
        return TeachingDecision(
            next_action="GIVE_HINT",
            reason="学生尚未给出答案尝试（探索/求助/表达困惑），给出更具体的下一步提示",
            hint_level=min(3, max(1, hint_level + 1)),
            next_question_type="followup",
            difficulty=diff,
            confidence=0.8,
        )

    # --- Off-topic ---
    if verdict == "off_topic":
        return TeachingDecision(
            next_action="GIVE_HINT",
            reason="回答偏离当前问题，给出方向提示并重新聚焦",
            hint_level=1,
            next_question_type="followup",
            difficulty=diff,
            confidence=0.7,
        )

    # --- Incorrect answer ---
    if consecutive_errors >= 3:
        if hint_level >= 4 or consecutive_errors >= 4:
            return TeachingDecision(
                next_action="EXPLAIN_CONCEPT",
                reason="连续多轮未理解，转为完整概念解释，并在解释后重新检查",
                hint_level=4,
                next_question_type="retest",
                difficulty=max(1, diff - 1),
                confidence=0.9,
            )
        return TeachingDecision(
            next_action="GIVE_HINT",
            reason="连续答错，按等级逐步增加提示",
            hint_level=min(4, max(2, hint_level + 1)),
            next_question_type="followup",
            difficulty=diff,
            confidence=0.85,
        )

    if error_type in {"concept", "principle"} and hint_count >= 1:
        return TeachingDecision(
            next_action="GIVE_HINT",
            reason="概念/原理性错误且已有一次提示，给出更具体的提示",
            hint_level=min(4, max(2, hint_level + 1)),
            next_question_type="followup",
            difficulty=diff,
            confidence=0.8,
        )

    if error_type == "application" and diff >= 3:
        return TeachingDecision(
            next_action="LOWER_DIFFICULTY",
            reason="应用题反复出错，先降低难度巩固基础",
            hint_level=1,
            next_question_type="concept",
            difficulty=max(1, diff - 1),
            confidence=0.8,
        )

    if hint_level >= 3:
        return TeachingDecision(
            next_action="EXPLAIN_CONCEPT",
            reason="提示已达到较高级别，改为完整解释并在之后检查理解",
            hint_level=4,
            next_question_type="retest",
            difficulty=max(1, diff - 1),
            confidence=0.85,
        )

    return TeachingDecision(
        next_action="GIVE_HINT",
        reason="回答错误，给出方向性提示引导学生自己发现原因",
        hint_level=min(4, max(1, hint_level + 1)),
        next_question_type="followup",
        difficulty=diff,
        confidence=0.8,
    )


def validate_llm_decision(llm: TeachingDecision, rule: TeachingDecision) -> TeachingDecision:
    """Guard LLM decisions against unsafe jumps.

    The LLM is allowed to refine the rule-based decision, but it cannot
    contradict hard constraints (e.g. finish the session while failing).
    """
    if rule.next_action == "EXPLAIN_CONCEPT" and llm.next_action not in {
        "EXPLAIN_CONCEPT",
        "GIVE_HINT",
        "LOWER_DIFFICULTY",
        "RETEST",
    }:
        return rule
    if rule.next_action == "FINISH_SESSION":
        return rule
    if llm.next_action == "FINISH_SESSION" and rule.next_action != "FINISH_SESSION":
        return rule
    # Keep hint levels monotonic-ish and within 0..4
    llm.hint_level = max(0, min(4, llm.hint_level))
    llm.difficulty = max(1, min(5, llm.difficulty))
    return llm
