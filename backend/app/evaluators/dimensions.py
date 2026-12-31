from __future__ import annotations

from dataclasses import dataclass, field

DIMENSIONS = ("concept", "principle", "code", "application", "transfer")
LEVEL_NAMES = {0: "没有理解", 1: "只能识别基本关键词", 2: "在提示下可以解释", 3: "可以独立解释和应用", 4: "能够迁移到新场景"}


@dataclass
class DimensionResult:
    concept: float = 0.0
    principle: float = 0.0
    code: float = 0.0
    application: float = 0.0
    transfer: float = 0.0

    def as_dict(self) -> dict[str, float]:
        return {d: round(getattr(self, d), 2) for d in DIMENSIONS}

    def average(self) -> float:
        return sum(getattr(self, d) for d in DIMENSIONS) / len(DIMENSIONS)


def score_dimensions(
    *,
    question_type: str,
    verdict: str,
    error_type: str | None,
    explanation_quality: int,
    hint_count: int,
    difficulty: int,
    independence: bool,
) -> DimensionResult:
    """Rule-based five-dimension scoring (0..4).

    It is intentionally conservative: a single answer cannot push a dimension
    straight to 4. Transfer (4) requires an explicitly transfer-type question
    answered correctly without hints.
    """
    if verdict == "incorrect":
        if error_type == "concept":
            base = 0.5
        elif error_type == "comprehension":
            base = 0.5
        else:
            base = 0.5
        return DimensionResult(
            concept=min(1.0, base),
            principle=base if error_type != "concept" else 0.0,
            code=base if question_type == "code" else 0.0,
            application=base if question_type in {"application", "transfer"} else 0.0,
            transfer=0.0,
        )

    if verdict == "partial":
        level = 1.5 if hint_count == 0 else 1.0
        if explanation_quality >= 2:
            level = 2.0
        out = DimensionResult(concept=level, principle=level)
        if question_type == "code":
            out.code = level
        if question_type in {"application", "transfer"}:
            out.application = level
        return out

    if verdict == "off_topic":
        return DimensionResult()

    # verdict == correct
    level = 2.0
    if explanation_quality >= 2:
        level = 3.0
    if explanation_quality >= 3:
        level = 3.5
    if hint_count >= 2 or not independence:
        level = min(level, 2.0)
    if hint_count >= 1:
        level = min(level, 3.0)
    if difficulty >= 4 and explanation_quality >= 2:
        level = min(4.0, level + 0.5)

    out = DimensionResult(concept=level, principle=level)

    if question_type == "code":
        out.code = min(4.0, level + (0.5 if difficulty >= 3 else 0.0))
    elif question_type == "application":
        out.application = min(4.0, level + (0.5 if hint_count == 0 else 0.0))
    elif question_type == "transfer":
        out.application = level
        out.transfer = min(4.0, level + (0.5 if difficulty >= 3 and hint_count == 0 else 0.0))
    else:
        # concept/principle/followup questions also demonstrate partial application
        out.application = max(0.0, level - 1.0)

    if question_type != "code" and out.code == 0.0:
        out.code = max(0.0, level - 1.5)

    if question_type in {"concept", "principle"} and explanation_quality >= 2:
        out.principle = min(4.0, level + 0.25)

    return out


def level_for_score(score: float) -> str:
    if score >= 80:
        return "mastered"
    if score >= 45:
        return "basic"
    if score > 0:
        return "needs_review"
    return "not_started"
