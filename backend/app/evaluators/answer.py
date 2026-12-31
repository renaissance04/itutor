from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.evaluators.dimensions import DimensionResult, score_dimensions

# ---------------------------------------------------------------------------
# Rule-based answer analysis. This runs before any LLM call: it gives a fast,
# deterministic signal and is the fallback when the model is unavailable or
# returns malformed output.
# ---------------------------------------------------------------------------

ERROR_TYPES = (
    "concept",
    "principle",
    "logic",
    "code",
    "application",
    "comprehension",
)

_SYNTAX_PATTERNS = (
    r"\bdef\s+\w+\s*\(",
    r"\breturn\b",
    r"\bfor\s+\w+\s+in\b",
    r"\bwhile\b",
    r"\bimport\b",
    r"\bprint\s*\(",
    r"\bsys\.setrecursionlimit\b",
)

_COMPLETENESS_MARKERS = (
    "because", "since", "therefore", "means", "which", "so ", "reason",
    "因为", "所以", "原因", "因此", "是指", "意味着", "由于", "导致",
)

_NEGATIONS = ("不是", "不能", "不会", "并非", "没有", "不", "错误", "不对", "no", "not", "wrong", "false")

_CODE_ERROR_HINTS = ("SyntaxError", "IndentationError", "NameError", "TypeError", "IndexError", "KeyError", "报错", "语法错误")
_PRINCIPLE_HINTS = ("原理", "机制", "底层", "内存", "过程", "步骤", "原理是", "如何工作", "why", "mechanism", "process")
_TRANSFER_HINTS = ("如果", "假如", "换成", "应用于", "新场景", "类似", "类比", "举个例子", "拓展", "what if", "apply")

# Messages that are not attempts to answer the question at all. Without an LLM
# (or when a student is stuck) these must be handled as meta-dialogue, not as
# a wrong answer that triggers a fixed hint level.
_ATTEMPT_WORDS = (
    "try", "试试", "试一下", "试下", "不会", "不知道", "不懂", "没思路", "没想法",
    "想不出", "想不出来", "不明白", "看不懂", "有点难", "好难", "太难", "太难了",
    "嗯", "哦", "啊", "啥", "什么", "啥意思", "什么意思", "放弃", "跳过",
    "pass", "i dont know", "i don't know", "idk", "no idea", "dunno",
    "help", "救命", "怎么办", "怎么解", "怎么答", "不会做", "做不出",
    "再提示", "给点提示", "看不懂题", "读不懂",
)

_ATTEMPT_QUESTIONS = (
    "给我答案", "告诉我答案", "直接告诉我", "答案是", "答案是什么",
    "怎么做", "怎么算", "解释一下",
    "讲讲", "什么意思", "啥意思", "not sure", "can you tell", "how to solve",
)


@dataclass
class AnalyzedAnswer:
    verdict: str  # correct / partial / incorrect / off_topic / no_attempt
    error_type: str | None
    explanation_quality: int  # 0..3
    dimensions: DimensionResult
    is_independent: bool
    misconception: str | None
    rationale: str
    evaluator: str = "rule"
    confidence: float = 0.6
    key_points_hit: list[str] = field(default_factory=list)
    key_points_missing: list[str] = field(default_factory=list)
    # True when the message is meta-dialogue ("try", "不会", "给点提示", "直接告诉我答案")
    # instead of an answer attempt. Such turns must not be scored.
    no_attempt: bool = False
    attempt_kind: str | None = None  # attempt / stuck / hint / answer / chitchat
    staged_hint: str | None = None  # per-level hint for non-attempt turns

    @property
    def error_category(self) -> str | None:
        return self.error_type


def _tokenize(text: str) -> set[str]:
    text = text.lower()
    words = set(re.findall(r"[a-z_][a-z0-9_]{1,}", text))
    cjk = re.findall(r"[\u4e00-\u9fff]{2,}", text)
    for chunk in cjk:
        for i in range(len(chunk) - 1):
            words.add(chunk[i : i + 2])
    return words


def _overlap(answer: str, reference: str) -> float:
    a = _tokenize(answer)
    r = _tokenize(reference)
    if not a or not r:
        return 0.0
    return len(a & r) / max(len(r), 1)


