from __future__ import annotations

from app.evaluators.answer import analyze_answer
from app.evaluators.dimensions import DimensionResult, score_dimensions
from app.evaluators.mastery import evaluate_mastery
from app.strategies.decision import TeachingDecision, fallback_decision
from app.strategies.rules import decide_next_step, validate_llm_decision


def test_dimensions_correct_needs_explanation_for_high_level():
    d = score_dimensions(
        question_type="concept", verdict="correct", error_type=None,
        explanation_quality=3, hint_count=0, difficulty=3, independence=True,
    )
    assert d.concept >= 3
    assert d.principle >= 3
    assert d.transfer == 0


def test_dimensions_capped_when_hinted():
    d = score_dimensions(
        question_type="concept", verdict="correct", error_type=None,
        explanation_quality=3, hint_count=2, difficulty=3, independence=False,
    )
    assert d.concept <= 2.0


def test_mastery_not_mastered_from_single_answer():
    d = DimensionResult(concept=3, principle=3, code=1.5, application=2, transfer=0)
    est = evaluate_mastery(
        current_dimensions=d, dimension_history=[d], overall_verdicts=["correct"],
        current_verdict="correct", current_difficulty=2, hint_count=0,
        explanation_quality=3, is_independent=True, transfer_evidence=False,
    )
    assert 0 <= est.score <= 100
    assert est.score < 80  # single answer cannot reach mastered
    assert est.dimensions["transfer"] <= 3.0


def test_mastery_requires_transfer_evidence_for_mastered_level():
    d = DimensionResult(concept=4, principle=4, code=4, application=4, transfer=4)
    base = dict(
        current_dimensions=d, dimension_history=[d, d, d], overall_verdicts=["correct"] * 3,
        current_verdict="correct", current_difficulty=5, hint_count=0,
        explanation_quality=3, is_independent=True, prior_score=0,
    )
    with_transfer = evaluate_mastery(**base, transfer_evidence=True)
    without_transfer = evaluate_mastery(**base, transfer_evidence=False)
    assert with_transfer.score >= without_transfer.score


def test_rule_analysis_correct_with_reason():
    a = analyze_answer(
        question="Python 中 a=[1,2,3]，b=a，b.append(4) 后 a 是什么？为什么？",
        question_type="concept",
        reference_answer="输出 [1,2,3,4]，因为 a 和 b 指向同一个列表对象，append 就地修改对象。",
        rubric="", common_misconception="认为 b=a 会复制列表",
        difficulty=2, answer="输出 [1, 2, 3, 4]。因为 b 和 a 指向同一个列表对象，修改列表本身会影响 a。",
        hint_count=0, hint_level=0, independence=True,
    )
    assert a.verdict == "correct"
    assert a.error_type is None
    assert a.explanation_quality >= 2


def test_rule_analysis_partial_partially_missing():
    a = analyze_answer(
        question="说明 Python 中变量名与对象的关系",
        question_type="concept",
        reference_answer="变量名指向对象，赋值将名字绑定到对象，变量不是装值的盒子",
        rubric="", common_misconception="",
        difficulty=2, answer="变量名指向对象。",
        hint_count=0, hint_level=0, independence=True,
    )
    assert a.verdict == "partial"


def test_rule_analysis_wrong_detects_misconception():
    a = analyze_answer(
        question="Python 中 b=a 后 append 会影响 a 吗？",
        question_type="concept",
        reference_answer="会，因为 a 与 b 指向同一个列表对象。",
        rubric="", common_misconception="认为 b=a 会复制列表",
        difficulty=2, answer="不会，函数里面修改的是局部变量。",
        hint_count=0, hint_level=0, independence=True,
    )
    assert a.verdict in {"incorrect", "partial"}
    assert a.error_type is not None


def test_rule_analysis_off_topic():
    a = analyze_answer(
        question="解释 Python 函数参数传递机制",
        question_type="concept",
        reference_answer="对象引用传递",
        rubric="", common_misconception="",
        difficulty=2, answer="qqqq",
        hint_count=0, hint_level=0, independence=True,
    )
    assert a.verdict == "off_topic"


def test_strategy_rules_followup_when_correct_without_reason():
    d = decide_next_step(
        verdict="correct", error_type=None, explanation_quality=0, hint_count=0,
        hint_level=0, consecutive_errors=0, mastery_score=40, transfer_passed=False,
        questions_answered=1, current_difficulty=2, session_goal_met=False,
    )
    assert d.next_action == "ASK_FOLLOWUP"


def test_strategy_rules_hint_on_error():
    d = decide_next_step(
        verdict="incorrect", error_type="concept", explanation_quality=0, hint_count=0,
        hint_level=0, consecutive_errors=1, mastery_score=20, transfer_passed=False,
        questions_answered=1, current_difficulty=2, session_goal_met=False,
    )
    assert d.next_action == "GIVE_HINT"
    assert d.hint_level == 1


