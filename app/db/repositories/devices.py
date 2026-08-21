from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Device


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
