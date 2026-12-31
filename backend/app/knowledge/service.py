from __future__ import annotations

from dataclasses import dataclass, field

from app.knowledge.retriever import Chunk, KnowledgeRetriever, build_chunks_from_text
from app.models.course import EvaluationRubric, KnowledgePoint


@dataclass
class RetrievalContext:
    teaching_material: list[Chunk] = field(default_factory=list)
    evaluation_material: list[Chunk] = field(default_factory=list)


class CourseKnowledgeService:
    """Teaching retrieval and evaluation retrieval are deliberately separated.

    - teaching: course content to help explain concepts / give examples
    - evaluation: reference answers, rubrics and common misconceptions
    """

    def __init__(self, retriever: KnowledgeRetriever | None = None) -> None:
        self.retriever = retriever or KnowledgeRetriever()

    def collect_teaching(self, kp: KnowledgePoint, course_id: str) -> list[Chunk]:
        material = "\n\n".join(filter(None, [kp.content, kp.summary, kp.learning_objective]))
        return build_chunks_from_text(
            self.retriever,
            source=f"knowledge_point:{kp.title}",
            text=material,
            course_id=course_id,
            knowledge_point_id=kp.id,
        )

    def collect_evaluation(self, kp: KnowledgePoint, rubric: EvaluationRubric | None) -> list[Chunk]:
        chunks: list[Chunk] = []
        if rubric:
            parts = [rubric.standard_answer, rubric.common_misconceptions, rubric.dimension_descriptors]
            text = "\n".join(p for p in parts if p)
            chunks = build_chunks_from_text(
                self.retriever,
                source=f"rubric:{kp.id}",
                text=text,
                knowledge_point_id=kp.id,
            )
        return chunks

    def for_teaching(self, kp: KnowledgePoint, course_id: str, query: str) -> list[Chunk]:
        return self.retriever.retrieve(query, self.collect_teaching(kp, course_id), top_k=3, course_id=course_id)

    def for_evaluation(self, kp: KnowledgePoint, rubric: EvaluationRubric | None, query: str) -> list[Chunk]:
        return self.retriever.retrieve(query, self.collect_evaluation(kp, rubric), top_k=3)
