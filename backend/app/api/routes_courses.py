from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db
from app.models.user import User
from app.repositories.courses import CourseRepository
from app.schemas.course import (
    ChapterCreate,
    ChapterOut,
    ChapterUpdate,
    CourseCreate,
    CourseDetailOut,
    CourseOut,
    CourseUpdate,
    KnowledgePointCreate,
    KnowledgePointOut,
    KnowledgePointUpdate,
    QuestionCreate,
    QuestionOut,
    QuestionUpdate,
)
from app.services.course_service import CourseService

router = APIRouter(prefix="/courses", tags=["courses"])

# Personal learning platform: every signed-in learner manages their own courses,
# chapters, knowledge points and question bank. Shared/seed courses are read-only.


@router.get("", response_model=list[CourseDetailOut])
async def list_courses(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await CourseService(db).list_courses(user)


@router.post("", response_model=CourseOut, status_code=201)
async def create_course(
    payload: CourseCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    course = await CourseService(db).create_course(user, payload.model_dump())
    await db.commit()
    return course


@router.get("/{course_id}", response_model=CourseDetailOut)
async def get_course(
    course_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    return await CourseService(db).get_course_detail(course_id, user)


@router.patch("/{course_id}", response_model=CourseOut)
async def update_course(
    course_id: str,
    payload: CourseUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    course = await CourseService(db).update_course(course_id, user, payload.model_dump(exclude_unset=True))
    await db.commit()
    return course


@router.delete("/{course_id}")
async def delete_course(
    course_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await CourseService(db).delete_course(course_id, user)
    await db.commit()
    return {"detail": "已删除"}


@router.post("/{course_id}/chapters", response_model=ChapterOut, status_code=201)
async def create_chapter(
    course_id: str,
    payload: ChapterCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    chapter = await CourseService(db).add_chapter(course_id, user, payload.model_dump())
    await db.commit()
    return ChapterOut(
        id=chapter.id,
        course_id=chapter.course_id,
        title=chapter.title,
        description=chapter.description,
        order_index=chapter.order_index,
        knowledge_points=[],
    )


@router.patch("/chapters/{chapter_id}", response_model=ChapterOut)
async def update_chapter(
    chapter_id: str,
    payload: ChapterUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    chapter = await CourseService(db).update_chapter(chapter_id, user, payload.model_dump(exclude_unset=True))
    await db.commit()
    return ChapterOut(
        id=chapter.id,
        course_id=chapter.course_id,
        title=chapter.title,
        description=chapter.description,
        order_index=chapter.order_index,
        knowledge_points=[],
    )


@router.delete("/chapters/{chapter_id}")
async def delete_chapter(
    chapter_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await CourseService(db).delete_chapter(chapter_id, user)
    await db.commit()
    return {"detail": "已删除"}


@router.post("/knowledge-points", response_model=KnowledgePointOut, status_code=201)
async def create_knowledge_point(
    payload: KnowledgePointCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    kp = await CourseService(db).add_knowledge_point(user, payload.model_dump())
    await db.commit()
    return KnowledgePointOut(
        id=kp.id,
        chapter_id=kp.chapter_id,
        title=kp.title,
        summary=kp.summary,
        content=kp.content,
        learning_objective=kp.learning_objective,
        difficulty=kp.difficulty,
        estimated_minutes=kp.estimated_minutes,
        order_index=kp.order_index,
        key_concepts=kp.key_concepts,
        questions=[],
    )


@router.get("/knowledge-points/{kp_id}", response_model=KnowledgePointOut)
async def get_knowledge_point(
    kp_id: str, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    kp = await CourseRepository(db).get_knowledge_point(kp_id)
    if kp is None:
        from app.core.errors import NotFoundError

        raise NotFoundError("知识点不存在")
    return kp


@router.patch("/knowledge-points/{kp_id}", response_model=KnowledgePointOut)
async def update_knowledge_point(
    kp_id: str,
    payload: KnowledgePointUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    kp = await CourseService(db).update_knowledge_point(kp_id, user, payload.model_dump(exclude_unset=True))
    await db.commit()
    return KnowledgePointOut(
        id=kp.id,
        chapter_id=kp.chapter_id,
        title=kp.title,
        summary=kp.summary,
        content=kp.content,
        learning_objective=kp.learning_objective,
        difficulty=kp.difficulty,
        estimated_minutes=kp.estimated_minutes,
        order_index=kp.order_index,
        key_concepts=kp.key_concepts,
        questions=[],
    )


@router.delete("/knowledge-points/{kp_id}")
async def delete_knowledge_point(
    kp_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await CourseService(db).delete_knowledge_point(kp_id, user)
    await db.commit()
    return {"detail": "已删除"}


@router.post("/knowledge-points/{kp_id}/questions", response_model=QuestionOut, status_code=201)
async def create_question(
    kp_id: str,
    payload: QuestionCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    q = await CourseService(db).add_question(user, kp_id, payload.model_dump())
    await db.commit()
    return q


@router.patch("/questions/{question_id}", response_model=QuestionOut)
async def update_question(
    question_id: str,
    payload: QuestionUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    data = payload.model_dump(exclude_unset=True)
    repo = CourseRepository(db)
    q = await repo.get_question(question_id)
    if q is None:
        from app.core.errors import NotFoundError

        raise NotFoundError("题目不存在")
    kp = await repo.get_knowledge_point(q.knowledge_point_id)
    course = await repo.get_plain(kp.course_id) if kp else None
    if not CourseService._owns(course, user):
        from app.core.errors import ForbiddenError

        raise ForbiddenError("只能编辑自己创建的课程")
    for k, v in data.items():
        if v is not None and hasattr(q, k):
            setattr(q, k, v)
    await db.commit()
    return q


@router.delete("/questions/{question_id}")
async def delete_question(
    question_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await CourseService(db).delete_question(question_id, user)
    await db.commit()
    return {"detail": "已删除"}


@router.put("/knowledge-points/{kp_id}/rubric")
async def set_rubric(
    kp_id: str,
    payload: dict,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    rubric = await CourseService(db).set_rubric(user, kp_id, payload)
    await db.commit()
    return {"id": rubric.id, "standard_answer": rubric.standard_answer}
