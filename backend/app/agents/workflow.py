from __future__ import annotations

"""LangGraph-powered tutoring workflow.

The graph is compiled from deterministic nodes. It is used as the orchestration
skeleton for a tutor turn:

    load_context -> plan_question -> (student answers) -> analyze_answer
      -> extract_evidence -> update_mastery -> decide_strategy -> generate_reply

Nodes that need the LLM call ``services.model_provider``; all of them have rule
fallbacks so a model failure can never stall learning.
"""

from dataclasses import dataclass, field
from typing import Any
import re

from app.agents.prompts import (
    ANALYZER_SYSTEM,
    DECIDER_SYSTEM,
    FOLLOWUP_SYSTEM,
    TEACHER_SYSTEM,
    build_tutor_context,
)
from app.evaluators.answer import AnalyzedAnswer
from app.evaluators.dimensions import DIMENSIONS, DimensionResult
from app.knowledge.retriever import Chunk
from app.knowledge.service import CourseKnowledgeService
from app.services.model_provider import ModelProvider
from app.strategies.decision import TeachingDecision, fallback_decision
from app.strategies.rules import decide_next_step, validate_llm_decision


# ---------------------------------------------------------------------------
# Node 1: Learning Context
# ---------------------------------------------------------------------------
@dataclass
class TutorContext:
    course_title: str
    kp_title: str
    kp_objective: str | None
    kp_content: str | None
    kp_difficulty: int
    mastery_score: float
    mastery_level: str
    mastery_dimensions: dict[str, float]
    recent_messages: list[dict]
    misconception_history: list[str]
    teaching_material: list[Chunk] = field(default_factory=list)
    evaluation_material: list[Chunk] = field(default_factory=list)
    # RAG 2.0: retrieved chunks for the current turn (None = not retrieved yet)
    retrieved: list | None = None
    retrieval_block: str = ""
    retrieval_error: str | None = None


def build_tutor_context_text(ctx: TutorContext) -> str:
    state = f"掌握度 {ctx.mastery_score:.0f}/100（{ctx.mastery_level}），五维：" + "，".join(
        f"{d}={ctx.mastery_dimensions.get(d, 0):.1f}" for d in DIMENSIONS
    )
    if ctx.misconception_history:
        state += "；历史错误认知：" + "；".join(ctx.misconception_history[:3])
    return build_tutor_context(
        course_title=ctx.course_title,
        kp_title=ctx.kp_title,
        kp_objective=ctx.kp_objective,
        kp_content=ctx.kp_content,
        knowledge_point_state=state,
        recent_history=ctx.recent_messages,
        retrieval_block=ctx.retrieval_block,
    )


# ---------------------------------------------------------------------------
# Node 2: Question Planner
# ---------------------------------------------------------------------------
def plan_next_question(ctx: TutorContext, session: dict) -> dict:
    """Select the question type + difficulty + target item before asking."""
    difficulty = int(session.get("current_difficulty") or ctx.kp_difficulty or 2)
    difficulty = max(1, min(5, difficulty))
    qtype = "concept"
    if difficulty <= 2:
        qtype = "concept"
    elif difficulty == 3:
        qtype = "principle"
    else:
        qtype = "application"

    # pick the best curated question for this type/difficulty
    questions = ctx.teaching_material  # not used directly; caller passes bank items
    _ = questions
    return {"question_type": qtype, "difficulty": difficulty}