def _looks_like_code(text: str) -> bool:
    return any(re.search(p, text) for p in _SYNTAX_PATTERNS) or "```" in text


def _is_off_topic(answer: str, question: str, reference: str | None = None) -> bool:
    a = answer.strip()
    if len(a) <= 2:
        return True
    q_tokens = _tokenize(question)
    a_tokens = _tokenize(a)
    ref_tokens = _tokenize(reference) if reference else set()
    target = q_tokens | ref_tokens
    if not target:
        return False
    eligible = [t for t in target if re.search(r"[a-z_]", t) and len(t) >= 3] or list(target)
    if not eligible:
        return False
    # short answers with a definite / negative tone are answers, not off-topic
    if any(n in a for n in _NEGATIONS):
        return False
    if not (set(eligible) & a_tokens):
        # shares no meaningful term with the question/reference and has no reasoning
        if _gibberish(a):
            return True
        if not any(m in a for m in _COMPLETENESS_MARKERS) and len(a) >= 25:
            return True
    return False


def _gibberish(text: str) -> bool:
    """Random keyboard mashing: one long repeated token with no structure."""
    t = text.strip().lower()
    if len(t) < 4:
        return True
    if re.fullmatch(r"[a-z]{4,}", t) and len(set(t)) <= 2:
        return True
    return False


def detect_non_attempt(answer: str) -> str | None:
    """Return the kind of meta-message when the student is not attempting an answer.

    Categories:
      attempt  - "try", "试试"; or a bare language/affirmation token
      stuck    - "不会", "没思路", "看不懂题", "太难了"
      hint     - "给点提示", "可以提示一下吗"
      answer   - "直接告诉我答案", "怎么做"
      chitchat - "你好", "早安"
    Returns None when the text looks like an actual answer attempt.

    A message that starts with a definite claim ("不会，因为……") is a real
    answer and must be scored, so the stuck/hint keywords only apply to short
    messages without a reasoning marker.
    """
    t = answer.strip().strip(" .,!?;:，。！？；：、~～…\"'\"''（）()").lower()
    if not t:
        return "attempt"
    if len(t) <= 3 and re.fullmatch(r"[a-z]+", t):
        # "try", "ok", "idk", "yes", "no" etc.
        return "attempt"
    if any(t == w or t.startswith(w) for w in ("你好", "嗨", "hello", "hi", "早安", "晚安", "谢谢", "多谢")):
        return "chitchat"
    # A numeric/short wrong answer ("答案是 42") is still an answer attempt.
    if re.search(r"\d", t) or len(t) >= 12:
        return None
    # A definite claim with reasoning ("不会，因为…") is an answer, not a meta-message.
    has_claim = t.startswith(("会", "不会", "是", "不是", "输出", "结果", "应该", "因为", "所以"))
    if has_claim and (any(m in t for m in _COMPLETENESS_MARKERS) or len(t) >= 12):
        return None
    if any(w in t for w in ("给点提示", "给个提示", "再提示", "什么提示", "提示一下", "提示")):
        return "hint"
    if any(t == w or w in t for w in _ATTEMPT_QUESTIONS):
        return "answer"
    if any(w in t for w in ("不会", "不知道", "不懂", "没思路", "没想法", "想不出", "想不出来", "不明白", "看不懂", "读不懂", "有点难", "好难", "太难", "pass", "idk", "dunno", "no idea", "放弃")):
        return "stuck"
    if t in _ATTEMPT_WORDS or any(t == w for w in ("try", "试试", "试一下", "试下")):
        return "attempt"
    return None


def _strip_meta_prefix(answer: str) -> str:
    """Remove leading filler like '我想想：' / '我觉得' so keyword matching sees the attempt."""
    a = answer.strip()
    a = re.sub(r"^(我觉得|我认为|我想|答案是|应该是|大概|可能|我猜|答案是：|答：)\s*", "", a)
    return a


def _explanation_quality(answer: str) -> int:
    text = answer.lower()
    length = len(text.strip())
    markers = sum(1 for m in _COMPLETENESS_MARKERS if m in text)
    has_code = _looks_like_code(text)
    if markers >= 2 and length >= 40:
        return 3
    if markers >= 1 and length >= 25:
        return 2
    if length >= 40 or has_code:
        return 1
    if markers >= 1:
        return 1
    return 0


