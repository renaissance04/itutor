from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AuthError, ConflictError, ValidationError
from app.core.security import create_access_token, hash_password, verify_password
from app.models.user import User, UserLearningPreference
from app.repositories.users import UserRepository


class AuthService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.users = UserRepository(db)

    async def register(
        self,
        *,
        username: str,
        email: str,
        password: str,
        display_name: str,
        role: str = "student",
    ) -> User:
        if role != "student":
            raise ValidationError("角色不合法")
        if await self.users.get_by_login(username):
            raise ConflictError("用户名已被占用")
        if await self.users.get_by_login(email):
            raise ConflictError("邮箱已被注册")
        user = await self.users.create(
            username=username.strip(),
            email=email.strip().lower(),
            password_hash=hash_password(password),
            display_name=display_name.strip() or username,
            role=role,
        )
        self.db.add(UserLearningPreference(user_id=user.id))
        await self.db.flush()
        return user

    async def login(self, identifier: str, password: str) -> tuple[User, str]:
        user = await self.users.get_by_login(identifier.strip())
        if user is None:
            # allow email case-insensitive login
            user = await self.users.get_by_login(identifier.strip().lower())
        if user is None or not verify_password(password, user.password_hash):
            raise AuthError("用户名或密码错误")
        if not user.is_active:
            raise AuthError("账号已被禁用")
        token = create_access_token(subject=user.id, role=user.role)
        return user, token

    @staticmethod
    def create_token(user: User) -> str:
        return create_access_token(subject=user.id, role=user.role)

    @staticmethod
    async def touch_login(user: User) -> None:
        from datetime import datetime, timezone

        user.last_login_at = datetime.now(timezone.utc)

    async def change_password(self, user: User, current: str, new: str) -> None:
        if not verify_password(current, user.password_hash):
            raise AuthError("当前密码不正确")
        user.password_hash = hash_password(new)
        await self.db.flush()