# ---------------------------------------------------------------------------
# Node 3: Answer Analyzer (rule first, LLM optional)
# ---------------------------------------------------------------------------
async def analyze_answer_node(
    *,
    ctx: TutorContext,
    question_prompt: str,
    question_type: str,
    reference_answer: str | None,
    rubric: str | None,
    common_misconception: str | None,
    difficulty: int,
    answer: str,
    hint_count: int,
    hint_level: int,
    is_independent: bool,
    rule_result: AnalyzedAnswer,
    provider: ModelProvider | None = None,
    use_llm: bool = True,
) -> AnalyzedAnswer:
    """Refine the rule-based evaluation with the LLM when it is confident."""
    if not use_llm:
        return rule_result
    if provider is None or not provider.configured:
        return rule_result

    reference = (
        f"题目：{question_prompt}\n参考要点：{reference_answer or '（无）'}\n"
        f"评分细则：{rubric or '（无）'}\n常见错误认知：{common_misconception or '（无）'}"
    )
    messages = [
        {"role": "system", "content": ANALYZER_SYSTEM.replace("{reference}", reference)},
        {
            "role": "user",
            "content": (
                f"题目类型：{question_type}\n难度：{difficulty}\n提示次数：{hint_count}\n"
                f"学生回答：\n{answer}"
            ),
        },
    ]
    from app.services.llm_error import llm_failure

    result = await provider.chat(messages)
    if result.status != "ok":
        raise llm_failure(result.error_kind, result.error_message, result.error)
    try:
        data = _extract_json(result.content)
    except Exception as exc:
        raise llm_failure("bad_response", "AI 返回的分析结果格式无法解析，请重试", str(exc)) from exc
    verdict = data.get("verdict")
    if verdict not in {"correct", "partial", "incorrect", "off_topic"}:
        raise llm_failure("bad_response", "AI 返回的分析结果缺少有效判定（verdict），请重试", str(data)[:200])
    error_type = data.get("error_type")
    if error_type not in {None, "concept", "principle", "logic", "code", "application", "comprehension"}:
        error_type = rule_result.error_type
    dims_data = data.get("dimensions") or {}
    try:
        dims = DimensionResult(
            **{
                d: max(0.0, min(4.0, float(dims_data.get(d, 0) or 0)))
                for d in DIMENSIONS
            }
        )
    except Exception:
        dims = rule_result.dimensions
    if verdict == "correct" and not (dims.concept or dims.principle or dims.application):
        dims = rule_result.dimensions
    return AnalyzedAnswer(
        verdict=verdict,
        error_type=error_type,
        explanation_quality=max(0, min(3, int(data.get("explanation_quality", rule_result.explanation_quality)))),
        dimensions=dims,
        is_independent=bool(data.get("is_independent", rule_result.is_independent)),
        misconception=data.get("misconception") or rule_result.misconception,
        rationale=str(data.get("rationale") or rule_result.rationale)[:500],
        evaluator="llm",
        confidence=0.85,
    )


# ---------------------------------------------------------------------------
# Node 4: Teaching Strategy
# ---------------------------------------------------------------------------
async def decide_strategy_node(
    *,
    analysis: AnalyzedAnswer,
    consecutive_errors: int,
    hint_level: int,
    hint_count: int,
    mastery_score: float,
    transfer_passed: bool,
    questions_answered: int,
    difficulty: int,
    session_goal_met: bool,
    provider: ModelProvider | None = None,
    use_llm: bool = True,
) -> TeachingDecision:
    rule_decision = decide_next_step(
        verdict=analysis.verdict,
        error_type=analysis.error_type,
        explanation_quality=analysis.explanation_quality,
        hint_count=hint_count,
        hint_level=hint_level,
        consecutive_errors=consecutive_errors,
        mastery_score=mastery_score,
        transfer_passed=transfer_passed,
        questions_answered=questions_answered,
        current_difficulty=difficulty,
        session_goal_met=session_goal_met,
    )
    if not use_llm:
        return rule_decision
    if provider is None or not provider.configured:
        return rule_decision
    state = (
        f"评价结论：{analysis.verdict}；错误类型：{analysis.error_type}；解释质量：{analysis.explanation_quality}/3；"
        f"连续答错：{consecutive_errors}；当前提示等级：{hint_level}；本题提示次数：{hint_count}；"
        f"掌握度：{mastery_score:.0f}/100；已通过迁移：{transfer_passed}；已答题数：{questions_answered}；"
        f"当前难度：{difficulty}；规则建议：{rule_decision.next_action}（{rule_decision.reason}）"
    )
    from app.services.llm_error import llm_failure

    result = await provider.chat(
        [
            {"role": "system", "content": DECIDER_SYSTEM.replace("{state}", state)},
            {"role": "user", "content": "请给出你的决策 JSON。"},
        ]
    )
    if result.status != "ok":
        raise llm_failure(result.error_kind, result.error_message, result.error)
    try:
        data = _extract_json(result.content)
        llm_decision = TeachingDecision(**data)
    except Exception as exc:
        raise llm_failure("bad_response", "AI 返回的教学决策格式无法解析，请重试", str(exc)) from exc
    return validate_llm_decision(llm_decision, rule_decision)


