from sqlalchemy import or_, select, desc
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import Device, User


class UserRepo:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_tg_id(self, tg_user_id: int) -> User | None:
        result = await self.session.execute(
            select(User).where(User.tg_user_id == tg_user_id)
        )
        return result.scalar_one_or_none()

    async def get_by_username(self, username: str) -> User | None:
        result = await self.session.execute(
            select(User).where(User.username == username)
        )
        return result.scalar_one_or_none()

    async def get_by_id(self, user_id: int) -> User | None:
        result = await self.session.execute(
            select(User)
            .options(selectinload(User.devices))
            .where(User.id == user_id)
        )
        return result.scalar_one_or_none()

    async def get_by_remnawave_id(self, remnawave_user_id: str) -> User | None:
        result = await self.session.execute(
            select(User).where(User.remnawave_user_id == remnawave_user_id)
        )
        return result.scalar_one_or_none()

    async def find_by_identifier(self, identifier: str) -> User | None:
        identifier = identifier.strip().lstrip("@")

        conditions = [User.username == identifier]

        if identifier.isdigit():
            conditions.append(User.tg_user_id == int(identifier))
            conditions.append(User.id == int(identifier))

        result = await self.session.execute(
            select(User)
            .options(selectinload(User.devices))
            .where(or_(*conditions))
        )
        return result.scalar_one_or_none()

    async def create_or_update_telegram_user(
        self,
        tg_user_id: int,
        username: str | None,
        full_name: str | None,
    ) -> User:
        user = await self.get_by_tg_id(tg_user_id)
        if user is None:
            user = User(
                tg_user_id=tg_user_id,
                username=username,
                full_name=full_name,
            )
            self.session.add(user)
        else:
            user.username = username
            user.full_name = full_name

        await self.session.commit()
        await self.session.refresh(user)
        return user

    async def delete_user(self, user: User) -> None:
        await self.session.delete(user)
        await self.session.commit()


class DeviceRepo:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def list_by_user_id(self, user_id: int) -> list[Device]:
        result = await self.session.execute(
            select(Device)
            .where(Device.user_id == user_id)
            .order_by(desc(Device.last_seen_at), desc(Device.id))
        )
        return list(result.scalars().all())