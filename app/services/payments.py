from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Payment
from app.db.repositories import OrderRepo, PaymentRepo


class PaymentError(Exception):
    pass


class OrderNotFound(PaymentError):
    pass


class InvalidOrderStatus(PaymentError):
    pass


class PaymentService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.orders = OrderRepo(session)
        self.payments = PaymentRepo(session)

    async def confirm_test_payment(
        self,
        *,
        order_id: uuid.UUID,
    ) -> tuple[Payment, bool]:
        """
        Возвращает:
            (payment, created)

        created=True  -> платёж создан сейчас
        created=False -> этот платёж уже был обработан ранее
        """

        external_payment_id = f"test:{order_id}"

        async with self.session.begin():
            # Блокируем заказ, чтобы два параллельных callback
            # не могли подтвердить его одновременно.
            order = await self.orders.get_for_update(order_id)

            if order is None:
                raise OrderNotFound("Заказ не найден")

            existing_payment = await self.payments.get_by_external_id(
                provider="test",
                external_payment_id=external_payment_id,
            )

            # Идемпотентность.
            if existing_payment is not None:
                return existing_payment, False

            if order.status != "created":
                raise InvalidOrderStatus(
                    f"Заказ имеет статус {order.status}"
                )

            now = datetime.now(timezone.utc)

            payment = Payment(
                order_id=order.id,
                provider="test",
                external_payment_id=external_payment_id,
                amount=order.amount,
                currency=order.currency,
                status="succeeded",
                raw_payload={
                    "type": "test_payment",
                    "order_id": str(order.id),
                },
                confirmed_at=now,
            )

            await self.payments.add(payment)

            order.status = "paid"
            order.paid_at = now

        return payment, True