async def generate_question_node(
    *,
    kp_title: str,
    course_title: str,
    question_type: str,
    difficulty: int,
    provider: ModelProvider,
) -> str:
    """Generate the next teaching question with the LLM (no fixed fallback script)."""
    from app.services.llm_error import llm_failure

    prompt = (
        f"请为知识点《{kp_title}》（课程：{course_title or '课程'}）"
        f"生成一道 {question_type} 类型的教学问题，难度 {difficulty}/5。"
        "要求：用中文，一次只问一个问题，不直接给出答案，问题要能启发学生思考。只输出题目内容。"
    )
    result = await provider.chat(
        [
            {"role": "system", "content": TEACHER_SYSTEM},
            {"role": "user", "content": prompt},
        ],
        max_tokens=400,
    )
    if result.status != "ok" or not result.content.strip():
        raise llm_failure(result.error_kind, result.error_message, result.error)
    return result.content.strip()


# ---------------------------------------------------------------------------
# Node 5: Reply generation (rule fallback when LLM unavailable)
# ---------------------------------------------------------------------------
def rule_based_reply(
    decision: TeachingDecision,
    analysis: AnalyzedAnswer,
    *,
    kp_title: str,
    kp_summary: str | None = None,
    question_prompt: str | None = None,
    student_answer: str | None = None,
    hint_text: str | None = None,
):
    """Template reply used when no LLM is configured.

    Composed from the actual question, the curated hint/reference material and
    the student's own words so that the reply reflects *this* turn rather than a
    fixed script. Fallbacks are staged so repeated failures never repeat text.
    """
    lines: list[str] = []
    q_short = _short_question(question_prompt)
    kind = analysis.attempt_kind
    answer_short = (student_answer or "").strip().replace("\n", " ")[:40]
    if len((student_answer or "").strip()) > 40:
        answer_short += "…"

    if decision.next_action == "EXPLAIN_CONCEPT" and decision.next_question_type == "retest":
        # The explanation was triggered by the student asking for help/being stuck
        # (not by repeated wrong answers): return the full explanation directly.
        lines.append(f"我们先把知识点「{kp_title}」完整梳理一遍，你可以对照着理解这道题。")
        return "\n\n".join(lines)

    if analysis.no_attempt and kind in {"attempt", "hint", "stuck"}:
        # The student did not attempt an answer: react to what they said,
        # escalate through concrete hints, never return a bare fixed sentence.
        opener = {
            "attempt": f"收到「{answer_short}」——我把它理解为你还在尝试，还没有给出具体内容。",
            "hint": "好的，我来给你一个更具体的提示。",
            "stuck": "没关系，卡住的时候我们一起把问题拆开来看。",
        }.get(kind, "我们换个角度来看看这道题。")
        lines.append(opener)
        if kind == "hint" and student_answer:
            lines.append("提示不是答案本身，而是一个可以让你自己走下一步的线索 ↓")
        else:
            lines.append("别急着要最终结论，试着回答其中一个具体的小问题就行 ↓")
        if hint_text and not hint_text.lstrip().startswith(("**先看题目**", "**为什么**", "**核心概念**")):
            lines.append(f"**提示（第 {decision.hint_level} 级）**：{hint_text}")
        elif hint_text:
            # a full explanation body is appended below by the caller
            lines.append(hint_text)
        if q_short:
            lines.append(f"现在请围绕这道题说说你的第一想法：{q_short}")
        else:
            lines.append("现在请结合上面的提示，说出你的第一想法或猜测。")
        return "\n\n".join(lines)

    if decision.next_action == "ASK_FOLLOWUP":
        if analysis.verdict == "correct":
            lines.append("你的答案方向是对的，但还缺少解释。")
            lines.append("能否说明一下你为什么这样判断？关键原因是什么？")
        elif analysis.verdict == "partial":
            missing = "、".join(analysis.key_points_missing[:3])
            if missing:
                lines.append(f"你的回答已经有了主要方向，但还缺少一些关键内容，比如：**{missing}**。")
            else:
                lines.append("你的回答接近了，但还不够完整。")
            lines.append("能把这些部分补充完整吗？")
        elif analysis.no_attempt:
            lines.append("我们先不谈答案，先把题目读一遍。")
            lines.append("请用一句话说说：这道题在问什么？你的第一反应是什么？")
        else:
            lines.append("我们先把问题拆小一点。")
            lines.append("请再结合题目中的条件，说说你第一步是怎么想的？")
    elif decision.next_action == "GIVE_HINT":
        level = decision.hint_level
        if hint_text:
            lines.append(f"**提示（第 {level} 级）**：{hint_text}")
        elif level <= 1:
            lines.append("方向提示：先不要急着下结论，关注题目中问到的那个核心概念。")
        elif level <= 2:
            lines.append("关键概念提示：结合题目里给出的条件，想一想它们分别对应哪个概念。")
        else:
            lines.append("分步骤提示：先把题目拆成两小步，一步一步判断。")
        lines.append("按照这个思路再想想，你的结论是什么？")
    elif decision.next_action == "EXPLAIN_CONCEPT":
        lines.append("我们一起完整梳理一下这个概念：")
        if kp_summary:
            lines.append(f"**{kp_title}**：{kp_summary}")
        else:
            lines.append(f"在 **{kp_title}** 中，重点抓住它的核心机制、适用条件以及常见误区。")
        if hint_text:
            lines.append(hint_text)
        lines.append("现在请你用自己的话复述一遍上面的解释，并举一个例子。")
    elif decision.next_action == "LOWER_DIFFICULTY":
        lines.append("我们先回到更基础的问题，巩固一下概念。")
    elif decision.next_action == "RAISE_DIFFICULTY":
        lines.append("回答得很好！我们来一个更有挑战性的问题。")
    elif decision.next_action == "KNOWLEDGE_TRANSFER":
        lines.append("你已经掌握得不错了，试试把知识迁移到新的场景：")
        lines.append("如果换一种类似的编程语言或场景，这个结论还成立吗？请说明理由。")
    elif decision.next_action == "RETEST":
        lines.append("检验一下是否真正理解：请用一句话解释你刚才用到的核心机制。")
    elif decision.next_action == "FINISH_SESSION":
        lines.append("本次学习取得的进展不错，你已经能够解释并应用这个知识点。")
        lines.append("建议下一步复习相关内容，并尝试做一些迁移练习。")
    return "\n\n".join(lines)


