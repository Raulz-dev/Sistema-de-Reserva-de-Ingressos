from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.users.domain.exceptions import UserEmailAlreadyExistsError
from app.users.domain.repository import UserRepository
from app.users.domain.user import User
from app.users.infrastructure.models import EmailTokenModel, UserModel


class SQLAlchemyUserRepository(UserRepository):
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def create_user(self, user: User) -> User:
        user_model = UserModel(
            id=user.id,
            name=user.name,
            email=user.email,
            role=user.role,
            password_hash=user.password_hash,
        )

        self._db.add(user_model)
        try:
            await self._db.commit()
        except IntegrityError as error:
            await self._db.rollback()
            raise UserEmailAlreadyExistsError("Email já cadastrado!") from error
        await self._db.refresh(user_model)

        return self._to_domain(user_model)

    async def find_by_id(self, user_id: UUID) -> User | None:
        user_model = await self._db.get(UserModel, user_id)

        if user_model is None:
            return None

        return self._to_domain(user_model)

    async def find_by_email(self, user_email: str) -> User | None:
        user = select(UserModel).where(UserModel.email == user_email)
        user_model = await self._db.scalar(user)

        if user_model is None:
            return None

        return self._to_domain(user_model)

    async def update_user(self, user: User) -> User | None:
        user_model = await self._db.get(UserModel, user.id)

        if user_model is None:
            return None

        user_model.name = user.name
        email_changed = user_model.email != user.email
        if email_changed:
            user_model.email = user.email
            user_model.recovery_disabled = True
        user_model.role = user.role

        try:
            if email_changed:
                await self._db.flush()
                await self._db.execute(
                    delete(EmailTokenModel).where(EmailTokenModel.user_id == user.id)
                )
            await self._db.commit()
        except IntegrityError as error:
            await self._db.rollback()
            raise UserEmailAlreadyExistsError("Email já cadastrado!") from error
        await self._db.refresh(user_model)

        return self._to_domain(user_model)

    async def change_password(
        self, user_id: UUID, expected_hash: str, password_hash: str
    ) -> bool:
        changed_id = await self._db.scalar(
            update(UserModel)
            .where(UserModel.id == user_id, UserModel.password_hash == expected_hash)
            .values(password_hash=password_hash)
            .returning(UserModel.id)
        )
        if changed_id is None:
            return False
        await self._db.execute(
            delete(EmailTokenModel).where(EmailTokenModel.user_id == user_id)
        )
        await self._db.commit()
        return True

    async def list_user(self) -> list[User] | None:
        all_users = select(UserModel).order_by(UserModel.name)
        result = await self._db.scalars(all_users)

        return [self._to_domain(users) for users in result.all()]

    def _to_domain(self, user: UserModel) -> User:
        return User(
            id=user.id,
            name=user.name,
            email=user.email,
            role=user.role,
            password_hash=user.password_hash,
        )
