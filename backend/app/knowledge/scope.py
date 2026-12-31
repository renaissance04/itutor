from __future__ import annotations

"""Document scope model for the personal knowledge base (RAG 2.0 extension).

Three scopes are supported on ``documents.scope_type`` / ``document_chunks.scope_type``:

* ``personal``        — 个人通用知识库: no course, owned by the uploader, usable in
                        every course the user learns (``knowledge_point_id`` is NULL).
* ``course``          — 课程知识库: tied to one course, visible only inside that
                        course's retrieval scope (``knowledge_point_id`` is NULL).
* ``knowledge_point`` — 知识点资料: tied to one course + one knowledge point; the
                        chunk inherits to chapter- and course-level retrieval of
                        that course per the existing inheritance rule.

``scope_type`` is denormalised onto chunks (and copied from the document when
chunks are built) so the vector store can filter candidates in SQL without a
join to ``documents``.
"""

SCOPE_PERSONAL = "personal"
SCOPE_COURSE = "course"
SCOPE_KNOWLEDGE_POINT = "knowledge_point"

SCOPES = (SCOPE_PERSONAL, SCOPE_COURSE, SCOPE_KNOWLEDGE_POINT)

SCOPE_LABELS = {
    SCOPE_PERSONAL: "个人知识库",
    SCOPE_COURSE: "课程知识库",
    SCOPE_KNOWLEDGE_POINT: "知识点资料",
}

# retrieval priority (lower = higher priority) when merging scopes
SCOPE_PRIORITY = {
    SCOPE_KNOWLEDGE_POINT: 0,
    SCOPE_COURSE: 1,
    SCOPE_PERSONAL: 2,
}


def is_valid_scope(value: str) -> bool:
    return value in SCOPES