def test_strategy_rules_explain_after_repeated_errors():
    d = decide_next_step(
        verdict="incorrect", error_type="concept", explanation_quality=0, hint_count=3,
        hint_level=3, consecutive_errors=4, mastery_score=20, transfer_passed=False,
        questions_answered=4, current_difficulty=2, session_goal_met=False,
    )
    assert d.next_action == "EXPLAIN_CONCEPT"
    assert d.hint_level == 4


def test_strategy_rules_finish_when_mastered():
    d = decide_next_step(
        verdict="correct", error_type=None, explanation_quality=3, hint_count=0,
        hint_level=0, consecutive_errors=0, mastery_score=90, transfer_passed=True,
        questions_answered=4, current_difficulty=3, session_goal_met=True,
    )
    assert d.next_action == "FINISH_SESSION"


def test_invalid_llm_decision_cannot_finish_early():
    rule = decide_next_step(
        verdict="incorrect", error_type="concept", explanation_quality=0, hint_count=0,
        hint_level=0, consecutive_errors=1, mastery_score=10, transfer_passed=False,
        questions_answered=1, current_difficulty=3, session_goal_met=False,
    )
    llm = TeachingDecision(next_action="FINISH_SESSION", reason="bad", difficulty=3)
    validated = validate_llm_decision(llm, rule)
    assert validated.next_action == rule.next_action


def test_fallback_decision_is_valid():
    assert fallback_decision().next_action == "ASK_FOLLOWUP"


# ---------------------------------------------------------------------------
# Non-attempt (meta-dialogue) handling without an LLM
# ---------------------------------------------------------------------------
def _ask(answer: str, *, hint_level: int = 0, hint_count: int = 0):
    return analyze_answer(
        question="Python 中 a = [1, 2, 3] 和 b = a 之后，执行 b.append(4)，打印 a 会得到什么？为什么？",
        question_type="concept",
        reference_answer="输出 [1, 2, 3, 4]。因为 a 和 b 指向同一个列表对象，append 修改的是对象本身。",
        rubric="", common_misconception="认为 b = a 会复制一份列表",
        difficulty=2, answer=answer,
        hint_count=hint_count, hint_level=hint_level, independence=hint_count == 0,
    )


def test_try_is_not_an_answer_attempt():
    a = _ask("try")
    assert a.verdict == "no_attempt"
    assert a.no_attempt is True
    assert a.attempt_kind == "attempt"
    assert a.evaluator == "rule"


def test_stuck_and_hint_requests_are_meta_dialogue():
    assert _ask("不会").attempt_kind == "stuck"
    assert _ask("我没思路").attempt_kind == "stuck"
    assert _ask("给点提示").attempt_kind == "hint"
    assert _ask("直接告诉我答案吧").attempt_kind == "answer"


def test_definite_claim_with_reason_is_still_scored():
    a = _ask("不会，因为 b = a 只是把 b 指向 a 的副本，所以修改 b 不会影响 a。")
    assert a.no_attempt is False
    assert a.verdict in {"incorrect", "partial"}


def test_staged_hint_changes_with_level():
    h1 = _ask("try", hint_level=0, hint_count=0).staged_hint
    h2 = _ask("try", hint_level=1, hint_count=1).staged_hint
    h3 = _ask("try", hint_level=2, hint_count=2).staged_hint
    assert h1 and h2 and h3
    assert len({h1, h2, h3}) == 3  # never the same fixed sentence


def test_no_attempt_strategy_gives_next_hint_level():
    d = decide_next_step(
        verdict="no_attempt", error_type=None, explanation_quality=0, hint_count=0,
        hint_level=0, consecutive_errors=0, mastery_score=0, transfer_passed=False,
        questions_answered=0, current_difficulty=2, session_goal_met=False,
    )
    assert d.next_action == "GIVE_HINT"
    assert d.hint_level == 1

    d2 = decide_next_step(
        verdict="no_attempt", error_type=None, explanation_quality=0, hint_count=3,
        hint_level=3, consecutive_errors=0, mastery_score=0, transfer_passed=False,
        questions_answered=0, current_difficulty=2, session_goal_met=False,
    )
    assert d2.next_action == "EXPLAIN_CONCEPT"


def test_rule_reply_for_try_quotes_student_and_uses_staged_hint():
    from app.agents.workflow import rule_based_reply
    from app.strategies.decision import TeachingDecision

    a = _ask("try")
    d = TeachingDecision(next_action="GIVE_HINT", reason="x", hint_level=1, difficulty=2, confidence=0.8)
    reply = rule_based_reply(
        d, a, kp_title="变量与对象的关系",
        question_prompt="Python 中 a = [1, 2, 3] 和 b = a 之后，执行 b.append(4)，打印 a 会得到什么？为什么？",
        student_answer="try",
        hint_text=a.staged_hint,
    )
    assert "try" in reply
    assert a.staged_hint in reply
    assert "按照这个思路再想想" not in reply  # the old fixed script must not appear
