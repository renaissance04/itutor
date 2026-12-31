from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.user import User, UserLearningPreference


class UserRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get(self, user_id: str) -> User | None:
        res = await self.db.execute(
            select(User).where(User.id == user_id, User.is_deleted.is_(False))
        )
        return res.scalar_one_or_none()

    async def get_by_login(self, identifier: str) -> User | None:
        res = await self.db.execute(
            select(User).where(
                (User.username == identifier) | (User.email == identifier),
                User.is_deleted.is_(False),
            )
        )
        return res.scalar_one_or_none()

    async def get_with_preferences(self, user_id: str) -> User | None:
        res = await self.db.execute(
            select(User)
            .options(selectinload(User.preferences))
            .where(User.id == user_id, User.is_deleted.is_(False))
        )
        return res.scalar_one_or_none()

    async def create(self, **kwargs) -> User:
        user = User(**kwargs)
        self.db.add(user)
        await self.db.flush()
        return user

    async def ensure_preferences(self, user: User) -> UserLearningPreference:
        res = await self.db.execute(
            select(UserLearningPreference).where(UserLearningPreference.user_id == user.id)
        )
        pref = res.scalar_one_or_none()
        if pref is None:
            pref = UserLearningPreference(user_id=user.id)
            self.db.add(pref)
            await self.db.flush()
        return pref

    async def list_students(self, *, teacher_id: str | None = None, class_name: str | None = None) -> list[User]:
        stmt = select(User).where(User.role == "student", User.is_deleted.is_(False))
        if teacher_id:
            stmt = stmt.where(User.teacher_id == teacher_id)
        if class_name:
            stmt = stmt.where(User.class_name == class_name)
        res = await self.db.execute(stmt.order_by(User.created_at.desc()))
        return list(res.scalars().all())

    async def list_all(self) -> list[User]:
        res = await self.db.execute(select(User).where(User.is_deleted.is_(False)))
        return list(res.scalars().all())