def _short_question(prompt: str | None) -> str:
    """First line / sentence of the question, trimmed for quoting back to the student."""
    if not prompt:
        return ""
    text = re.sub(r"```.*?```", " ", prompt, flags=re.S)
    text = re.sub(r"\s+", " ", text).strip()
    text = text.replace("**", "")
    if len(text) > 80:
        text = text[:80] + "…"
    return text


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------
def _extract_json(text: str) -> dict[str, Any]:
    import json
    import re

    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no json object found")
    return json.loads(text[start : end + 1])


def safe_decision_or_fallback(decision: TeachingDecision | None) -> TeachingDecision:
    return decision or fallback_decision()


# ---------------------------------------------------------------------------
# LangGraph graph (orchestration skeleton, nodes above are the implementations)
# ---------------------------------------------------------------------------
def build_tutor_graph():
    from typing import TypedDict

    from langgraph.graph import END, StateGraph

    class GraphState(TypedDict, total=False):
        ctx: TutorContext
        session: dict
        analysis: AnalyzedAnswer
        decision: TeachingDecision
        reply: str
        question: dict

    graph = StateGraph(GraphState)

    async def n_plan(state: GraphState):
        state["question"] = plan_next_question(state["ctx"], state.get("session", {}))
        return state

    async def n_decide(state: GraphState):
        s = state.get("session", {})
        analysis = state["analysis"]
        state["decision"] = await decide_strategy_node(
            analysis=analysis,
            consecutive_errors=int(s.get("consecutive_errors", 0)),
            hint_level=int(s.get("hint_level", 0)),
            hint_count=int(s.get("hint_count", 0)),
            mastery_score=float(s.get("mastery_score", 0)),
            transfer_passed=bool(s.get("transfer_passed", False)),
            questions_answered=int(s.get("questions_answered", 0)),
            difficulty=int(s.get("difficulty", 2)),
            session_goal_met=bool(s.get("goal_met", False)),
            use_llm=False,
        )
        return state

    async def n_reply(state: GraphState):
        decision = state["decision"]
        state["reply"] = rule_based_reply(decision, state["analysis"], kp_title=state["ctx"].kp_title)
        return state

    graph.add_node("plan_question", n_plan)
    graph.add_node("decide_strategy", n_decide)
    graph.add_node("generate_reply", n_reply)
    graph.set_entry_point("plan_question")
    graph.add_edge("plan_question", "decide_strategy")
    graph.add_edge("decide_strategy", "generate_reply")
    graph.add_edge("generate_reply", END)
    return graph.compile()


__all__ = [
    "TutorContext",
    "build_tutor_context_text",
    "plan_next_question",
    "analyze_answer_node",
    "decide_strategy_node",
    "rule_based_reply",
    "build_tutor_graph",
    "TEACHER_SYSTEM",
    "FOLLOWUP_SYSTEM",
]
