from __future__ import annotations

from dataclasses import dataclass

from app.evaluators.dimensions import DIMENSIONS, DimensionResult, level_for_score

# Weights are deliberately explainable: recent answers dominate, but a single
# lucky answer cannot create mastery.
W_CURRENT = 0.45
W_HISTORY = 0.35
W_OVERALL = 0.20

RECENT_WINDOW = 5


@dataclass
class MasteryEstimate:
    score: float  # 0..100
    level: str
    dimensions: dict[str, float]  # 0..4 per dimension
    factors: dict[str, float]
    explanation: str


def evaluate_mastery(
    *,
    current_dimensions: DimensionResult,
    dimension_history: list[DimensionResult],
    overall_verdicts: list[str],
    current_verdict: str,
    current_difficulty: int,
    hint_count: int,
    explanation_quality: int,
    is_independent: bool,
    transfer_evidence: bool,
    prior_score: float = 0.0,
) -> MasteryEstimate:
    """Explainable mastery estimate (0..100).

    score = 100 * (0.45 * current + 0.35 * recent history + 0.20 * overall)
    where each term is a weighted quality value in 0..1 that incorporates
    correctness, independence, hint dependence, explanation completeness,
    difficulty and transfer capability.
    """
    difficulty_factor = 0.85 + 0.075 * max(1, min(5, current_difficulty))  # 0.925..1.225
    hint_penalty = min(0.5, 0.15 * hint_count)
    explanation_bonus = 0.1 * min(3, explanation_quality)
    independence_factor = 1.0 if is_independent else 0.8

    def quality(verdict: str, dim_avg_0_4: float) -> float:
        base = dim_avg_0_4 / 4.0
        if verdict == "correct":
            base = min(1.0, base * difficulty_factor * independence_factor + explanation_bonus - hint_penalty)
        elif verdict == "partial":
            base = min(0.6, base * 0.8 * independence_factor)
        elif verdict == "off_topic":
            base = 0.0
        else:  # incorrect
            base = min(0.25, base * 0.5)
        return max(0.0, min(1.0, base))

    current_quality = quality(current_verdict, current_dimensions.average())

    recent = dimension_history[-RECENT_WINDOW:]
    if recent:
        recent_avg = sum(d.average() for d in recent) / len(recent) / 4.0
        history_quality = min(1.0, recent_avg * 1.1)
    else:
        history_quality = current_quality

    # Overall accuracy term: correct ratio with partial counting as 0.5
    numerator = sum(1.0 if v == "correct" else 0.5 if v == "partial" else 0.0 for v in overall_verdicts)
    overall_quality = numerator / max(1, len(overall_verdicts))

    combined = (
        W_CURRENT * current_quality
        + W_HISTORY * history_quality
        + W_OVERALL * overall_quality
    )

    # Momentum smoothing: a single wrong answer shouldn't erase history entirely
    if prior_score > 0:
        prior = prior_score / 100.0
        floor = max(prior * 0.75, prior - 0.15)
        combined = max(combined, min(1.0, combined * 0.6 + floor * 0.4))

    transfer_cap = 1.0 if transfer_evidence else 0.9
    score = round(max(0.0, min(100.0, combined * 100.0 * transfer_cap)), 1)

    # Dimension-wise levels: blend current answer with history, never jump by more than +1 level
    dims: dict[str, float] = {}
    for d in DIMENSIONS:
        cur = getattr(current_dimensions, d)
        hist = [getattr(x, d) for x in dimension_history[-RECENT_WINDOW:]]
        hist_avg = sum(hist) / len(hist) if hist else cur
        val = max(cur, 0.5 * cur + 0.5 * hist_avg) if cur > hist_avg else min(cur + 0.75, max(cur, hist_avg))
        if d == "transfer" and not transfer_evidence:
            val = min(val, 3.0)
        dims[d] = round(max(0.0, min(4.0, val)), 2)

    level = level_for_score(score)
    factors = {
        "current_quality": round(current_quality, 3),
        "history_quality": round(history_quality, 3),
        "overall_quality": round(overall_quality, 3),
        "difficulty": current_difficulty,
        "hint_count": hint_count,
        "independent": float(is_independent),
        "explanation_quality": explanation_quality,
        "transfer_evidence": float(transfer_evidence),
        "weights": {"current": W_CURRENT, "history": W_HISTORY, "overall": W_OVERALL},
    }
    explanation = (
        f"综合得分={score}/100：当前表现质量{current_quality:.2f}×{W_CURRENT} + "
        f"近期历史质量{history_quality:.2f}×{W_HISTORY} + 整体正确率{overall_quality:.2f}×{W_OVERALL}；"
        f"题目难度{current_difficulty}、提示{hint_count}次、解释质量{explanation_quality}/3"
        + ("、已通过迁移检验" if transfer_evidence else "、尚未通过迁移检验")
    )
    return MasteryEstimate(score=score, level=level, dimensions=dims, factors=factors, explanation=explanation)
