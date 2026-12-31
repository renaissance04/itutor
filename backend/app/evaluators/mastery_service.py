from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.evaluators.dimensions import DimensionResult, level_for_score
from app.evaluators.mastery import MasteryEstimate, evaluate_mastery
from app.models.learning import KnowledgeMastery, LearningEvidence
from app.repositories.learning import (
    EvidenceRepository,
    EvaluationRepository,
    MasteryRepository,
)

TRANSFER_EVIDENCE_TYPES = {"transfer_correct"}


class MasteryService:
    """Recomputes and persists knowledge-point mastery from evidence."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.mastery_repo = MasteryRepository(db)
        self.evidence_repo = EvidenceRepository(db)
        self.eval_repo = EvaluationRepository(db)

    async def get(self, user_id: str, kp_id: str) -> KnowledgeMastery | None:
        return await self.mastery_repo.get(user_id, kp_id)

    async def recompute(
        self,
        *,
        user_id: str,
        kp_id: str,
        session_id: str,
        evaluation_id: str,
        current_dimensions: DimensionResult,
        prior_score_hint: float | None = None,
    ) -> MasteryEstimate:
        evaluations = await self.eval_repo.list_for_kp(user_id, kp_id, limit=40)
        # evaluations are newest-first; build history oldest-first
        history = list(reversed(evaluations))
        dim_history: list[DimensionResult] = []
        for ev in history:
            d = self._dims_from_json(ev.dimensions_json)
            if d is not None:
                dim_history.append(d)
        verdicts = [ev.verdict for ev in history]
        current_ev = next((e for e in evaluations if e.id == evaluation_id), None)
        prior = await self.mastery_repo.get(user_id, kp_id)
        prior_score = prior_score_hint if prior_score_hint is not None else (prior.mastery_score if prior else 0.0)

        evidence = await self.evidence_repo.list_for_kp(user_id, kp_id)
        transfer_evidence = any(e.evidence_type in TRANSFER_EVIDENCE_TYPES and e.polarity == "positive" for e in evidence)

        current_verdict = current_ev.verdict if current_ev else (verdicts[-1] if verdicts else "incorrect")
        current_difficulty = current_ev.difficulty if current_ev else 2
        hint_count = current_ev.hint_count if current_ev else 0
        explanation_quality = current_ev.explanation_quality if current_ev else 0
        independence = current_ev.is_independent if current_ev else True

        estimate = evaluate_mastery(
            current_dimensions=current_dimensions,
            dimension_history=dim_history,
            overall_verdicts=verdicts,
            current_verdict=current_verdict,
            current_difficulty=current_difficulty,
            hint_count=hint_count,
            explanation_quality=explanation_quality,
            is_independent=independence,
            transfer_evidence=transfer_evidence,
            prior_score=prior_score,
        )

        row = prior
        if row is None:
            row = KnowledgeMastery(user_id=user_id, knowledge_point_id=kp_id)
            self.db.add(row)

        attempt_count = len(evaluations)
        correct_count = sum(1 for v in verdicts if v == "correct")
        hint_total = sum(e.hint_count for e in evaluations)
        hint_dependency = round(
            sum(1 for e in evaluations if e.hint_count > 0) / max(1, attempt_count), 2
        )

        previous_level = row.mastery_score or 0.0
        row.mastery_score = estimate.score
        row.mastery_level = estimate.level
        row.concept = estimate.dimensions["concept"]
        row.principle = estimate.dimensions["principle"]
        row.code = estimate.dimensions["code"]
        row.application = estimate.dimensions["application"]
        row.transfer = estimate.dimensions["transfer"]
        row.attempt_count = attempt_count
        row.correct_count = correct_count
        row.hint_dependency = hint_dependency
        row.last_evaluated_at = self._now()
        row.trend = "up" if estimate.score > previous_level + 3 else ("down" if estimate.score < previous_level - 3 else "flat")
        row.version = (row.version or 1) + 1
        await self.db.flush()

        await self.mastery_repo.add_history(
            user_id=user_id,
            knowledge_point_id=kp_id,
            session_id=session_id,
            mastery_score=estimate.score,
            mastery_level=estimate.level,
            dimensions_json=estimate.dimensions,
            reason=estimate.explanation,
        )
        _ = hint_total
        return estimate

    @staticmethod
    def _now():
        from datetime import datetime, timezone

        return datetime.now(timezone.utc)

    @staticmethod
    def _dims_from_json(data: dict | None) -> DimensionResult | None:
        if not data:
            return None
        return DimensionResult(
            concept=float(data.get("concept", 0)),
            principle=float(data.get("principle", 0)),
            code=float(data.get("code", 0)),
            application=float(data.get("application", 0)),
            transfer=float(data.get("transfer", 0)),
        )


def level_name(score: float) -> str:
    return level_for_score(score)
