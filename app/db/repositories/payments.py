from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Payment


class PaymentRepo:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_by_external_id(
        self,
        provider: str,
        external_payment_id: str,
    ) -> Payment | None:
        result = await self.session.execute(
            select(Payment).where(
                Payment.provider == provider,
                Payment.external_payment_id == external_payment_id,
            )
        )
        return result.scalar_one_or_none()

    async def add(self, payment: Payment) -> Payment:
        self.session.add(payment)
        await self.session.flush()
        return payment