def _detect_error_type(answer: str, question_type: str, verdict: str) -> str | None:
    if verdict == "correct":
        return None
    low = answer.lower()
    if any(h.lower() in low for h in _CODE_ERROR_HINTS) or (question_type == "code" and _looks_like_code(answer)):
        return "code"
    if any(h in low for h in _NEGATIONS) and re.search(r"[=<>+\-*/\\]", answer):
        return "logic"
    if question_type == "application":
        return "application"
    if question_type == "code":
        return "code"
    if question_type == "transfer":
        return "application"
    if len(answer.strip()) < 12:
        return "comprehension"
    return "concept"


def _no_attempt_result(
    *,
    kind: str,
    question_type: str,
    difficulty: int,
    hint_count: int,
    independence: bool,
    raw: str,
    hint: str | None = None,
) -> AnalyzedAnswer:
    """Build a non-scoring analysis for messages that are not answer attempts."""
    rationale = {
        "attempt": f"学生发送「{raw[:20]}」，没有给出具体内容，属于元对话而非作答",
        "stuck": "学生表达了困惑/暂时没有思路，需要引导而不是判定为答错",
        "hint": "学生在请求提示，按教学策略给出下一步引导",
        "answer": "学生在探询答案/方法，按苏格拉底式教学给出引导而非直接答案",
        "chitchat": "学生发送了问候语，尚未开始作答",
    }.get(kind, "学生未针对当前问题作答")
    return AnalyzedAnswer(
        verdict="no_attempt",
        error_type=None,
        explanation_quality=0,
        dimensions=DimensionResult(),
        is_independent=independence,
        misconception=None,
        rationale=rationale,
        confidence=0.9,
        evaluator="rule",
        no_attempt=True,
        attempt_kind=kind,
        staged_hint=hint,
    )


def _stage_hint(
    *,
    kind: str,
    hint_level: int,
    question_type: str,
    reference: str | None,
    misconception: str | None,
    difficulty: int,
) -> str:
    """A hint that differs by level and by the student's state instead of a fixed line."""
    level = max(1, min(4, hint_level))
    ref = (reference or "").strip()
    if level <= 1:
        return "先别急着下结论，把题目里最关键的一两个条件圈出来。"
    if level == 2:
        if misconception and misconception in ("不会", "不知道", "不懂"):
            return "试着用你自己的话复述一下：题目到底在问什么？"
        if ref:
            return f"往这个方向想：{_first_clause(ref)}"
        return "把题目里的条件和你想用的概念一一对应起来，先写一步试试。"
    if level == 3:
        if ref:
            return f"离答案只差一步了：{_first_clause(ref)}，接下来你可以自己补全。"
        return "试着分两步：先判断每个变量的指向，再判断操作作用在哪个对象上。"
    return "如果还是没头绪，可以告诉我你能确定的第一个步骤，我们一步一步来。"


def _first_clause(text: str, limit: int = 60) -> str:
    """First sentence of the reference answer, trimmed."""
    t = re.sub(r"\s+", " ", text).strip()
    for sep in ("。", "；", "\n", "；"):
        if sep in t:
            t = t.split(sep, 1)[0]
            break
    if len(t) > limit:
        t = t[:limit] + "…"
    return t


