from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AuditLog


class AuditRepo:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def add(self, log: AuditLog) -> AuditLog:
        self.session.add(log)
        await self.session.flush()
        return log
