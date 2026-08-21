from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Order
from app.db.repositories import OrderRepo, PlanRepo, UserRepo


class OrderService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.orders = OrderRepo(session)
        self.plans = PlanRepo(session)
        self.users = UserRepo(session)

    async def create_order(
        self,
        *,
        tg_user_id: int,
        plan_id: uuid.UUID,
    ) -> Order:
        user = await self.users.get_by_tg_id(tg_user_id)

        if user is None:
            raise ValueError("Пользователь не найден")

        plan = await self.plans.get(plan_id)

        if plan is None:
            raise ValueError("Тариф не найден")

        if not plan.is_active:
            raise ValueError("Тариф недоступен")

        order = Order(
            user_id=user.id,
            plan_id=plan.id,
            status="created",

            amount=plan.price,
            currency=plan.currency,

            # Snapshot тарифа.
            plan_code=plan.code,
            plan_name=plan.name,
            duration_days=plan.duration_days,
            device_limit=plan.device_limit,
            traffic_limit_bytes=plan.traffic_limit_bytes,
            remnawave_squad_uuid=plan.remnawave_squad_uuid,
        )

        await self.orders.add(order)
        await self.session.commit()
        await self.session.refresh(order)

        return order