def analyze_answer(
    *,
    question: str,
    question_type: str,
    reference_answer: str | None,
    rubric: str | None,
    common_misconception: str | None,
    difficulty: int,
    answer: str,
    hint_count: int,
    hint_level: int,
    independence: bool = True,
) -> AnalyzedAnswer:
    raw_text = answer.strip()
    text = _strip_meta_prefix(raw_text)
    lowered = text.lower()
    quality = _explanation_quality(text)

    non_attempt = detect_non_attempt(raw_text)
    if non_attempt is not None:
        kind = non_attempt
        stage_hint = _stage_hint(
            kind=kind,
            hint_level=hint_level + 1,
            question_type=question_type,
            reference=reference_answer,
            misconception=common_misconception,
            difficulty=difficulty,
        )
        return _no_attempt_result(
            kind=kind,
            question_type=question_type,
            difficulty=difficulty,
            hint_count=hint_count,
            independence=independence,
            raw=raw_text,
            hint=stage_hint,
        )

    if _is_off_topic(raw_text, question, reference_answer):
        return AnalyzedAnswer(
            verdict="off_topic",
            error_type="comprehension",
            explanation_quality=0,
            dimensions=score_dimensions(
                question_type=question_type,
                verdict="off_topic",
                error_type="comprehension",
                explanation_quality=0,
                hint_count=hint_count,
                difficulty=difficulty,
                independence=independence,
            ),
            is_independent=independence,
            misconception=None,
            rationale="学生回答与当前问题关联很弱，可能未理解题意或偏离主题",
            confidence=0.5,
            evaluator="rule",
        )

    ref = reference_answer or ""
    hit_points: list[str] = []
    missing_points: list[str] = []

    # 1) keyword coverage against the curated reference answer
    if ref:
        # split clauses; longer clauses are further split on 或/并且/同时/以及 so
        # that "A，因为 B" is not one giant item that never matches verbatim
        clauses = [t.strip() for t in re.split(r"[，,。;；\n、\s/]+", ref) if t.strip()]
        ref_terms: list[str] = []
        for c in clauses:
            parts = [p.strip() for p in re.split(r"[或且并及]|以及|同时|并且|或者", c) if p.strip()]
            for p in parts:
                if len(p) >= 2:
                    ref_terms.append(p)
        ref_terms = ref_terms[:12]
        for term in ref_terms:
            tt = term.strip()
            if len(tt) <= 2 and re.fullmatch(r"[a-z_]+", tt.lower()):
                matched = re.search(rf"\b{re.escape(tt.lower())}\b", lowered) is not None
            else:
                matched = tt.lower() in lowered
            (hit_points if matched else missing_points).append(tt)
        coverage = len(hit_points) / max(1, len(ref_terms))
    else:
        coverage = 0.0

    # 2) explicit keyword hit in question type hints
    has_negation = any(n in lowered for n in _NEGATIONS)

    if ref and coverage >= 0.5:
        verdict = "correct"
    elif ref and coverage >= 0.25:
        verdict = "partial"
    elif not ref:
        # No reference: judge by structure/length/quality
        if len(text) >= 20 and (quality >= 1 or any(t in lowered for t in _COMPLETENESS_MARKERS)):
            verdict = "correct"
        elif len(text) >= 8:
            verdict = "partial"
        else:
            verdict = "incorrect"
    else:
        verdict = "incorrect"

    if verdict == "correct":
        # true understanding requires a reason, otherwise it is only "right"
        if quality == 0 and coverage < 0.75:
            explanation_quality = 0
        else:
            explanation_quality = quality
        error_type = None
    elif verdict == "partial":
        explanation_quality = min(quality, 1)
        error_type = _detect_error_type(text, question_type, verdict)
    else:
        explanation_quality = 0
        error_type = _detect_error_type(text, question_type, verdict)

    misconception = None
    if common_misconception and verdict != "correct" and not any(n in lowered for n in _NEGATIONS):
        # student gave an assertion without negation => likely holds the misconception
        if len(text) > 4 and (quality == 0 or coverage < 0.4):
            misconception = common_misconception

    dims = score_dimensions(
        question_type=question_type,
        verdict=verdict,
        error_type=error_type,
        explanation_quality=explanation_quality,
        hint_count=hint_count,
        difficulty=difficulty,
        independence=independence,
    )

    reasons = []
    if ref:
        reasons.append(f"与参考答案关键词覆盖率 {coverage:.0%}")
    reasons.append(f"解释质量 {explanation_quality}/3")
    if hint_count:
        reasons.append(f"使用提示 {hint_count} 次")
    if verdict == "correct":
        reasons.append("回答正确")
    elif verdict == "partial":
        reasons.append("回答不完整")
    else:
        reasons.append("回答错误")
    if error_type:
        reasons.append(f"错误类型：{error_type}")

    return AnalyzedAnswer(
        verdict=verdict,
        error_type=error_type,
        explanation_quality=explanation_quality,
        dimensions=dims,
        is_independent=independence and hint_level == 0,
        misconception=misconception,
        rationale="；".join(reasons),
        evaluator="rule",
        confidence=round(0.45 + 0.45 * min(1.0, abs(coverage - 0.35) + 0.35), 2),
        key_points_hit=hit_points,
        key_points_missing=missing_points,
    )
